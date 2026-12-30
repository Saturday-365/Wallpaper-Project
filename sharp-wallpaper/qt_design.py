"""工作台各页共用的颜色、控件和空画布。"""

from functools import lru_cache

from PySide6.QtCore import QTimer, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QImage, QPixmap, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QLabel, QSlider, QPushButton, QComboBox, QFrame, QLineEdit, QListView, QScrollArea, QStyle, QStyledItemDelegate,
    QSizePolicy, QStyleOptionFrame, QVBoxLayout, QWidget,
)


SURFACE = "#eef2f7"
CANVAS = "#191d26"
ACCENT = "#0768dc"
RADIUS = 18
MOTION_MS = 220

# 顺序分别是浅色和深色。画布与照片像素独立于界面调色板。
TONES = {
    "ink": ("#182235", "#eef3ff"), "muted": ("#52637a", "#bbc7d9"),
    "off": ("#68778c", "#9caac0"), "accent": ("#075fc8", "#87bcff"),
    "paper": ("#f7f9fc", "#242933"), "surface": (SURFACE, "#121823"),
    "line": ("rgba(36,61,95,32)", "rgba(210,228,255,39)"),
    "panel": ("rgba(251,253,255,162)", "rgba(28,35,49,191)"),
    "light": ("rgba(255,255,255,228)", "rgba(255,255,255,49)"),
    "inset": ("rgba(50,82,120,15)", "rgba(211,228,255,18)"),
    "control": ("rgba(255,255,255,198)", "rgba(221,232,255,25)"),
    "hover": ("#ffffff", "#46556c"), "track": ("#cbd4e1", "#505c71"),
    "blue": ("#0768dc", "#106bd6"), "tint": ("#dfedff", "#233f61"),
    "danger": ("#bb2937", "#ff847e"), "success": ("#007c5e", "#56dcb1"),
}


def style(dark=False, glass=True):
    values = {key: colors[int(dark)] for key, colors in TONES.items()}
    if not glass:
        values["panel"] = values["paper"]
    return """
QWidget { font-family:"Microsoft YaHei UI"; font-size:14px; color:%(ink)s; }
QWidget#root, QWidget#contents, QScrollArea#inspector, QStackedWidget, QTabBar {
    background: transparent; border:none; }
QDialog, QMessageBox, QMenu, QToolTip { background:%(paper)s; color:%(ink)s; }
QToolTip, QMenu { border:1px solid %(line)s; padding:5px; }
QMenu::item {padding:7px 23px; border-radius:6px;}
QMenu::item:selected {background:%(blue)s; color:white;}
QMenu::separator {height:1px; background:%(line)s; margin:4px;}
QLabel {background:transparent;}
QLabel#heading {font-size:23px; font-weight:700;}
QLabel#section {font-size:15px; font-weight:600;}
QLabel#muted {color:%(muted)s; font-size:13px;}
QLabel#value {color:%(accent)s; font-weight:600;}
QLabel#step {color:%(accent)s; font-size:16px; font-weight:600; border-radius:16px; background:%(tint)s;}
QLabel:disabled, QLabel#value:disabled, QCheckBox:disabled {color:%(off)s;}
QFrame#panel, QFrame#rail { background:%(panel)s; border:1px solid %(line)s;
    border-top-color:%(light)s; border-left-color:%(light)s; border-radius:18px; }
QFrame#rail { border-radius:22px; }
QFrame#separator {background:%(line)s; border:none;}
QPushButton, QComboBox, QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit {
    border:1px solid %(line)s; border-radius:10px; background:%(control)s;
    padding:5px 10px; min-height:19px; selection-background-color:%(blue)s; selection-color:white; }
QComboBox, QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit {
    background:%(inset)s; padding:5px 8px; }
QAbstractSpinBox QLineEdit {background:transparent; padding:0; border:none; min-height:0;}
QComboBox {padding-right:25px;}
QComboBox::drop-down {width:21px; border:none;}
QComboBox::down-arrow {image:none;}
QPushButton:hover, QComboBox:hover, QLineEdit:hover, QAbstractSpinBox:hover {background:%(hover)s; border-color:#81a9df;}
QPushButton:pressed {background:%(tint)s; padding-top:6px; padding-bottom:4px;}
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border-color:#398bfa; background:%(hover)s;}
QPushButton#primary, QPushButton#danger {background:%(blue)s; border:1px solid rgba(255,255,255,40);
    border-top-color:rgba(255,255,255,110); color:white; padding:10px 14px; border-radius:14px; font-weight:600;}
QPushButton#primary:hover {background:#1979eb;}
QPushButton#primary:pressed {background:#0759bf;}
QPushButton#primary:focus {border-color:#88cbff;}
QPushButton#danger {background:#c63442;}
QPushButton#danger:hover {background:#dd3949;}
QPushButton#danger:pressed {background:#a52231;}
QPushButton#mode, QPushButton#badge, QPushButton#quiet {background:transparent; border-color:transparent;}
QPushButton#quiet, QPushButton#badge {text-align:left; padding:7px; border-radius:10px;}
QPushButton#quiet:hover, QPushButton#badge:hover, QPushButton#mode:hover {background:%(control)s;}
QPushButton#soft, QPushButton#mode:checked {background:%(tint)s; color:%(accent)s; font-weight:600; border-color:transparent;}
QPushButton#soft:hover, QPushButton#mode:checked:hover {border-color:#80b0ea;}
QPushButton#soft:pressed, QPushButton#quiet:pressed {background:%(control)s;}
QPushButton#soft:focus, QPushButton#quiet:focus, QPushButton#badge:focus, QPushButton#mode:focus {border-color:#398bfa;}
QPushButton#stepper {padding:4px 7px; border-radius:9px;}
QPushButton:disabled, QPushButton#primary:disabled, QPushButton#soft:disabled, QPushButton#mode:disabled,
QPushButton#danger:disabled, QComboBox:disabled, QLineEdit:disabled, QAbstractSpinBox:disabled {
    background:%(inset)s; color:%(off)s; border-color:transparent; }
QListView#choices, QTreeWidget {background:%(paper)s; color:%(ink)s; border:1px solid %(line)s;
    outline:none; padding:4px; selection-background-color:%(blue)s; selection-color:white;}
QHeaderView::section {background:%(surface)s; color:%(muted)s; border:none; padding:7px;}
QTreeWidget::item, QListView#choices::item {padding:6px 8px; border-radius:6px;}
QTreeWidget#batch {background:transparent; border:none; padding:0;}
QTreeWidget#batch::item {padding:3px 5px;}
QTreeWidget#batch::item:hover:!selected {background:%(inset)s;}
QTreeWidget#batch QHeaderView::section {background:%(surface)s; padding:5px; font-size:13px;}
QTreeWidget#batch QLineEdit {background:%(paper)s; padding:2px 4px; border-radius:6px;}
QLabel#batchPreview {background:%(inset)s; color:%(muted)s; border-radius:12px;}
QLabel#batchError {color:%(danger)s; font-size:13px;}
QListView#choices::item:hover:!selected, QTreeWidget::item:selected {background:%(tint)s; color:%(ink)s;}
QTreeWidget::indicator:unchecked {border:1px solid %(muted)s; border-radius:3px;}
QListView#choices::item:selected {background:%(blue)s; color:white;}
QListView#choices::item:disabled {color:%(off)s;}
QProgressBar {min-height:6px; max-height:6px; background:%(track)s; border:none; border-radius:3px;}
QProgressBar::chunk {background:#2784f6; border-radius:3px;}
QScrollBar:vertical {width:7px; background:transparent;}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent;}
QScrollBar::handle:vertical {background:%(track)s; min-height:32px; border-radius:3px;}
QScrollBar::handle:vertical:hover {background:%(off)s;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
QSlider:horizontal {min-height:22px;}
QSlider::groove:horizontal {height:5px; background:%(track)s; border-radius:2px;}
QSlider::handle:horizontal {width:20px; margin:-8px 0; }
""" % values


STYLE = style()


def motion(widget):
    while widget is not None:
        if hasattr(widget, "reduced_motion"):
            return not widget.reduced_motion
        widget = widget.parentWidget()
    return True


def fade_in(popup):
    if not motion(popup):
        return
    animation = QPropertyAnimation(popup, b"windowOpacity", popup)
    animation.setDuration(150)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.setStartValue(.62)
    animation.setEndValue(1.)
    animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)


class Dialog(QDialog):
    def showEvent(self, event):
        # 为原生标题栏和任务栏留出空间，避免高缩放时底部操作落在屏幕外。
        available = self.screen().availableGeometry().size() - QSize(32, 64)
        if self.width() > available.width() or self.height() > available.height():
            self.resize(self.size().boundedTo(available))
        super().showEvent(event)
        fade_in(self)


class PhotoLabel(QLabel):
    """标题旁保留文件扩展名，窄窗口优先给操作按钮让位。"""

    def __init__(self):
        super().__init__()
        self.name = ""
        self.setObjectName("muted")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_path(self, path):
        self.name = path.name
        self.setToolTip(str(path))
        self.setAccessibleName(path.name)
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        self.setText(self.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideMiddle, self.width())
                     if self.width() > 54 else "")


class Status(QLabel):
    """忙碌时仅更新可见的小图标。文字始终可选，不依赖颜色传递结果。"""

    def __init__(self, text):
        super().__init__(text)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setObjectName("muted")
        self.state = None
        self.angle = 0
        self.timer = QTimer(self, interval=50)
        self.timer.timeout.connect(self.advance)

    def advance(self):
        self.angle = (self.angle+20) % 360
        self.update(0, 0, 19, self.height())

    def setText(self, text, state=None):
        super().setText(text)
        self.state = state
        self.setContentsMargins(23 if state else 0, 0, 0, 0)
        self.sync_timer()

    def sync_timer(self):
        if self.state == "busy" and self.isVisible() and motion(self):
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_timer()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.state:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.translate(9, self.height()/2)
            token = "accent" if self.state == "busy" else self.state
            color = QColor(TONES[token][getattr(self.window(), "dark", False)])
            p.setPen(QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            if self.state == "busy":
                p.drawArc(QRectF(-6, -6, 12, 12), -self.angle*16, 260*16)
            else:
                p.drawEllipse(QPointF(), 7, 7)
                if self.state == "success":
                    p.drawPolyline([QPointF(-3, 0), QPointF(-1, 2), QPointF(3, -2)])
                else:
                    p.drawLine(0, -3, 0, 0)
                    p.drawPoint(0, 3)


class Button(QPushButton):
    """保留原生点击和键盘行为，叠加一次短促的悬停高光。"""

    def __init__(self, *args):
        super().__init__(*args)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.light = 0.
        self.setMouseTracking(True)
        self.glint = .5
        self.animation = QVariantAnimation(self, duration=155)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.illuminate)

    def illuminate(self, value):
        self.light = value
        self.update()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.light and self.isEnabled() and motion(self):
            self.glint = event.position().x() / max(1, self.width())
            self.update()

    def highlight(self, target):
        self.animation.stop()
        if not motion(self):
            self.illuminate(0.)
            return
        self.animation.setStartValue(self.light)
        self.animation.setEndValue(target)
        self.animation.start()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.glint = event.position().x() / max(1, self.width())
        self.highlight(1.)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.highlight(0.)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.light and self.isEnabled() and not self.isDown():
            with QPainter(self) as painter:
                rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setOpacity(self.light)
                gleam = QRadialGradient(self.glint*self.width(), -4, max(42., rect.width()*.48))
                gleam.setColorAt(0, QColor(255, 255, 255, 54))
                gleam.setColorAt(1, QColor(255, 255, 255, 0))
                painter.setBrush(gleam)
                painter.setPen(QPen(QBrush(gleam), 1.6))
                radius = 13 if self.objectName() in ("primary", "danger") else 9
                painter.drawRoundedRect(rect, radius, radius)


class Slider(QSlider):
    """滚轮优先滚动面板，用户主动聚焦后才允许精调参数。"""

    def __init__(self, orientation):
        super().__init__(orientation)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.press = 0.
        self.animation = QVariantAnimation(self, duration=150)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.resize_thumb)
        self.sliderPressed.connect(lambda: self.animate_thumb(1.))
        self.sliderReleased.connect(lambda: self.animate_thumb(0.))

    def resize_thumb(self, amount):
        self.press = amount
        self.update()

    def animate_thumb(self, amount):
        self.animation.stop()
        if not motion(self):
            self.resize_thumb(amount)
            return
        self.animation.setStartValue(self.press)
        self.animation.setEndValue(amount)
        self.animation.start()

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()

    def paintEvent(self, event):
        # 命中范围由原生滑块控制，外轮廓随按下和键盘焦点变化。
        dark = getattr(self.window(), "dark", False)
        y = self.height()/2
        x = 10 + self.style().sliderPositionFromValue(
            self.minimum(), self.maximum(), self.sliderPosition(), max(0, self.width()-20))
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TONES["track"][dark]))
            p.drawRoundedRect(QRectF(3, y-2.5, self.width()-6, 5), 2.5, 2.5)
            if self.isEnabled():
                p.setBrush(QColor("#2688ff"))
                p.drawRoundedRect(QRectF(3, y-2.5, x-3, 5), 2.5, 2.5)
            r = 8. + 1.5*self.press
            p.setBrush(QColor(15, 36, 66, 34))
            p.drawEllipse(QPointF(x, y+1), r+1, r+1)
            p.setBrush(QColor("white" if self.isEnabled() else TONES["track"][dark]))
            focus = self.hasFocus() or (self.isEnabled() and self.underMouse())
            p.setPen(QPen(QColor("#2288ff") if focus else QColor(60, 85, 120, 60), 1.5 if focus else 1))
            p.drawEllipse(QPointF(x, y), r, r)


def clipped_canvas(painter, rect):
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), 15, 15)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setClipPath(path)


def local_photo(event):
    urls = event.mimeData().urls()
    if len(urls) == 1 and urls[0].isLocalFile():
        path = urls[0].toLocalFile()
        if path.lower().endswith((".jpg", ".jpeg", ".png")):
            return path


class PhotoTarget(QWidget):
    """只接受本机图片的复制操作，拖入时不改变原始文件。"""

    dropped = Signal(str)
    choose = Signal()
    drag_active = False

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setAccessibleName("选择或拖入照片")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def keyPressEvent(self, event):
        if not self.photo and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.choose.emit()
        else:
            super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if local_photo(event):
            self.drag_active = True
            self.update()
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dragLeaveEvent(self, event):
        self.drag_active = False
        self.update()
        event.accept()

    def dropEvent(self, event):
        self.drag_active = False
        self.update()
        path = local_photo(event)
        if path:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.dropped.emit(path)

    def welcome(self, painter, title):
        if self.drag_active or not self.photo:
            paint_welcome(painter, self.rect(), "松开以导入照片" if self.drag_active else title,
                          "支持 JPG 和 PNG 格式", self.drag_active or self.hasFocus())
            return True
        return False


class ChoiceBox(QComboBox):
    """自绘下拉箭头，保证不同系统主题和缩放比例下均清晰可见。"""

    def __init__(self):
        super().__init__()
        view = QListView()
        view.setObjectName("choices")
        self.setView(view)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # 统一使用列表委托，避免原生菜单忽略选中颜色。
        self.setItemDelegate(QStyledItemDelegate(self))

    def wheelEvent(self, event):
        # 在参数面板上滚动时，避免无意更换下拉选项。
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()

    def showPopup(self):
        super().showPopup()
        popup = self.view().window()
        if motion(self) and popup is not self.window():
            self.fade = QPropertyAnimation(popup, b"windowOpacity", self)
            self.fade.setDuration(150)
            self.fade.setStartValue(.55)
            self.fade.setEndValue(1.)
            self.fade.start()

    def hidePopup(self):
        if hasattr(self, "fade"):
            self.fade.stop()
            self.view().window().setWindowOpacity(1.)
            self.fade.deleteLater()
            del self.fade
        super().hidePopup()

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.translate(self.width() - 16, self.height() / 2)
            p.setPen(QPen(self.palette().text().color(), 1.6,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(-4, -2), QPointF(0, 2), QPointF(4, -2)])


class NumberField:
    # Qt 在无步进按钮和样式表叠加时可能只留 1px 编辑区，明确分配数值框内部空间。
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.lineEdit().setGeometry(self.rect().adjusted(4, 2, -4, -2))

    def showEvent(self, event):
        super().showEvent(event)
        self.lineEdit().setGeometry(self.rect().adjusted(4, 2, -4, -2))

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class PathEdit(QLineEdit):
    """编辑时保留完整路径，失焦后同时显示盘符和文件夹名。"""

    def paintEvent(self, event):
        width = self.width() - 22
        metrics = self.fontMetrics()
        if self.hasFocus() or metrics.horizontalAdvance(self.text()) <= width:
            super().paintEvent(event)
            return
        frame = QStyleOptionFrame()
        self.initStyleOption(frame)
        with QPainter(self) as painter:
            self.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelLineEdit, frame, painter, self)
            painter.setPen(self.palette().text().color())
            painter.drawText(self.rect().adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter,
                             metrics.elidedText(self.text(), Qt.TextElideMode.ElideMiddle, width))


class GlassFrame(QFrame):
    """边缘反光随面板尺寸变化，关闭透明度时使用纯色面板。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        if getattr(self.window(), "opaque", False):
            return
        dark = getattr(self.window(), "dark", False)
        radius = 22 if self.objectName() == "rail" else RADIUS
        box = QRectF(self.rect()).adjusted(.6, .6, -.6, -.6)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            light = gradient(box, "#47ffffff" if dark else "#efffffff", "#05ffffff",
                             "#20ffffff" if dark else "#94ffffff")
            p.setPen(QPen(QBrush(light), 1.1))
            shine = QRadialGradient(box.topLeft(), max(box.width(), box.height())*.84)
            shine.setColorAt(0, QColor(255, 255, 255, 16 if dark else 92))
            shine.setColorAt(1, QColor(255, 255, 255, 0))
            p.setBrush(shine)
            p.drawRoundedRect(box, radius, radius)


class Inspector(GlassFrame):
    """小窗口下只滚动参数区，主操作始终可见。"""

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self.setFixedWidth(326)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)
        scroll = QScrollArea()
        scroll.setObjectName("inspector")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName("contents")
        self.controls = QVBoxLayout(content)
        self.controls.setContentsMargins(1, 1, 3, 1)
        self.controls.setSpacing(7)
        scroll.setWidget(content)
        # 滚动区的 viewport 默认带实色底，关闭后才能透出整块面板的光影。
        scroll.viewport().setAutoFillBackground(False)
        content.setAutoFillBackground(False)
        outer.addWidget(scroll, 1)


def gradient(rect, *colors):
    brush = QLinearGradient(rect.topLeft(), rect.bottomRight())
    for i, color in enumerate(colors):
        brush.setColorAt(i / (len(colors) - 1), QColor(color))
    return brush


class Backdrop(QWidget):
    """用照片低分辨率副本生成毛玻璃底图，画布始终绘制原始预览。"""

    surface = tint = None
    tint_key = 0
    dark = False
    glass = True

    def personalize(self, photo=None):
        key = photo.cacheKey() if photo and self.glass else 0
        if key == self.tint_key:
            return
        self.tint_key, self.tint, self.surface = key, None, None
        if key:
            small = photo.scaled(112, 80, Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            self.tint = QPixmap.fromImage(blur_image(small.toImage(), 12))
        self.update()

    def texture(self):
        if self.surface is None or self.surface.size() != self.size():
            # 低频光影只需低分辨率采样，限制高分屏和连续缩放的渐变开销。
            sample = QPixmap(self.size().boundedTo(QSize(400, 320)))
            with QPainter(sample) as p:
                rect = QRectF(sample.rect())
                p.fillRect(rect, QColor(TONES["surface"][self.dark]))
                if self.glass:
                    if self.tint:
                        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                        p.setOpacity(.20 if self.dark else .22)
                        p.drawPixmap(sample.rect(), self.tint)
                        p.setOpacity(1.)
                    for x, y, radius, day, night in (
                        (.05, .04, .52, "#accdfb", "#23466b"), (.95, .86, .55, "#c2e4ed", "#18404d"),
                        (.21, 1, .47, "#cfccf7", "#39305d"), (.83, .02, .34, "#ffede1", "#443449")):
                        glow = QRadialGradient(x*rect.width(), y*rect.height(), radius*rect.width())
                        color = QColor(night if self.dark else day)
                        color.setAlpha(138 if self.tint else 160)
                        glow.setColorAt(0, color)
                        color.setAlpha(0)
                        glow.setColorAt(1, color)
                        p.fillRect(rect, glow)
            self.surface = QPixmap(self.size())
            with QPainter(self.surface) as p:
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.drawPixmap(self.rect(), sample)
        return self.surface

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, self.texture())


class Switch(QCheckBox):
    """保留键盘与辅助功能语义，开关滑块随状态平移。"""

    def __init__(self, text):
        super().__init__(text)
        self.position = 0.
        self.animation = QVariantAnimation(self, duration=155)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.move_thumb)
        self.toggled.connect(self.toggle_thumb)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 39, 27)

    def hitButton(self, point):
        return self.rect().contains(point)

    def toggle_thumb(self, checked):
        self.animation.stop()
        if not self.isVisible() or not motion(self):
            self.move_thumb(float(checked))
            return
        self.animation.setStartValue(self.position)
        self.animation.setEndValue(float(checked))
        self.animation.start()

    def move_thumb(self, value):
        self.position = value
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.5)
            cy = self.height()/2
            p.setPen(QPen(QColor("#428dfa"), 1) if self.hasFocus() else Qt.PenStyle.NoPen)
            start = QColor("#8595ab")
            end = QColor("#1478ed")
            p.setBrush(QColor(*(round(a+(b-a)*self.position) for a, b in
                                zip(start.getRgb(), end.getRgb()))))
            p.drawRoundedRect(QRectF(1, cy-9, 30, 18), 9, 9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("white"))
            p.drawEllipse(QPointF(10+12*self.position, cy), 7.8 if self.isDown() else 7., 7.)
            p.setPen(self.palette().windowText().color())
            p.drawText(self.rect().adjusted(37, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class Disclosure(QWidget):
    def __init__(self, title):
        super().__init__()
        self.title = title
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.toggle = Button()
        self.toggle.setCheckable(True)
        self.toggle.setObjectName("quiet")
        outer.addWidget(self.toggle)
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 3)
        outer.addWidget(self.content)
        self.animation = QPropertyAnimation(self.content, b"maximumHeight", self)
        self.animation.setDuration(185)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.finished.connect(self.settle)
        self.toggle.toggled.connect(self.reveal)
        self.reveal(False)

    def reveal(self, opened):
        self.toggle.setText(("⌄   " if opened else "›   ") + self.title)
        self.animation.stop()
        if not self.isVisible() or not motion(self):
            self.settle()
            return
        height = 0 if self.content.isHidden() else self.content.height()
        self.content.show()
        self.animation.setStartValue(height)
        self.animation.setEndValue(self.content.sizeHint().height() if opened else 0)
        self.animation.start()

    def settle(self):
        self.content.setVisible(self.toggle.isChecked())
        self.content.setMaximumHeight(16777215)


def surround(widget):
    # OpenGL 和裁切视口独立绘制，圆角外侧取同一位置的底图。
    shell = getattr(widget.window(), "centralWidget", lambda: None)()
    if not isinstance(shell, Backdrop) or not shell.isAncestorOf(widget):
        return widget.palette().window()
    origin = widget.mapTo(shell, widget.rect().topLeft())
    brush = QBrush(shell.texture())
    brush.setTransform(brush.transform().translate(-origin.x(), -origin.y()))
    return brush


def symbol(name, color="#376088"):
    """以 20 个逻辑像素为基准绘制线性图标，不依赖外部字体。"""
    pix = QPixmap(60, 60)
    pix.fill(Qt.GlobalColor.transparent)
    with QPainter(pix) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(3, 3)
        p.setPen(QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

        def line(*points):
            p.drawPolyline([QPointF(x, y) for x, y in points])

        if name == "settings":
            for x, y in ((6, 5), (14, 10), (9, 15)):
                line((2, y), (x-2, y))
                line((x+2, y), (18, y))
                p.drawEllipse(QPointF(x, y), 2, 2)
        elif name == "photo":
            p.drawRoundedRect(QRectF(2, 3, 16, 14), 3, 3)
            p.drawEllipse(QPointF(13, 7), 1.25, 1.25)
            line((2, 13), (7, 8), (13, 14), (16, 11), (18, 13))
        elif name == "batch":
            for x in (2, 11):
                for y in (2, 11):
                    p.drawRoundedRect(QRectF(x, y, 6.5, 6.5), 1.6, 1.6)
        elif name == "eye":
            path = QPainterPath(QPointF(1, 10))
            path.cubicTo(5, 2, 15, 2, 19, 10)
            path.cubicTo(15, 18, 5, 18, 1, 10)
            p.drawPath(path)
            p.drawEllipse(QPointF(10, 10), 2.6, 2.6)
        elif name == "expand":
            for _ in range(4):
                line((3, 8), (3, 3), (8, 3))
                p.translate(20, 0)
                p.rotate(90)
            p.drawRoundedRect(QRectF(7, 7, 6, 6), 1, 1)
        elif name == "eraser":
            line((2, 12), (12, 2), (18, 8), (8, 18), (2, 12))
            line((7, 7), (13, 13))
            line((8, 18), (18, 18))
        elif name == "layers":
            line((2, 6), (10, 2), (18, 6), (10, 10), (2, 6))
            for y in (10, 14):
                line((2, y), (10, y+4), (18, y))
        elif name == "book":
            for side in (-1, 1):
                line((10, 5), (10+4*side, 3.5), (10+8*side, 3.5), (10+8*side, 16),
                     (10+4*side, 16), (10, 17.5), (10, 5))
        elif name == "folder":
            line((2, 16), (2, 4), (8, 4), (10, 6), (18, 6), (18, 16), (2, 16))
            line((2, 9), (18, 9))
        elif name in ("undo", "redo"):
            if name == "redo":
                p.translate(20, 0)
                p.scale(-1, 1)
            line((7, 3), (2, 8), (7, 13))
            arc = QPainterPath(QPointF(2, 8))
            arc.lineTo(11, 8)
            arc.cubicTo(15, 8, 18, 10, 18, 16)
            p.drawPath(arc)
        elif name == "dot":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(10, 10), 5, 5)
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def landscape(p, area, dark):
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(area, gradient(area, *(("#111f38", "#344665", "#625882") if dark
                                    else ("#a4c8ed", "#e8f3fe", "#edeafa"))))
    w, h = area.width(), area.height()
    sun = QPointF(w*.83, h*.16)
    glow = QRadialGradient(sun, .46*w)
    glow.setColorAt(0, QColor("#ccddff" if dark else "#fff6db"))
    glow.setColorAt(1, QColor(255, 216, 217, 0))
    p.fillRect(area, glow)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 180))
    r = min(w, h)*.082
    p.drawEllipse(sun, r, r)
    p.save()
    p.scale(w/1000, h/800)
    for left, curve, color, end in [
        (330, (330, 135, 610, 780, 1000, 280), "#78bfe5", "#f9e4fd"),
        (514, (350, 694, 670, 213, 1000, 406), "#76dbdd", "#a69bee"),
        (452, (340, 364, 580, 807, 1000, 478), "#358cda", "#6664ca"),
        (670, (246, 754, 654, 386, 1000, 650), "#1654ac", "#35b9cc"),
        (564, (285, 522, 490, 950, 1000, 608), "#16468c", "#4138a4"),
    ]:
        wave = QPainterPath(QPointF(-1, left))
        wave.cubicTo(*curve)
        wave.lineTo(1001, 801)
        wave.lineTo(-1, 801)
        p.fillPath(wave, gradient(wave.boundingRect(), color, end))
    p.restore()
    if dark:
        p.fillRect(area, QColor(9, 21, 51, 107))


def blur_image(image, radius):
    from PIL import Image, ImageFilter
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = rgba.width(), rgba.height()
    blurred = Image.frombytes("RGBA", (w, h), bytes(rgba.constBits())).filter(ImageFilter.GaussianBlur(radius))
    return QImage(blurred.tobytes(), w, h, w*4, QImage.Format.Format_RGBA8888).copy()


@lru_cache(maxsize=6)
def welcome_lens(width, height, dark):
    # 仅采样提示卡背后的插画，避免回读窗口或对文字和照片作模糊。
    sample = QImage(160, 110, QImage.Format.Format_RGB32)
    with QPainter(sample) as painter:
        painter.translate(80, 55)
        painter.scale(.5, .5)
        painter.translate(-width/2, -height/2)
        landscape(painter, QRectF(0, 0, width, height), dark)
    return blur_image(sample, 4)


def paint_welcome(p, rect, title, caption, active=False):
    p.save()
    area = QRectF(rect)
    w, h = area.width(), area.height()
    if min(w, h) < 1:
        p.restore()
        return
    window = p.device().window() if isinstance(p.device(), QWidget) else None
    dark = getattr(window, "dark", False)
    glass = not getattr(window, "opaque", False)
    landscape(p, area, dark)
    p.translate(area.center())
    scale = min(1.22, w/365, h/280)
    p.scale(scale, scale)
    # 半透明高光边和柔和投影让说明浮在景色之上。
    box = QRectF(-144, -94, 288, 188)
    if glass:
        for step in range(14, 0, -1):
            p.setBrush(QColor(17, 50, 104, 4))
            p.drawRoundedRect(box.adjusted(-step, 7-step, step, 7+step), 34+step, 34+step)
        sample = welcome_lens(round(w/scale), round(h/scale), dark)
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        # 外缘与内层按不同倍率取样，形成边缘折射和内侧柔光。
        for inset, zoom in ((0, .54), (2, .515), (4, .49), (7, .46)):
            face = box.adjusted(inset, inset, -inset, -inset)
            path = QPainterPath()
            path.addRoundedRect(face, 34-inset, 34-inset)
            p.setClipPath(path, Qt.ClipOperation.IntersectClip)
            sample_rect = QRectF(0, 0, zoom*face.width(), zoom*face.height())
            sample_rect.moveCenter(QPointF(80, 55))
            p.drawImage(face, sample, sample_rect)
        p.restore()
        p.setBrush(gradient(box, "#ae384e75", "#bd132b50") if dark else
                   gradient(box, "#d9ffffff", "#a6eff8ff", "#8dd7e8ff"))
        rim = gradient(box, "#faffffff", "#1cffffff", "#a0ffffff")
        p.setPen(QPen(QBrush(rim), 1.6))
    else:
        p.setBrush(QColor(TONES["paper"][dark]))
    p.drawRoundedRect(box, 34, 34)
    if active:
        p.setPen(QPen(QColor("#1881ed"), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 34, 34)
    p.save()
    p.translate(0, -34)
    for angle, x, y, color, end in [(-12, -8, -6, "#25c9c9", "#047bad"),
                                    (9, 7, 0, "#568fff", "#5643ce")]:
        p.save()
        p.translate(x, y)
        p.rotate(angle)
        card = QRectF(-36, -25, 72, 50)
        p.setPen(QPen(QColor(255, 255, 255, 204), 1.3))
        p.setBrush(gradient(card, color, end))
        p.drawRoundedRect(card, 11, 11)
        if x > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#fff5c8"))
            p.drawEllipse(QPointF(14, -9), 5, 5)
            ridge = QPainterPath(QPointF(-30, 11))
            ridge.cubicTo(-4, -18, -6, 24, 30, 3)
            ridge.lineTo(30, 13)
            ridge.quadTo(30, 19, 23, 19)
            ridge.lineTo(-23, 19)
            ridge.quadTo(-30, 19, -30, 11)
            p.fillPath(ridge, QColor("#d9eaff"))
        p.restore()
    p.restore()
    font = p.font()
    for text, y, size, color, weight in [(title, 13, 18, "#103460", QFont.Weight.DemiBold),
                                         (caption, 45, 12, "#3b5270", QFont.Weight.Normal)]:
        font.setPixelSize(size)
        font.setWeight(weight)
        p.setFont(font)
        p.setPen(QColor("#f5faff" if dark else color))
        p.drawText(QRectF(-144, y, 288, 24), Qt.AlignmentFlag.AlignCenter, text)
    p.restore()
