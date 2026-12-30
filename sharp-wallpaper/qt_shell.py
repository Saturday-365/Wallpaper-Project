"""工作台导航与外观。只在交互期间绘制动画，保持各页和 OpenGL 上下文常驻。"""

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QActionGroup, QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu,
    QStackedWidget, QTabBar, QVBoxLayout, QWidget,
)

from qt_design import (
    Button, GlassFrame, fade_in, MOTION_MS, TONES, motion, gradient,
)


class Navigation(QTabBar):
    def __init__(self):
        super().__init__()
        self.setShape(QTabBar.Shape.RoundedWest)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setMouseTracking(True)
        self.setUsesScrollButtons(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("工作区导航")
        self.hover = -1
        self.pill = 0.
        self.stretch = 0.
        self.compact = False
        self.icons = []
        self.animation = QVariantAnimation(self, duration=MOTION_MS)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.position_pill)
        self.currentChanged.connect(self.move_pill)

    def tabSizeHint(self, i):
        return QSize(50 if self.compact else 148, 46)

    def minimumTabSizeHint(self, i):
        return self.tabSizeHint(i)

    def position_pill(self, value):
        self.pill = value
        # 胶囊在行间稍微拉伸，抵达每个目标位置时恢复轮廓。
        distance = abs(value-self.currentIndex())
        self.stretch = min(1., distance*2, abs(value-(self.animation.startValue() or 0.))*3)
        self.update()

    def move_pill(self, index):
        self.animation.stop()
        if not motion(self) or not self.isVisible():
            self.position_pill(float(index))
            return
        self.animation.setStartValue(self.pill)
        self.animation.setEndValue(float(index))
        self.animation.start()

    def mouseMoveEvent(self, event):
        self.hover = self.tabAt(event.position().toPoint())
        self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover = -1
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        if not self.icons:
            return
        dark = self.window().dark
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            base = QRectF(self.tabRect(0))
            pill = base.translated(0, self.pill*base.height()).adjusted(2, 3, -2, -3)
            stretch = self.stretch
            pill.adjust(stretch, -4*stretch, -stretch, 4*stretch)
            p.setPen(Qt.PenStyle.NoPen)
            if self.hover >= 0 and self.hover != self.currentIndex():
                p.setBrush(QColor(255, 255, 255, 32 if dark else 114))
                p.drawRoundedRect(QRectF(self.tabRect(self.hover)).adjusted(2, 3, -2, -3), 13, 13)
            for i in range(4, 0, -1):
                p.setBrush(QColor(18, 42, 87, 6))
                p.drawRoundedRect(pill.adjusted(-i/2, 0, i/2, i), 14, 14)
            p.setPen(QPen(QColor("#4595fb") if self.hasFocus() else QColor(255, 255, 255, 95), 1))
            surface = gradient(pill, "#ff486d96", "#ea274365") if dark else gradient(
                pill, "#ffffffff", "#e3f9fcff", "#c3ffffff")
            p.setBrush(surface)
            p.drawRoundedRect(pill, 14, 14)
            if not self.window().opaque:
                p.setPen(QPen(QBrush(gradient(pill, "#bdffffff", "#05ffffff", "#36ffffff")), 1.3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(pill.adjusted(1, 1, -1, -1), 13, 13)
            for i, icons in enumerate(self.icons):
                rect = self.tabRect(i)
                selected = i == self.currentIndex()
                x = rect.center().x()-10 if self.compact else 15
                icons[selected].paint(p, x, rect.center().y()-10, 21, 21)
                if self.compact:
                    continue
                f = self.font()
                f.setBold(selected)
                p.setFont(f)
                p.setPen(QColor(TONES["accent" if selected else "ink"][dark]))
                p.drawText(rect.adjusted(46, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, self.tabText(i))


class Transition(QWidget):
    """复用底图完成淡入，不截图或回读 OpenGL，动画层始终透传输入。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()
        self.animation = QVariantAnimation(self, duration=MOTION_MS)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.step)
        self.animation.finished.connect(self.clear)
        self.page = None
        self.clear()

    def clear(self):
        self.animation.stop()
        self.hide()
        if self.page is not None:
            self.page.move(0, 0)
        self.page = self.frame = self.shared = None

    def play(self, target, direction, shared=None):
        stack = self.parentWidget()
        shell = stack.studio.centralWidget()
        self.direction, self.shared = direction, shared
        self.page = target if direction else None
        self.frame = shell.texture()
        origin = target.rect().topLeft()
        self.offset = target.mapTo(shell, origin)
        self.setGeometry(target.rect().translated(target.mapTo(stack, origin)))
        self.step(0.)
        self.raise_()
        self.show()
        self.animation.start()

    def step(self, t):
        self.phase = t
        if self.page is not None:
            self.page.move(0, round(11*self.direction*(1-t)))
        self.update()

    def paintEvent(self, event):
        if self.frame is None:
            return
        with QPainter(self) as p:
            t = self.phase
            p.setOpacity((1-t)*(.72 if self.page else .45))
            p.drawPixmap(-self.offset, self.frame)
            if self.shared:
                pix, start, end = self.shared
                rect = QRectF(*(a+(b-a)*t for a, b in zip(start.getRect(), end.getRect())))
                p.setOpacity(min(1., (1-t)*4))
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.drawPixmap(rect, pix, QRectF(pix.rect()))


class Workspace(QStackedWidget):
    def __init__(self, studio):
        super().__init__()
        self.studio = studio
        self.bar = Navigation()
        self.bar.currentChanged.connect(self.setCurrentIndex)
        self.previous = 0
        self.effect = Transition(self)

    def addTab(self, widget, label):
        self.insertTab(self.count(), widget, label)

    def insertTab(self, index, widget, label):
        self.insertWidget(index, widget)
        self.bar.insertTab(index, label)

    def tabBar(self):
        return self.bar

    def setCurrentWidget(self, page):
        self.setCurrentIndex(self.indexOf(page))

    def setCurrentIndex(self, index):
        if index == self.currentIndex() or not 0 <= index < self.count():
            return
        self.effect.clear()
        old = self.currentIndex()
        if self.widget(index) in (self.studio.models, self.studio.guide):
            if self.widget(old) not in (self.studio.models, self.studio.guide):
                self.previous = old
            self.widget(index).back.setText("返回" + self.bar.tabText(self.previous))
        # 正在播放视差时不移动 GL 视口，避免改变渲染目标。
        animate = self.isVisible() and motion(self) and not (
            self.widget(index) is self.studio.preview and self.studio.preview.loaded)
        source = self.photo_rect(old) if animate else None
        super().setCurrentIndex(index)
        self.bar.setCurrentIndex(index)
        self.studio.sync_backdrop()
        if animate:
            dest = self.photo_rect(index)
            shared = None
            if source and dest and source[0].matches(dest[0]):
                shared = source[1], source[2], dest[2]
            self.effect.play(self.currentWidget(), 1 if index > old else -1, shared)

    def reveal_photo(self, canvas):
        if canvas.isVisible() and motion(self):
            self.effect.clear()
            self.effect.play(canvas, 0)

    def photo_rect(self, index):
        s = self.studio
        if index == 0 and s.photo:
            view = s.view
            if view.zoom != 1:
                return
            pix = view.scene().items()[0].pixmap()
            rect = QRectF(view.mapFromScene(view.bounds).boundingRect())
            return s.asset, pix, rect.translated(QPointF(view.viewport().mapTo(self, view.rect().topLeft())))
        if self.widget(index) is s.expand and s.expand.source and s.expand.canvas.target and not s.expand.canvas.angle:
            canvas = s.expand.canvas
            rect = canvas.photo_rect()
            if rect and QRectF(canvas.rect()).contains(rect):
                return s.expand.asset, canvas.photo, rect.translated(QPointF(canvas.mapTo(self, canvas.rect().topLeft())))
        if self.widget(index) is s.watermark and s.watermark.source and not s.watermark.zoom.isChecked():
            canvas = s.watermark.canvas
            pix = canvas.photo
            size = pix.size().scaled(canvas.size(), Qt.AspectRatioMode.KeepAspectRatio)
            rect = QRectF(0, 0, size.width(), size.height())
            rect.moveCenter(QPointF(canvas.mapTo(self, canvas.rect().center())))
            asset = s.watermark.output_asset if s.watermark.cleaned else s.watermark.asset
            if asset:
                return asset, pix, rect

    def resizeEvent(self, event):
        if hasattr(self, "effect"):
            self.effect.clear()
        super().resizeEvent(event)


class Rail(GlassFrame):
    def __init__(self, studio):
        super().__init__()
        self.studio = studio
        self.setObjectName("rail")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 17, 9, 12)
        layout.setSpacing(8)
        brand = QHBoxLayout()
        brand.setContentsMargins(8, 0, 0, 0)
        logo = QLabel()
        logo.setPixmap(studio.windowIcon().pixmap(QSize(32, 32), studio.devicePixelRatioF()))
        brand.addWidget(logo)
        self.title = QLabel("空间壁纸")
        self.title.setObjectName("section")
        brand.addWidget(self.title)
        brand.addStretch()
        layout.addLayout(brand)
        layout.addSpacing(14)
        self.nav = studio.tabs.bar
        self.nav.setFixedHeight(46*self.nav.count())
        layout.addWidget(self.nav)
        layout.addStretch()
        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFixedHeight(1)
        layout.addWidget(sep)
        layout.addWidget(studio.model_status)
        self.indicator = Button()
        self.indicator.setAccessibleName("模型状态")
        self.indicator.clicked.connect(studio.model_status.click)
        layout.addWidget(self.indicator)
        self.options = Button("外观与动效")
        self.options.setObjectName("quiet")
        self.options.setAccessibleName("外观与动效")
        self.options.setToolTip("外观与动效")
        self.options.clicked.connect(self.menu)
        layout.addWidget(self.options)
        self.is_compact = None
        self.adapt(780)

    def adapt(self, width):
        compact = width < 1080
        if self.is_compact == compact:
            return
        self.is_compact = self.nav.compact = compact
        self.title.setVisible(not compact)
        self.studio.model_status.setVisible(not compact)
        self.indicator.setVisible(compact)
        self.options.setText("" if compact else " 外观与动效")
        self.setFixedWidth(70 if compact else 168)
        self.nav.setFixedWidth(50 if compact else 148)
        self.nav.setIconSize(QSize(20 if compact else 21, 20))
        self.studio.refresh_models()

    def menu(self):
        menu = QMenu(self)
        group = QActionGroup(menu)
        for key, title in [("system", "跟随系统"), ("light", "浅色外观"), ("dark", "深色外观")]:
            action = menu.addAction(title)
            group.addAction(action)
            action.setCheckable(True)
            action.setChecked(self.studio.theme == key)
            action.triggered.connect(lambda checked, name=key: self.studio.set_theme(name))
        menu.addSeparator()
        for attr, title in [("reduced_motion", "减少动态效果"), ("opaque", "减少透明度")]:
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(getattr(self.studio, attr))
            action.triggered.connect(lambda value, name=attr: self.studio.preference(name, value))
        menu.aboutToShow.connect(lambda: fade_in(menu))
        menu.exec(self.options.mapToGlobal(self.options.rect().topRight()))
        menu.deleteLater()
