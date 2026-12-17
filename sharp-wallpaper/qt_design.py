"""工作台各页共用的颜色、控件和空画布。"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPixmap, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QComboBox, QFrame, QLineEdit, QListView, QScrollArea, QStyle, QStyledItemDelegate,
    QStyleOptionFrame, QVBoxLayout, QWidget,
)


SURFACE = "#f5f6f9"
CANVAS = "#191d26"
ACCENT = "#0968db"

STYLE = """
QWidget#root, ModelPage, GuidePage, QTabWidget::pane { background: transparent; border: none; }
QWidget { font-family: "Microsoft YaHei UI"; font-size: 14px; color: #14253c; }
QLabel { background: transparent; }
QLabel#heading { font-size: 23px; font-weight: bold; }
QLabel#section { font-size: 15px; font-weight: bold; }
QLabel#muted { font-size: 13px; color: #50637a; }
QLabel#value { color: #075cc5; font-weight: bold; }
QLabel#value:disabled { color: #818999; }
QLabel:disabled, QCheckBox:disabled { color: #818999; }
QFrame#panel { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 rgba(255,255,255,218), stop:0.62 rgba(255,255,255,152), stop:1 rgba(255,255,255,192));
    border: 1px solid rgba(255,255,255,245); border-radius: 22px; }
QPushButton#badge { background: rgba(255,255,255,185); border-color: white; border-radius: 16px; color: #23536b; }
QPushButton#badge:hover, QPushButton#badge:focus { background: white; border-color: #6da9ee; }
QScrollArea#inspector, QWidget#contents { border: 0; background: transparent; }
QScrollBar:vertical { width: 7px; background: transparent; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar::handle:vertical { background: #afc3d6; min-height: 28px; border-radius: 3px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QPushButton, QComboBox, QLineEdit {
    border: 1px solid rgba(109,145,182,66); border-radius: 13px; padding: 6px 10px;
    background: rgba(255,255,255,199); min-height: 18px; }
QLineEdit, QComboBox { background: rgba(235,242,251,175); border-radius: 10px; padding: 6px 8px; }
QLineEdit { selection-background-color: #0968db; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { width: 22px; border: none; }
QComboBox::down-arrow { image: none; }
QPushButton:hover, QComboBox:hover:enabled { border-color: #b6cdf2; background: #edf4ff; color: #0958b8; }
QPushButton:pressed { background: #d9e8ff; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border-color: #217cef; }
QLineEdit:focus { background: #ffffff; }
QPushButton#primary { background: qlineargradient(x1:0,y1:0,x2:0.3,y2:1,stop:0 #1482f6,stop:1 #0664da);
    color: white; border-color: #1477e7;
    font-weight: bold; padding: 9px 16px; border-radius: 19px; }
QPushButton#primary:hover { background: #1277ee; }
QPushButton#primary:pressed { background: #0054bb; }
QPushButton#primary:focus { border-color: #043e90; }
QPushButton#soft { background: #d6eaff; color: #074fa5; border-color: #b8d9ff; font-weight: bold; }
QPushButton#soft:hover { background: #cfe3ff; }
QPushButton#soft:focus { border-color: #217cef; }
QPushButton:disabled, QPushButton#soft:disabled, QComboBox:disabled, QLineEdit:disabled {
    background: #f2f4f8; color: #788294; border-color: #e6e9ef; }
QPushButton#primary:disabled { background: #d7e5f6; color: #506785; border-color: transparent; }
QListView#choices { background: #ffffff; color: #14253c; border: 1px solid #c5cedd;
    selection-background-color: #0968db; selection-color: white; outline: none; padding: 3px; }
QListView#choices::item { padding: 6px 9px; border-radius: 5px; }
QListView#choices::item:hover:!selected { background: #eaf1ff; color: #10487e; }
QListView#choices::item:selected { background: #0968db; color: white; }
QListView#choices::item:disabled { color: #858fa0; }
QProgressBar { min-height: 5px; max-height: 5px; border: none; background: #e3e8f0; border-radius: 2px; }
QProgressBar::chunk { background: #1278ee; border-radius: 2px; }
QTabWidget::tab-bar { alignment: center; }
QTabBar { background: rgba(255,255,255,116); border-radius: 21px; }
QTabBar::tab { padding: 7px 7px; color: #354862; border: 1px solid transparent;
    border-radius: 17px; margin: 4px 3px; }
QTabBar::tab:!selected:hover { background: rgba(255,255,255,164); color: #1255a6; }
QTabBar::tab:selected { background: white; color: #075ec4; font-weight: bold; border-color: #d3e2f4; }
QTabBar::tab:selected:focus { border-color: #80b7f2; }
QSlider:horizontal { min-height: 21px; }
QSlider::groove:horizontal { height: 5px; background: #e1e6ef; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #1578ef; border-radius: 2px; }
QSlider::handle:horizontal { width: 16px; margin: -7px 0; background: white;
    border: 1px solid #aebacb; border-radius: 8px; }
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus { border-color: #0968db; }
QSlider::sub-page:horizontal:disabled { background: #c9d2e0; }
QSlider::handle:horizontal:disabled { background: #f1f3f6; border-color: #d6dce4; }
QPushButton#mode { background: #eef1f6; border: 1px solid transparent; }
QPushButton#mode:checked { background: #e5efff; color: #0759c3; font-weight: bold; border-color: #b8d6ff; }
QPushButton#mode:hover, QPushButton#mode:focus { border-color: #69a9f8; }
QPushButton#mode:disabled { background: #f1f3f7; color: #818999; border-color: transparent; }
"""


class ChoiceBox(QComboBox):
    """自绘下拉箭头，保证不同系统主题和缩放比例下均清晰可见。"""

    def __init__(self):
        super().__init__()
        view = QListView()
        view.setObjectName("choices")
        self.setView(view)
        # 统一使用列表委托，避免原生菜单忽略选中颜色。
        self.setItemDelegate(QStyledItemDelegate(self))

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.translate(self.width() - 16, self.height() / 2)
            p.setPen(QPen(QColor("#485970" if self.isEnabled() else "#949fb0"), 1.6,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(-4, -2), QPointF(0, 2), QPointF(4, -2)])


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


class Inspector(QFrame):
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
    """只缓存窗口大小的柔光底图，滚动和鼠标移动时不重复生成。"""

    surface = None

    def texture(self):
        if self.surface is None or self.surface.size() != self.size():
            self.surface = QPixmap(self.size())
            with QPainter(self.surface) as p:
                rect = QRectF(self.rect())
                p.fillRect(rect, gradient(rect, "#e1efff", "#f2f6fc", "#dae7fd"))
                for x, y, radius, tint in ((.06, .02, .54, "#a3e6ed"), (.86, .16, .43, "#c6c7ff"),
                                           (.79, .86, .52, "#abeae6"), (.18, 1, .48, "#d0c9fc")):
                    glow = QRadialGradient(x*self.width(), y*self.height(), radius*self.width())
                    color = QColor(tint)
                    glow.setColorAt(0, color)
                    color.setAlpha(0)
                    glow.setColorAt(1, color)
                    p.fillRect(rect, glow)
        return self.surface

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(0, 0, self.texture())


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

        if name == "photo":
            p.drawRoundedRect(QRectF(2, 3, 16, 14), 3, 3)
            p.drawEllipse(QPointF(13, 7), 1.25, 1.25)
            line((2, 13), (7, 8), (13, 14), (16, 11), (18, 13))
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
        elif name == "dot":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(10, 10), 5, 5)
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def paint_welcome(p, rect, title, caption, active=False):
    """远山、日光与玻璃相片都按画布比例现场绘制。"""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    area = QRectF(rect)
    p.fillRect(area, gradient(area, "#76bffa", "#d2edff", "#f4ddfd"))
    w, h = area.width(), area.height()
    sun = QPointF(w*.83, h*.16)
    glow = QRadialGradient(sun, .46*w)
    glow.setColorAt(0, QColor("#fff6db"))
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
    p.translate(area.center())
    scale = min(1.22, w/365, h/280)
    p.scale(scale, scale)
    # 半透明高光边和柔和投影让说明浮在景色之上。
    box = QRectF(-144, -94, 288, 188)
    for step in range(14, 0, -1):
        p.setBrush(QColor(24, 65, 128, 3))
        p.drawRoundedRect(box.adjusted(-step, 7-step, step, 7+step), 34+step, 34+step)
    p.setPen(QPen(QColor(255, 255, 255, 224), 1.4))
    p.setBrush(gradient(box, "#ebffffff", "#d4e7f5ff", "#cce7e7ff"))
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
        p.setPen(QColor(color))
        p.drawText(QRectF(-144, y, 288, 24), Qt.AlignmentFlag.AlignCenter, text)
    p.restore()
