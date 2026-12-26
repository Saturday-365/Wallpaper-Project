"""扩图工作区，预览使用缩略图，导出读取完整原片。"""

import json
import math
from pathlib import Path

from PySide6.QtCore import QProcess, QPointF, QSignalBlocker, QTemporaryDir, QTimer, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QShortcut, QTransform, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QDoubleSpinBox, QPlainTextEdit, QPushButton, QSlider,
    QVBoxLayout, QWidget, QSpinBox, QDialog, QCheckBox, QDialogButtonBox,
)
from PIL import Image

from export_wallpaper import APP_DIR, RUNTIME
from outpaint import DIRECTIONS, FILL, ORIGINAL, PRESETS, REFERENCE, frame, gaps, prompt_text, reference_size
from expand_repair import detect, repair_mask
from qt_clipboard import copy_png, copy_text
from qt_design import ChoiceBox, Inspector, PathEdit, paint_welcome
from qt_workspace_pages import paragraph


class MaskPreview(QWidget):
    def __init__(self, patch, box, solid):
        super().__init__()
        self.patch, self.box, self.solid = patch, box, solid
        self.setFixedSize(480, 208)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.anchor = None

    def mousePressEvent(self, event):
        self.anchor = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.anchor is None:
            return
        point = event.position().toPoint()
        x = max(0, min(479, point.x()))
        y = max(0, min(207, point.y()))
        self.box = (min(self.anchor.x(), x), min(self.anchor.y(), y),
                    max(self.anchor.x(), x)+1, max(self.anchor.y(), y)+1)
        self.update()

    def mouseReleaseEvent(self, event):
        self.anchor = None

    def paintEvent(self, event):
        mask = repair_mask(self.patch, self.box, self.solid.isChecked())
        overlay = Image.new("RGB", self.patch.size, "#ff4060")
        preview = Image.composite(Image.blend(self.patch, overlay, .52), self.patch, mask)
        data = preview.tobytes()
        with QPainter(self) as painter:
            painter.drawImage(0, 0, QImage(data, 480, 208, 1440, QImage.Format.Format_RGB888))
            painter.setPen(QPen(QColor("#55eaff"), 1))
            x, y, right, bottom = self.box
            painter.drawRect(x, y, right-x-1, bottom-y-1)


class ExpansionCanvas(QWidget):
    dropped = Signal(str)
    choose = Signal()
    turned = Signal(float)
    moved = Signal(int, int)
    zoomed = Signal(int, float, float)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumSize(260, 180)
        self.photo = None
        self.angle = 0.
        self.rotation_start = None
        self.thirds = self.horizon = False
        self.snap = True
        self.edge_snap = True
        self.target = None
        self.drag = None

    def viewport(self):
        width, height = self.target[0] if self.target else self.size_px
        scale = min((self.width()-12) / width, (self.height()-12) / height)
        box = QRectF(0, 0, width * scale, height * scale)
        box.moveCenter(QRectF(self.rect()).center())
        return box, scale

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.dropped.emit(event.mimeData().urls()[0].toLocalFile())
        event.acceptProposedAction()

    def photo_rect(self):
        box, scale = self.viewport()
        x, y = self.target[1]
        w, h = self.scaled
        return QRectF(box.x()+x*scale, box.y()+y*scale, w*scale, h*scale)

    def handle(self):
        rect = self.photo_rect()
        return rect.center() + QTransform().rotate(self.angle).map(QPointF(0, -rect.height()/2+15))

    def extents(self):
        # 用旋转后外接框的半宽、半高计算四条吸附边。
        w, h = self.scaled
        rad = math.radians(self.angle)
        cos, sin = abs(math.cos(rad)), abs(math.sin(rad))
        return (w*cos + h*sin)/2, (h*cos + w*sin)/2

    def snap_edges(self, origin):
        threshold = 8 / self.viewport()[1]
        result = []
        for pos, size, extent, limit in zip(origin, self.scaled, self.extents(), self.target[0]):
            edges = (extent-size/2, limit-extent-size/2)
            closest = min(edges, key=lambda edge: abs(edge-pos))
            result.append(round(closest if abs(closest-pos) <= threshold else pos))
        return result

    def bearing(self, point):
        delta = point - self.photo_rect().center()
        return math.degrees(math.atan2(delta.y(), delta.x()))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.photo is None:
            self.choose.emit()
        elif self.target and self.viewport()[0].contains(event.position()):
            if (event.position()-self.handle()).manhattanLength() < 15:
                self.rotation_start = self.bearing(event.position()) - self.angle
            else:
                self.drag = event.position(), self.target[1]
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.rotation_start is not None and self.target:
            angle = self.bearing(event.position()) - self.rotation_start
            if self.snap and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                angle = round(angle/15)*15
            self.turned.emit(angle)
        elif self.drag and self.target:
            point, (x, y) = self.drag
            delta = (event.position() - point) / self.viewport()[1]
            origin = (round(x + delta.x()), round(y + delta.y()))
            if self.edge_snap and not event.modifiers() & Qt.KeyboardModifier.AltModifier:
                origin = self.snap_edges(origin)
            self.moved.emit(*origin)

    def mouseReleaseEvent(self, event):
        self.drag = self.rotation_start = None
        self.unsetCursor()

    def wheelEvent(self, event):
        if self.target and event.angleDelta().y():
            box, scale = self.viewport()
            if box.contains(event.position()):
                step = 1 if event.angleDelta().y() > 0 else -1
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    self.turned.emit(self.angle + step*.1)
                else:
                    anchor = (event.position() - box.topLeft()) / scale
                    self.zoomed.emit(step*5, anchor.x(), anchor.y())
                event.accept()
                return
        event.ignore()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()), 18, 18)
            painter.setClipPath(path)
            if self.photo is None:
                paint_welcome(painter, self.rect(), "拖入要扩展的照片", "或点击选择 JPG / PNG")
                return
            painter.fillRect(self.rect(), QColor("#161c2b"))
            box, scale = self.viewport()
            painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
            painter.fillRect(box, QColor(FILL))
            if not self.target:
                return
            original = self.photo_rect()
            painter.save()
            painter.translate(original.center())
            painter.rotate(self.angle)
            painter.translate(-original.center())
            painter.drawPixmap(original, self.photo, QRectF(self.photo.rect()))
            painter.setPen(QPen(QColor("#ccffffff"), 1.2, Qt.PenStyle.DashLine))
            painter.drawRect(original)
            painter.restore()
            painter.setPen(QPen(QColor("#bfffffff"), 1))
            if self.thirds:
                for fraction in (1/3, 2/3):
                    x = box.left()+fraction*box.width()
                    y = box.top()+fraction*box.height()
                    painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
                    painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            if self.horizon:
                painter.drawLine(QPointF(box.left(), box.center().y()), QPointF(box.right(), box.center().y()))
            painter.setBrush(QColor("#146de6"))
            painter.drawEllipse(self.handle(), 10, 10)
            painter.drawText(QRectF(self.handle()-QPointF(10, 10), self.handle()+QPointF(10, 10)),
                             Qt.AlignmentFlag.AlignCenter, "↻")


class ExpandPage(QWidget):
    def __init__(self, studio, ratios, loader):
        super().__init__()
        self.studio, self.loader = studio, loader
        self.source = self.output = None
        self.source_stamp = None
        self.original_preview = self.clean_path = None
        self.temp = QTemporaryDir()
        self.action = None
        self.result_path = None
        self.history = []
        self.history_index = -1
        self.record_timer = QTimer(self, singleShot=True, interval=300)
        self.record_timer.timeout.connect(self.record)
        self.edited_prompt = None
        self.prompt_key = None
        self.anchor = None
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_lines)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        page = QVBoxLayout(self)
        page.setContentsMargins(22, 16, 22, 18)
        page.setSpacing(14)
        header = QHBoxLayout()
        title = QLabel("GPT 扩图助手")
        title.setObjectName("heading")
        header.addWidget(title)
        header.addStretch()
        self.use_current = QPushButton("使用制作页原图")
        self.use_current.clicked.connect(lambda: self.open(self.studio.photo))
        header.addWidget(self.use_current)
        self.choose = QPushButton("选择照片…")
        self.choose.setObjectName("soft")
        self.choose.clicked.connect(self.pick)
        header.addWidget(self.choose)
        self.reveal = QPushButton("打开保存位置")
        self.reveal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output))))
        self.reveal.setEnabled(False)
        header.addWidget(self.reveal)
        page.addLayout(header)
        main = QHBoxLayout()
        main.setSpacing(16)
        page.addLayout(main, 1)
        self.canvas = ExpansionCanvas()
        self.canvas.choose.connect(self.pick)
        self.canvas.dropped.connect(self.open)
        main.addWidget(self.canvas, 1)
        self.panel = Inspector()
        main.addWidget(self.panel)
        body = self.panel.controls

        def heading(text):
            label = QLabel(text)
            label.setObjectName("section")
            body.addWidget(label)

        def choice(label, options):
            row = QHBoxLayout()
            control = ChoiceBox()
            control.caption = QLabel(label)
            row.addWidget(control.caption)
            control.setAccessibleName(label)
            for name, value in options:
                control.addItem(name, value)
            row.addWidget(control, 1)
            body.addLayout(row)
            return control

        heading("图片构图")
        self.ratio = choice("目标比例", [(k, v) for k, v in ratios.items() if v] + [("自定义", None)])
        self.custom = QLineEdit("32:9")
        self.custom.setAccessibleName("自定义宽高比例")
        self.custom.setPlaceholderText("宽:高，例如 32:9")
        body.addWidget(self.custom)
        self.minimum = choice("画布尺寸", [("适配原图", 0), ("长边 1920", 1920), ("长边 2560", 2560), ("长边 3840", 3840)])
        self.dimensions = paragraph("选择照片后显示输出尺寸")
        self.dimensions.setObjectName("muted")
        body.addWidget(self.dimensions)
        row = QHBoxLayout()
        row.addWidget(QLabel("原图缩放"))
        self.zoom = QSpinBox()
        self.zoom.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.zoom.setMinimumWidth(64)
        self.zoom.setAccessibleName("原图缩放百分比")
        self.zoom.setRange(10, 500)
        self.zoom.setSuffix("%")
        self.zoom.setValue(100)
        self.zoom.setKeyboardTracking(False)
        row.addWidget(self.zoom)
        row.addStretch()
        for label, action in (("居中", self.center), ("复位", self.reset_frame)):
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        body.addLayout(row)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(10, 500)
        self.slider.setValue(100)
        self.slider.setAccessibleName("原图缩放")
        body.addWidget(self.slider)
        self.slider.valueChanged.connect(self.zoom.setValue)
        self.zoom.valueChanged.connect(self.slider.setValue)
        self.zoom.valueChanged.connect(self.scale_photo)
        self.canvas.moved.connect(self.move_photo)
        self.canvas.zoomed.connect(self.wheel_zoom)
        self.position, self.vertical = QSpinBox(), QSpinBox()
        self.axes = []
        for axis, (title, field) in enumerate((("横向", self.position), ("纵向", self.vertical))):
            row = QHBoxLayout()
            field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            field.setRange(-1000000, 1000000)
            field.setKeyboardTracking(False)
            field.setAccessibleName(title + "像素位置")
            field.valueChanged.connect(self.refresh)
            row.addWidget(QLabel(title))
            row.addWidget(field, 1)
            for label, step in (("−", -1), ("+", 1), ("居中", 0)):
                button = QPushButton(label)
                button.setAccessibleName(title + (f"微调 {step} 像素" if step else "居中"))
                button.setStyleSheet("padding: 3px 8px")
                button.setAutoRepeat(bool(step))
                button.clicked.connect(lambda checked=False, i=axis, d=step: self.adjust_axis(i, d))
                row.addWidget(button)
            body.addLayout(row)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(title + "位置")
            slider.setSingleStep(1)
            slider.valueChanged.connect(field.setValue)
            self.axes.append(slider)
            body.addWidget(slider)
        self.edge_snap = QCheckBox("拖动时吸附画布边框")
        self.edge_snap.setChecked(True)
        self.edge_snap.setToolTip("按住 Alt 拖动可临时关闭吸附")
        self.edge_snap.toggled.connect(lambda value: self.guide("edge_snap", value))
        body.addWidget(self.edge_snap)
        self.mark = choice("水印清理", [("关闭", ""), ("左下角", "left"), ("右下角", "right")])
        self.mark.setEnabled(False)
        self.remove_mark = QPushButton("去除水印")
        self.remove_mark.setObjectName("soft")
        self.remove_mark.setEnabled(False)
        self.remove_mark.clicked.connect(self.toggle_repair)
        self.mark_edit = QPushButton("调整水印选区")
        self.mark_edit.clicked.connect(self.edit_mask)
        self.mark_edit.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(self.mark_edit)
        row.addWidget(self.remove_mark)
        body.addLayout(row)
        self.repair_info = QLabel()
        self.repair_info.setWordWrap(True)
        self.repair_info.setObjectName("muted")
        body.addWidget(self.repair_info)
        self.mark.currentIndexChanged.connect(self.reset_repair)
        row = QHBoxLayout()
        row.addWidget(QLabel("旋转"))
        self.angle = QDoubleSpinBox()
        self.angle.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.angle.setRange(-180, 180)
        self.angle.setDecimals(1)
        self.angle.setSingleStep(.1)
        self.angle.setSuffix("°")
        self.angle.setKeyboardTracking(False)
        for field in (self.position, self.vertical, self.angle, self.zoom):
            field.setAlignment(Qt.AlignmentFlag.AlignCenter)
            field.setMinimumHeight(30)
        self.angle.setAccessibleName("旋转角度，正值为顺时针")
        row.addWidget(self.angle, 1)
        for title, delta in (("↶90°", -90), ("归零", 0), ("↷90°", 90)):
            button = QPushButton(title)
            button.setStyleSheet("padding: 4px 6px")
            button.clicked.connect(lambda checked=False, d=delta: self.turn(self.angle.value()+d if d else 0))
            row.addWidget(button)
        body.addLayout(row)
        self.rotation = QSlider(Qt.Orientation.Horizontal)
        self.rotation.setAccessibleName("旋转角度")
        self.rotation.setRange(-1800, 1800)
        self.rotation.valueChanged.connect(lambda value: self.angle.setValue(value/10))
        self.angle.valueChanged.connect(lambda value: self.rotation.setValue(round(value*10)))
        self.angle.valueChanged.connect(self.refresh)
        self.canvas.turned.connect(self.turn)
        body.addWidget(self.rotation)
        row = QHBoxLayout()
        for label, key in (("三分线", "thirds"), ("水平线", "horizon"), ("15° 吸附", "snap")):
            check = QCheckBox(label)
            check.setChecked(getattr(self.canvas, key))
            check.toggled.connect(lambda value, name=key: self.guide(name, value))
            row.addWidget(check)
        body.addLayout(row)
        hint = paragraph("拖动照片，滚轮缩放。拖蓝点旋转，按住 Shift 吸附，Shift + 滚轮微调。")
        hint.setObjectName("muted")
        body.addWidget(hint)
        heading("GPT 扩图")
        self.mode = choice("上传方式", [("参考图 + 高清原图", False), ("仅构图参考图", True)])
        self.preset = choice("扩图风格", [(name, name) for name in PRESETS])
        self.language = choice("提示语言", [("中文", False), ("English", True)])
        self.direction_fields = {}
        examples = {"top": "例如补全发顶和背景", "bottom": "例如延伸前臂与衣袖",
                    "left": "例如延续虚化背景", "right": "例如留出图标空间"}
        for key, (title, _) in DIRECTIONS.items():
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(QLabel(title))
            field = QLineEdit()
            field.setPlaceholderText(examples[key])
            field.setAccessibleName(title + "扩图要求")
            field.textChanged.connect(self.refresh)
            layout.addWidget(field, 1)
            row.hide()
            body.addWidget(row)
            self.direction_fields[key] = field
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("补充要求，例如延续海边背景，右侧留出桌面图标空间")
        self.notes.setAccessibleName("补充要求")
        self.notes.setFixedHeight(82)
        body.addWidget(self.notes)
        body.addWidget(QLabel("素材保存位置"))
        row = QHBoxLayout()
        self.dest = PathEdit(studio.settings.value("expandFolder", studio.destination.text(), type=str))
        self.dest.setAccessibleName("扩图素材保存位置")
        self.dest.textChanged.connect(self.dest.setToolTip)
        self.dest.setToolTip(self.dest.text())
        row.addWidget(self.dest, 1)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        body.addLayout(row)
        body.addStretch()
        row = QHBoxLayout()
        self.edit = QPushButton("查看与编辑提示词")
        self.copy = QPushButton("复制提示词")
        self.edit.clicked.connect(self.edit_prompt)
        self.copy.clicked.connect(self.copy_prompt)
        row.addWidget(self.edit)
        row.addWidget(self.copy)
        self.panel.layout().addLayout(row)
        self.generate = QPushButton("导出 GPT 扩图素材")
        self.generate.setObjectName("primary")
        self.generate.clicked.connect(self.export)
        self.panel.layout().addWidget(self.generate)
        footer = QHBoxLayout()
        self.status = paragraph("选择照片，调整构图后导出扩图素材。")
        self.status.setObjectName("muted")
        footer.addWidget(self.status, 1)
        self.copy_images = []
        for title, filename in (("复制参考图", REFERENCE), ("复制原图", ORIGINAL)):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, name=filename: self.copy_image(name))
            self.copy_images.append(button)
            footer.addWidget(button)
        chat = QPushButton("前往 ChatGPT ↗")
        chat.setObjectName("soft")
        chat.clicked.connect(self.open_chat)
        footer.addWidget(chat)
        page.addLayout(footer)
        for signal in (self.ratio.currentIndexChanged, self.custom.textChanged, self.minimum.currentIndexChanged):
            signal.connect(self.center)
        for signal in (self.notes.textChanged, self.language.currentIndexChanged, self.preset.currentIndexChanged,
                       self.mode.currentIndexChanged):
            signal.connect(self.refresh)
        for key, step in (("Ctrl+Z", -1), ("Ctrl+Y", 1)):
            shortcut = QShortcut(key, self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda delta=step: self.history_step(delta))
        self.refresh()

    def guide(self, key, value):
        setattr(self.canvas, key, value)
        self.canvas.update()

    def turn(self, angle):
        self.angle.setValue((angle+180) % 360 - 180)

    @staticmethod
    def python():
        return RUNTIME / ("python/python.exe" if (RUNTIME / "python").is_dir() else "venv/Scripts/python.exe")

    def showEvent(self, event):
        self.use_current.setEnabled(bool(self.studio.photo) and not self.busy())
        if not self.studio.settings.contains("expandFolder") and not self.source:
            self.dest.setText(self.studio.destination.text())
        super().showEvent(event)

    def busy(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择照片", "", "照片 (*.jpg *.jpeg *.png)")
        if path:
            self.open(path)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "素材保存位置", self.dest.text())
        if path:
            self.dest.setText(path)

    def open(self, path):
        try:
            info = Path(path).stat()
            corners = {}
            photo, w, h = self.loader(path, corners)
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "无法打开照片", str(exc))
            return
        self.source = Path(path).resolve()
        self.source_stamp = (info.st_size, info.st_mtime_ns)
        self.repair_info.clear()
        self.original_preview = photo
        self.clean_path = None
        self.output = None
        self.canvas.photo, self.canvas.size_px = photo, (w, h)
        self.corners = corners
        self.masks = {}
        for side, patch in corners.items():
            box = detect(patch)
            if box:
                self.masks[side] = (box, False)
        self.mark.setEnabled(bool(corners))
        self.mark.blockSignals(True)
        side = next(iter(self.masks)) if len(self.masks) == 1 else ""
        self.mark.setCurrentIndex(self.mark.findData(side))
        self.mark.blockSignals(False)
        self.history.clear()
        self.history_index = -1
        self.prompt_key = None
        self.reset_frame()
        self.record()

    def edit_mask(self):
        side = self.mark.currentData()
        box, solid = self.masks.get(side, ((10, 122, 470, 202), False))
        dialog = QDialog(self)
        dialog.setWindowTitle("调整水印选区")
        body = QVBoxLayout(dialog)
        body.addWidget(QLabel("拖动重画选区，红色部分将在扩图前修补。"))
        checkbox = QCheckBox("整框修补（适用于漏检的文字）")
        checkbox.setChecked(solid)
        view = MaskPreview(self.corners[side], box, checkbox)
        checkbox.toggled.connect(lambda: view.update())
        body.addWidget(view)
        body.addWidget(checkbox)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")

        def confirm():
            mask = repair_mask(view.patch, view.box, checkbox.isChecked())
            if mask.getbbox() is None:
                QMessageBox.information(dialog, "调整选区", "没有检测到文字，请重画选区或勾选整框修补。")
            elif mask.getextrema()[0] == 255:
                QMessageBox.information(dialog, "调整选区", "请缩小选区，留出参考背景。")
            else:
                dialog.accept()

        buttons.accepted.connect(confirm)
        buttons.rejected.connect(dialog.reject)
        body.addWidget(buttons)
        if dialog.exec():
            self.masks[side] = (view.box, checkbox.isChecked())
            self.reset_repair()
        dialog.deleteLater()

    def reset_repair(self):
        self.repair_info.clear()
        self.clean_path = None
        self.canvas.photo = self.original_preview
        self.refresh()

    def toggle_repair(self):
        if self.clean_path:
            self.mark.setCurrentIndex(0)
        else:
            self.start_job("preview")

    def adjust_axis(self, axis, step):
        if not self.canvas.target:
            return
        field = (self.position, self.vertical)[axis]
        centered = round((self.canvas.target[0][axis]-self.canvas.scaled[axis])/2)
        field.setValue(field.value()+step if step else centered)

    def center(self):
        self.refresh(centered=True)

    def reset_frame(self):
        self.angle.setValue(0)
        self.zoom.blockSignals(True)
        self.zoom.setValue(100)
        self.zoom.blockSignals(False)
        self.slider.setValue(100)
        self.center()

    def move_photo(self, x, y):
        self.set_origin((x, y))
        self.refresh()

    def set_origin(self, origin):
        for field, value in zip((self.position, self.vertical), origin):
            field.blockSignals(True)
            field.setValue(value)
            field.blockSignals(False)

    def wheel_zoom(self, delta, x, y):
        self.anchor = (x, y)
        self.zoom.setValue(self.zoom.value() + delta)
        self.anchor = None

    def scale_photo(self):
        if not self.canvas.target:
            self.center()
            return
        canvas, origin = self.canvas.target
        anchor = self.anchor or tuple(c/2 for c in canvas)
        _, _, scaled = frame(self.canvas.size_px, self.unit, self.minimum.currentData(), self.zoom.value())
        # 保持鼠标下的照片像素在画布上的位置。
        new_origin = [round(point - (point-start)*new/old)
                      for point, start, new, old in zip(anchor, origin, scaled, self.canvas.scaled)]
        self.move_photo(*new_origin)

    def record(self):
        self.record_timer.stop()
        if not self.canvas.target:
            return
        state = (self.ratio.currentIndex(), self.custom.text(), self.minimum.currentIndex(),
                 self.zoom.value(), self.angle.value(), self.canvas.target[1])
        if self.history and self.history[self.history_index] == state:
            return
        self.history = self.history[:self.history_index+1][-99:] + [state]
        self.history_index = len(self.history)-1

    def history_step(self, delta):
        if self.busy():
            return
        self.record()
        index = self.history_index + delta
        if not 0 <= index < len(self.history):
            return
        self.history_index = index
        ratio, custom, minimum, zoom, angle, origin = self.history[index]
        with QSignalBlocker(self.ratio), QSignalBlocker(self.custom), QSignalBlocker(self.minimum), \
                QSignalBlocker(self.zoom), QSignalBlocker(self.angle):
            self.ratio.setCurrentIndex(ratio)
            self.custom.setText(custom)
            self.minimum.setCurrentIndex(minimum)
            self.zoom.setValue(zoom)
            self.slider.setValue(zoom)
            self.angle.setValue(angle)
            self.rotation.setValue(round(angle*10))
        self.move_photo(*origin)

    def refresh(self, *args, centered=False):
        self.output = self.canvas.target = None
        for button in (self.generate, self.edit, self.copy, self.remove_mark, *self.copy_images):
            button.setEnabled(False)
        self.reveal.setEnabled(False)
        self.copy_images[1].setVisible(not self.mode.currentData())
        self.custom.setVisible(self.ratio.currentData() is None)
        self.canvas.update()
        if not self.source:
            return
        side = self.mark.currentData()
        self.mark_edit.setEnabled(bool(side))
        self.remove_mark.setText("恢复原图" if self.clean_path else "去除水印")
        try:
            ratio = self.ratio.currentData()
            if not ratio:
                x, y = self.custom.text().replace("：", ":").split(":")
                ratio = int(x), int(y)
            origin = None if centered else (self.position.value(), self.vertical.value())
            canvas, origin, scaled = frame(self.canvas.size_px, ratio, self.minimum.currentData(),
                                           self.zoom.value(), origin)
        except (ValueError, OverflowError):
            self.dimensions.setText("请检查画布尺寸和宽高比，例如 32:9")
            self.status.setText("画布比例无效。")
            return
        self.unit = ratio
        self.canvas.target = canvas, origin
        self.canvas.scaled = scaled
        self.canvas.angle = self.angle.value()
        self.set_origin(origin)
        for slider, pos, length, extent, limit in zip(self.axes, origin, scaled, self.canvas.extents(), canvas):
            with QSignalBlocker(slider):
                slider.setRange(round(1-extent-length/2), round(limit+extent-length/2-1))
                slider.setPageStep(max(1, limit//100))
                slider.setValue(pos)
        self.directions = {}
        active = gaps(canvas, origin, scaled, self.canvas.angle)
        for key, field in self.direction_fields.items():
            field.parentWidget().setVisible(key in active)
            if key in active and field.text().strip():
                self.directions[key] = field.text().strip()
        self.record_timer.start()
        w, h = self.canvas.size_px
        rw, rh = reference_size(canvas, self.zoom.value())
        self.dimensions.setText(f"原图 {w} × {h}    画布 {canvas[0]} × {canvas[1]}\n参考图 {rw} × {rh}")
        # 检查旋转后的真实轮廓，包围盒相交时照片仍可能完全在画布外。
        rect = QRectF(*origin, *scaled)
        transform = QTransform().translate(rect.center().x(), rect.center().y()).rotate(self.canvas.angle)
        path = QPainterPath()
        path.addRect(QRectF(-scaled[0]/2, -scaled[1]/2, *scaled))
        shape = transform.map(path)
        bounds = QRectF(0, 0, *canvas)
        clip = QPainterPath()
        clip.addRect(bounds)
        visible = shape.intersected(clip).boundingRect()
        if min(visible.width(), visible.height()) < 1:
            self.status.setText("照片在画布外，请拖回或点击居中。")
            return
        if side and side not in self.masks:
            self.status.setText("请调整水印选区或关闭清理。")
            return
        text = prompt_text(canvas, origin, scaled, self.canvas.angle, self.preset.currentData(),
                           self.language.currentData(), self.notes.toPlainText(), self.directions, self.mode.currentData())
        if text != self.prompt_key:
            self.edited_prompt = None
            self.prompt_key = text
        self.remove_mark.setEnabled(bool(side))
        for button in (self.generate, self.edit, self.copy, *self.copy_images):
            button.setEnabled(True)
        if self.clean_path:
            self.status.setText("预览已去除水印，复制和导出将使用同一张清理图。")
        elif shape.contains(bounds.adjusted(.01, .01, -.01, -.01)):
            self.status.setText("照片已铺满画布。缩小或移动照片可留出扩图空间。")
        else:
            self.status.setText("蓝灰色区域待补全。" + (f"导出时清理{self.mark.currentText()}水印。" if side else ""))

    def prompt(self):
        return self.edited_prompt or self.prompt_key

    def edit_prompt(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("扩图提示词")
        dialog.resize(610, 520)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit(self.prompt())
        layout.addWidget(editor)
        layout.addWidget(paragraph("更改构图、风格、语言或补充要求时会重新生成提示词。"))
        row = QHBoxLayout()
        for title, action in (("恢复默认", lambda: editor.setPlainText(self.prompt_key)),
                              ("取消", dialog.reject), ("保存", dialog.accept)):
            button = QPushButton(title)
            button.clicked.connect(action)
            row.addWidget(button)
        layout.addLayout(row)
        if dialog.exec():
            edited = editor.toPlainText().strip() or self.prompt_key
            if edited != self.prompt():
                self.edited_prompt = edited
                self.refresh()
        dialog.deleteLater()

    def copy_prompt(self):
        try:
            copy_text(self.window(), self.prompt())
        except OSError as exc:
            self.status.setText(f"提示词复制失败：{exc}")
            return
        self.status.setText("提示词已复制，请粘贴到 ChatGPT。")

    def copy_image(self, filename):
        self.start_job("reference" if filename == REFERENCE else "original")

    def upload_hint(self):
        if self.mode.currentData():
            return "只上传构图参考图，再粘贴提示词。"
        return "先上传构图参考图，再上传高清原图，最后粘贴提示词。"

    def open_chat(self):
        if QDesktopServices.openUrl(QUrl("https://chatgpt.com/")):
            self.status.setText(self.upload_hint())
        else:
            self.status.setText("请在浏览器打开 https://chatgpt.com/")

    def set_busy(self, busy):
        for widget in (self.canvas, self.choose, self.panel, self.copy, self.edit, *self.copy_images):
            widget.setEnabled(not busy)
        self.use_current.setEnabled(not busy and bool(self.studio.photo))
        self.generate.setText("处理中…" if busy else "导出 GPT 扩图素材")
        self.reveal.setEnabled(bool(self.output) and not busy)

    def export(self):
        self.start_job("export")

    def start_job(self, action):
        if self.busy() or not self.canvas.target:
            return
        if action == "export":
            folder = Path(self.dest.text().strip())
            if not folder.is_absolute():
                self.status.setText("请选择完整的保存目录。")
                return
        else:
            if not self.temp.isValid():
                self.status.setText("无法创建临时目录。")
                return
            folder = Path(self.temp.path())
        try:
            info = self.source.stat()
        except OSError:
            self.status.setText("无法读取原片，请重新载入。")
            return
        if (info.st_size, info.st_mtime_ns) != self.source_stamp:
            self.status.setText("原片已更改，请重新载入。")
            return
        canvas, origin = self.canvas.target
        side = self.mark.currentData()
        data = dict(source_size=self.canvas.size_px, canvas=canvas, origin=origin, scaled=self.canvas.scaled,
                    angle=self.angle.value(), zoom=self.zoom.value(), watermark=[side, *self.masks[side]] if side else None,
                    single=self.mode.currentData(), directions=self.directions,
                    preset=self.preset.currentData(), notes=self.notes.toPlainText(), prompt=self.prompt(),
                    action=action, clean_path=str(self.clean_path) if self.clean_path else None)
        if not self.clean_path:
            self.repair_info.clear()
        else:
            data["repair_method"] = self.repair_info.text().removeprefix("本次修补：")
        self.action = action
        self.result_path = None
        self.set_busy(True)
        self.status.setText("正在准备素材…")
        self.process.start(str(self.python()), ["-B", "-X", "utf8", "-u", str(APP_DIR / "outpaint.py"),
                                                 str(self.source), str(folder)])
        # 通过标准输入传递用户编辑的多行文字，避免命令行转义和长度限制。
        self.process.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        self.process.closeWriteChannel()

    def read_lines(self):
        while self.process.canReadLine():
            kind, _, value = bytes(self.process.readLine()).decode("utf8", "replace").strip().partition("\t")
            if kind == "STAGE":
                self.status.setText(value)
            elif kind == "REPAIR":
                self.repair_info.setText("本次修补：" + value)
            elif kind == "RESULT":
                self.result_path = Path(value)

    def failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_busy(False)
            self.status.setText("无法启动素材处理进程，请检查运行库。")

    def finished(self, code, exit_status):
        self.read_lines()
        self.set_busy(False)
        errors = bytes(self.process.readAllStandardError()).decode("utf8", "replace").strip()
        result = self.result_path
        if code or exit_status != QProcess.ExitStatus.NormalExit or not result or not result.exists():
            self.status.setText("处理失败，请检查图片、保存目录或水印选区。")
            QMessageBox.warning(self, "处理失败", errors[-800:] or "素材处理进程异常退出。")
            return
        if self.action == "export":
            self.output = result
            self.reveal.setEnabled(True)
            self.studio.settings.setValue("expandFolder", str(result.parent))
            self.status.setText("素材已导出。" + self.upload_hint())
            return
        try:
            if self.action == "preview":
                self.canvas.photo, _, _ = self.loader(result)
                self.clean_path = result
                self.refresh()
            else:
                copy_png(self.window(), result)
                self.status.setText(f"已复制 {result.name}，请粘贴到 ChatGPT。")
        except (OSError, ValueError, MemoryError, Image.DecompressionBombError) as exc:
            self.status.setText(f"读取预览或复制失败：{exc}")
