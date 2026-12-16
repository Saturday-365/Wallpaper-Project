"""工作台各页共用的颜色、控件和空画布。"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QComboBox, QFrame, QLineEdit, QListView, QScrollArea, QStyle, QStyledItemDelegate,
    QStyleOptionFrame, QVBoxLayout, QWidget,
)


SURFACE = "#f5f6f9"
CANVAS = "#191d26"
ACCENT = "#0968db"

STYLE = """
QMainWindow, QWidget#root, ModelPage, GuidePage, QTabWidget::pane { background: #f5f6f9; border: none; }
QWidget { font-family: "Microsoft YaHei UI"; font-size: 14px; color: #1d2430; }
QLabel { background: transparent; }
QLabel#heading { font-size: 23px; font-weight: bold; }
QLabel#section { font-size: 15px; font-weight: bold; }
QLabel#muted { font-size: 13px; color: #5e697a; }
QLabel#value { color: #075cc5; font-weight: bold; }
QLabel#value:disabled { color: #818999; }
QLabel:disabled, QCheckBox:disabled { color: #818999; }
QFrame#panel { background: #ffffff; border: 1px solid #dfe3eb; border-radius: 16px; }
QScrollArea#inspector, QWidget#contents { border: 0; background: white; }
QScrollBar:vertical { width: 7px; background: transparent; }
QScrollBar::handle:vertical { background: #c6cdd9; min-height: 28px; border-radius: 3px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QPushButton, QComboBox, QLineEdit {
    border: 1px solid #d7dce6; border-radius: 8px; padding: 6px 10px;
    background: #ffffff; min-height: 18px; }
QLineEdit, QComboBox { background: #f7f8fb; padding: 6px 8px; }
QLineEdit { selection-background-color: #0968db; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { width: 22px; border: none; }
QComboBox::down-arrow { image: none; }
QPushButton:hover, QComboBox:hover:enabled { border-color: #b6cdf2; background: #edf4ff; color: #0958b8; }
QPushButton:pressed { background: #d9e8ff; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border-color: #217cef; }
QLineEdit:focus { background: #ffffff; }
QPushButton#primary { background: #0968db; color: white; border-color: #0968db;
    font-weight: bold; padding: 9px 16px; border-radius: 10px; }
QPushButton#primary:hover { background: #1277ee; }
QPushButton#primary:pressed { background: #0054bb; }
QPushButton#primary:focus { border-color: #043e90; }
QPushButton#soft { background: #e2eeff; color: #0759ba; border-color: transparent; font-weight: bold; }
QPushButton#soft:hover { background: #cfe3ff; }
QPushButton#soft:focus { border-color: #217cef; }
QPushButton:disabled, QPushButton#soft:disabled, QComboBox:disabled, QLineEdit:disabled {
    background: #f2f4f8; color: #788294; border-color: #e6e9ef; }
QPushButton#primary:disabled { background: #e2e9f5; color: #64758e; border-color: transparent; }
QListView#choices { background: #ffffff; color: #1d2430; border: 1px solid #c5cedd;
    selection-background-color: #0968db; selection-color: white; outline: none; padding: 3px; }
QListView#choices::item { padding: 6px 9px; border-radius: 5px; }
QListView#choices::item:hover:!selected { background: #eaf1ff; color: #10487e; }
QListView#choices::item:selected { background: #0968db; color: white; }
QListView#choices::item:disabled { color: #858fa0; }
QProgressBar { min-height: 5px; max-height: 5px; border: none; background: #e3e8f0; border-radius: 2px; }
QProgressBar::chunk { background: #1278ee; border-radius: 2px; }
QTabWidget::tab-bar { alignment: center; }
QTabBar { background: #e8ebf1; border-radius: 12px; }
QTabBar::tab { padding: 8px 19px; color: #475365; border: 1px solid transparent;
    border-radius: 9px; margin: 3px 2px; }
QTabBar::tab:!selected:hover { background: #f2f5fa; color: #1255a6; }
QTabBar::tab:selected { background: white; color: #075cc5; font-weight: bold; border-color: #d9dfea; }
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
        self.controls.setSpacing(8)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)


def paint_welcome(p, rect, title, caption, active=False):
    """矢量绘制叠放的风景照片，适配高分屏和窄窗口。"""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    area = QRectF(rect)
    sky = QLinearGradient(area.topLeft(), area.bottomRight())
    sky.setColorAt(0, QColor("#101d32"))
    sky.setColorAt(.58, QColor("#1b2542"))
    sky.setColorAt(1, QColor("#272446"))
    p.fillRect(area, sky)
    p.translate(area.center())
    scale = min(1.2, area.width()/390, area.height()/300)
    p.scale(scale, scale)
    glow = QRadialGradient(0, -28, 245)
    glow.setColorAt(0, QColor(87, 137, 244, 88 if not active else 160))
    glow.setColorAt(1, QColor(87, 137, 244, 0))
    p.fillRect(QRectF(-250, -280, 500, 500), glow)
    p.translate(0, -36)
    p.setPen(QPen(QColor(222, 238, 255, 110), 1.2))
    for angle, color in [(-13, "#447ae1"), (10, "#937cec")]:
        p.save()
        p.translate(angle * 1.35, -8)
        p.rotate(angle)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(-65, -42, 130, 84), 12, 12)
        p.restore()
    p.save()
    photo = QPainterPath()
    photo.addRoundedRect(QRectF(-68, -40, 136, 88), 12, 12)
    p.setClipPath(photo)
    sky = QLinearGradient(0, -40, 0, 46)
    for stop, color in [(0, "#72b6ff"), (.53, "#ffd5c6"), (1, "#d5bbfb")]:
        sky.setColorAt(stop, QColor(color))
    p.fillPath(photo, sky)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#fff6da"))
    p.drawEllipse(QPointF(28, -12), 13, 13)
    for color, points in [("#807cd5", (-20, -44, 5, 32, 70, -9)),
                          ("#4a61bf", (-18, 36, 14, -20, 70, 4)),
                          ("#263c90", (-8, -15, 12, 38, 70, 22))]:
        path = QPainterPath(QPointF(-70, points[2]))
        path.cubicTo(*points)
        path.lineTo(70, 50)
        path.lineTo(-70, 50)
        p.fillPath(path, QColor(color))
    p.restore()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(photo)
    font = p.font()
    for text, y, size, color, weight in [(title, 78, 18, "#ffffff", QFont.Weight.DemiBold),
                                         (caption, 108, 12, "#c1cde5", QFont.Weight.Normal)]:
        font.setPixelSize(size)
        font.setWeight(weight)
        p.setFont(font)
        p.setPen(QColor(color))
        p.drawText(QRectF(-190, y, 380, 24), Qt.AlignmentFlag.AlignCenter, text)
    p.restore()
