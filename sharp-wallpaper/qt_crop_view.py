"""以正向原图像素为坐标的 Qt 裁切画布。"""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from qt_design import CANVAS, paint_welcome, surround


class CropView(QGraphicsView):
    changed = Signal()
    choose_photo = Signal()
    dropped_photo = Signal(str)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setBackgroundBrush(QColor(CANVAS))
        self.drag_active = False
        self.setAccessibleName("选择或拖入照片")
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.bounds = QRectF()
        self.crop = QRectF()
        self.unit = None
        self.gesture = None
        self.zoom = 1.0

    def set_photo(self, pixmap, width, height):
        self.scene().clear()
        item = self.scene().addPixmap(pixmap)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setTransform(QTransform.fromScale(width / pixmap.width(), height / pixmap.height()))
        self.bounds = QRectF(0, 0, width, height)
        self.scene().setSceneRect(self.bounds)
        self.unit = self.gesture = None
        self.crop = QRectF(self.bounds)
        self.fit_photo()
        self.changed.emit()

    def fit_photo(self):
        self.zoom = 1.0
        if not self.bounds.isEmpty():
            self.fitInView(self.bounds, Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.zoom == 1:
            self.fit_photo()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if self.bounds.isEmpty() or not delta:
            return super().wheelEvent(event)
        target = min(8.0, max(1.0, self.zoom * 1.2 ** (delta / 120)))
        if target == 1:
            self.fit_photo()
        else:
            self.scale(target / self.zoom, target / self.zoom)
            self.zoom = target
        event.accept()

    def crop_pixels(self):
        return tuple(map(int, self.crop.getRect()))

    def fit_size(self, width, height):
        if self.unit:
            u, v = self.unit
            steps = min(width // u, height // v)
            return u * steps, v * steps
        return width, height

    def set_ratio(self, unit):
        self.unit = unit
        if unit and not self.bounds.isEmpty():
            w, h = self.fit_size(int(self.bounds.width()), int(self.bounds.height()))
            center = self.crop.center()
            self.crop = self.bounded_rect(round(center.x() - w / 2), round(center.y() - h / 2), w, h)
            self.refresh_crop()

    def bounded_rect(self, x, y, w, h):
        return QRectF(max(0, min(x, self.bounds.width() - w)),
                      max(0, min(y, self.bounds.height() - h)), w, h)

    def refresh_crop(self):
        self.viewport().update()
        self.changed.emit()

    def corners(self):
        return (self.crop.topLeft(), self.crop.topRight(), self.crop.bottomRight(), self.crop.bottomLeft())

    def hit_corner(self, position):
        # 手柄命中范围使用屏幕坐标，不会随照片缩放而变小。
        for i, corner in enumerate(self.corners()):
            offset = self.mapFromScene(corner) - position
            if max(abs(offset.x()), abs(offset.y())) <= 9:
                return i
        return None

    def source_point(self, position):
        p = self.mapToScene(position)
        return QPointF(max(0, min(self.bounds.width(), round(p.x()))),
                       max(0, min(self.bounds.height(), round(p.y()))))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        if self.bounds.isEmpty():
            self.choose_photo.emit()
            return
        pos = event.position().toPoint()
        self.pressed_at = pos
        point = self.source_point(pos)
        corner = self.hit_corner(pos)
        if corner is not None:
            self.gesture = "resize"
            self.anchor = self.corners()[(corner + 2) % 4]
        elif not self.bounds.contains(self.mapToScene(pos)):
            return
        elif self.crop.contains(point) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.gesture = "move"
            self.start_rect = QRectF(self.crop)
            self.anchor = point
        else:
            self.gesture = "resize"
            self.anchor = point
        self.viewport().update()
        event.accept()

    def update_drag(self, pos):
        delta = self.source_point(pos) - self.anchor
        if self.gesture == "move":
            r = self.start_rect.translated(delta)
            self.crop = self.bounded_rect(r.x(), r.y(), r.width(), r.height())
        else:
            w, h = self.fit_size(int(abs(delta.x())), int(abs(delta.y())))
            if not w or not h:
                return
            x = self.anchor.x() - (w if delta.x() < 0 else 0)
            y = self.anchor.y() - (h if delta.y() < 0 else 0)
            self.crop = QRectF(x, y, w, h)
        self.refresh_crop()

    def mouseMoveEvent(self, event):
        if self.bounds.isEmpty():
            return
        pos = event.position().toPoint()
        if self.gesture:
            self.update_drag(pos)
            return
        corner = self.hit_corner(pos) if not self.bounds.isEmpty() else None
        cursor = Qt.CursorShape.CrossCursor
        if corner is not None:
            cursor = (Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeBDiagCursor)[corner % 2]
        elif self.crop.contains(self.mapToScene(pos)):
            cursor = Qt.CursorShape.SizeAllCursor
        self.viewport().setCursor(cursor)

    def mouseReleaseEvent(self, event):
        if self.gesture and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if pos != self.pressed_at:
                self.update_drag(pos)
            self.gesture = None
            self.viewport().update()
        else:
            super().mouseReleaseEvent(event)

    def drawForeground(self, painter, rect):
        if self.bounds.isEmpty():
            painter.resetTransform()
            paint_welcome(painter, self.viewport().rect(), "松开以导入照片" if self.drag_active else "拖入照片，或点击选择",
                          "支持 JPG 和 PNG 格式", self.drag_active)
            return
        mask = QPainterPath()
        mask.addRect(self.bounds)
        mask.addRect(self.crop)
        painter.fillPath(mask, QColor(0, 0, 0, 128))
        pixel = 1 / self.transform().m11()
        pen = QPen(QColor("#ffffff"))
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawRect(self.crop)
        if self.gesture:
            pen.setColor(QColor(255, 255, 255, 125))
            painter.setPen(pen)
            for fraction in (1 / 3, 2 / 3):
                x = self.crop.left() + fraction * self.crop.width()
                y = self.crop.top() + fraction * self.crop.height()
                painter.drawLine(QPointF(x, self.crop.top()), QPointF(x, self.crop.bottom()))
                painter.drawLine(QPointF(self.crop.left(), y), QPointF(self.crop.right(), y))
        for p in self.corners():
            painter.fillRect(QRectF(p.x()-3*pixel, p.y()-3*pixel, 6*pixel, 6*pixel), QColor("#ffffff"))

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self.viewport()) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            frame = QRectF(self.viewport().rect())
            outside = QPainterPath()
            outside.addRect(frame.adjusted(-1, -1, 1, 1))
            outside.addRoundedRect(frame, 15, 15)
            painter.fillPath(outside, surround(self.viewport()))
            if self.drag_active:
                painter.setPen(QPen(QColor("#71bcff"), 3))
                painter.drawRoundedRect(frame.adjusted(2, 2, -2, -2), 13, 13)

    def keyPressEvent(self, event):
        if self.bounds.isEmpty() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.choose_photo.emit()
            return
        super().keyPressEvent(event)

    @staticmethod
    def local_photo(event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = urls[0].toLocalFile()
            if path.lower().endswith((".jpg", ".jpeg", ".png")):
                return path
        return None

    def dragEnterEvent(self, event):
        if self.local_photo(event):
            self.drag_active = True
            self.viewport().update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.drag_active = False
        self.viewport().update()
        event.accept()

    def dragMoveEvent(self, event):
        if self.local_photo(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.drag_active = False
        self.viewport().update()
        path = self.local_photo(event)
        if path:
            self.dropped_photo.emit(path)
            event.acceptProposedAction()
