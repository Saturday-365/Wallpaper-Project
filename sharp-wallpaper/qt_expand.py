"""扩图工作区，预览使用缩略图，导出读取完整原片。"""

import json
import math
from pathlib import Path

from PySide6.QtCore import QProcess, QPointF, QSignalBlocker, QTemporaryDir, QTimer, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QShortcut, QTransform, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QDoubleSpinBox, QPlainTextEdit,
    QVBoxLayout, QWidget, QSpinBox,
)
from PIL import Image

from export_wallpaper import APP_DIR, RUNTIME
from outpaint import DIRECTIONS, FILL, ORIGINAL, PRESETS, REFERENCE, frame, gaps, prompt_text, reference_size
from qt_photo import load_photo
from qt_clipboard import copy_png, copy_text
from qt_design import (
    Status, PhotoLabel, Button, Slider, Dialog, NumberField, CANVAS, Switch, Disclosure, ChoiceBox, Inspector, PathEdit, PhotoTarget,
)
from qt_workspace_pages import paragraph


class PixelField(NumberField, QSpinBox):
    pass


class AngleField(NumberField, QDoubleSpinBox):
    pass


class ExpansionCanvas(PhotoTarget):
    turned = Signal(float)
    moved = Signal(int, int)
    zoomed = Signal(int, float, float)

    def __init__(self):
        super().__init__()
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
            if self.welcome(painter, "拖入要扩展的照片"):
                return
            painter.fillRect(self.rect(), QColor(CANVAS))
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
    def __init__(self, studio, ratios):
        super().__init__()
        self.studio = studio
        self.source = self.output = None
        self.asset = None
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
        title = QLabel("GPT 扩图")
        title.setObjectName("heading")
        header.addWidget(title)
        self.filename = PhotoLabel()
        header.addWidget(self.filename, 1)
        self.use_current = Button("使用制作页照片")
        self.use_current.clicked.connect(lambda: self.studio.transfer(self, self.studio))
        header.addWidget(self.use_current)
        self.to_watermark = Button("去除水印")
        self.to_watermark.setEnabled(False)
        self.to_watermark.clicked.connect(lambda: self.studio.transfer(self.studio.watermark, self))
        header.addWidget(self.to_watermark)
        self.choose = Button("选择照片…")
        self.choose.setObjectName("soft")
        self.choose.clicked.connect(self.pick)
        self.reveal = Button("打开导出位置")
        self.reveal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output))))
        self.reveal.setEnabled(False)
        header.addWidget(self.reveal)
        header.addWidget(self.choose)
        page.addLayout(header)
        main = QHBoxLayout()
        main.setSpacing(16)
        page.addLayout(main, 1)
        self.canvas = ExpansionCanvas()
        self.canvas.choose.connect(self.pick)
        self.canvas.dropped.connect(lambda path: self.studio.import_photo(self, path))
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

        heading("画布与构图")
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
        self.zoom = PixelField()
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
            button = Button(label)
            button.clicked.connect(action)
            row.addWidget(button)
        body.addLayout(row)
        self.slider = Slider(Qt.Orientation.Horizontal)
        self.slider.setRange(10, 500)
        self.slider.setValue(100)
        self.slider.setAccessibleName("原图缩放")
        body.addWidget(self.slider)
        self.slider.valueChanged.connect(self.zoom.setValue)
        self.zoom.valueChanged.connect(self.slider.setValue)
        self.zoom.valueChanged.connect(self.scale_photo)
        self.canvas.moved.connect(self.move_photo)
        self.canvas.zoomed.connect(self.wheel_zoom)
        main_body = body
        self.precision = Disclosure("精细定位、旋转与辅助线")
        body.addWidget(self.precision)
        body = self.precision.body
        self.position, self.vertical = PixelField(), PixelField()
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
                button = Button(label)
                button.setAccessibleName(title + (f"微调 {step} 像素" if step else "居中"))
                button.setObjectName("stepper")
                button.setAutoRepeat(bool(step))
                button.clicked.connect(lambda checked=False, i=axis, d=step: self.adjust_axis(i, d))
                row.addWidget(button)
            body.addLayout(row)
            slider = Slider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(title + "位置")
            slider.setSingleStep(1)
            slider.valueChanged.connect(field.setValue)
            self.axes.append(slider)
            body.addWidget(slider)
        self.edge_snap = Switch("拖动时吸附画布边框")
        self.edge_snap.setChecked(True)
        self.edge_snap.setToolTip("按住 Alt 拖动可临时关闭吸附")
        self.edge_snap.toggled.connect(lambda value: self.guide("edge_snap", value))
        body.addWidget(self.edge_snap)
        row = QHBoxLayout()
        row.addWidget(QLabel("旋转"))
        self.angle = AngleField()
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
            button = Button(title)
            button.setObjectName("stepper")
            button.clicked.connect(lambda checked=False, d=delta: self.turn(self.angle.value()+d if d else 0))
            row.addWidget(button)
        body.addLayout(row)
        self.rotation = Slider(Qt.Orientation.Horizontal)
        self.rotation.setAccessibleName("旋转角度")
        self.rotation.setRange(-1800, 1800)
        self.rotation.valueChanged.connect(lambda value: self.angle.setValue(value/10))
        self.angle.valueChanged.connect(lambda value: self.rotation.setValue(round(value*10)))
        self.angle.valueChanged.connect(self.refresh)
        self.canvas.turned.connect(self.turn)
        body.addWidget(self.rotation)
        for label, key in (("三分线", "thirds"), ("水平线", "horizon"), ("15° 吸附", "snap")):
            check = Switch(label)
            check.setChecked(getattr(self.canvas, key))
            check.toggled.connect(lambda value, name=key: self.guide(name, value))
            body.addWidget(check)
        hint = paragraph("拖动照片，滚轮缩放。拖蓝点旋转，按住 Shift 吸附，Shift + 滚轮微调。")
        hint.setObjectName("muted")
        body.addWidget(hint)
        body = main_body
        heading("生成要求")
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
        browse = Button("浏览…")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        body.addLayout(row)
        body.addStretch()
        row = QHBoxLayout()
        self.edit = Button("编辑提示词")
        self.copy = Button("复制提示词")
        self.edit.clicked.connect(self.edit_prompt)
        self.copy.clicked.connect(self.copy_prompt)
        row.addWidget(self.edit)
        row.addWidget(self.copy)
        self.panel.layout().addLayout(row)
        self.generate = Button("导出 GPT 扩图素材")
        self.generate.setObjectName("primary")
        self.generate.clicked.connect(self.export)
        self.panel.layout().addWidget(self.generate)
        footer = QHBoxLayout()
        self.status = Status("选择照片，调整构图后导出扩图素材。")
        footer.addWidget(self.status, 1)
        self.copy_images = []
        for title, filename in (("复制参考图", REFERENCE), ("复制原图", ORIGINAL)):
            button = Button(title)
            button.clicked.connect(lambda checked=False, name=filename: self.copy_image(name))
            self.copy_images.append(button)
            footer.addWidget(button)
        chat = Button("前往 ChatGPT ↗")
        chat.setObjectName("soft")
        chat.clicked.connect(self.open_chat)
        footer.addWidget(chat)
        page.addLayout(footer)
        for signal in (self.ratio.currentIndexChanged, self.custom.textChanged, self.minimum.currentIndexChanged):
            signal.connect(self.center)
        for signal in (self.notes.textChanged, self.language.currentIndexChanged, self.preset.currentIndexChanged,
                       self.mode.currentIndexChanged):
            signal.connect(self.refresh)
        for key, step in (("Ctrl+Z", -1), ("Ctrl+Y", 1), ("Ctrl+Shift+Z", 1)):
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

    def update_source_button(self, locked=False):
        source = self.studio.asset
        changed = source and not source.matches(self.asset)
        self.use_current.setVisible(bool(changed))
        self.use_current.setEnabled(bool(changed) and not locked and not self.busy())

    def showEvent(self, event):
        self.update_source_button()
        if not self.studio.settings.contains("expandFolder") and not self.source:
            self.dest.setText(self.studio.destination.text())
        super().showEvent(event)

    def busy(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择照片", "", "照片 (*.jpg *.jpeg *.png)")
        if path:
            self.studio.import_photo(self, path)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "素材保存位置", self.dest.text())
        if path:
            self.dest.setText(path)

    def open(self, path, prepared=None, repaired_from=None):
        try:
            asset = prepared or load_photo(path)
            photo, (w, h) = asset.pixmap, asset.size
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "无法打开照片", str(exc))
            return
        preserve = (repaired_from is not None and self.source in (repaired_from, Path(path))
                    and self.canvas.size_px == (w, h))
        self.asset, self.source = asset, asset.path
        self.filename.set_path(self.source)
        self.choose.setText("更换照片…")
        self.output = None
        self.canvas.photo, self.canvas.size_px = photo, (w, h)
        self.studio.sync_backdrop()
        self.to_watermark.setEnabled(True)
        self.update_source_button()
        if preserve:
            self.refresh()
            return True
        self.history.clear()
        self.history_index = -1
        self.prompt_key = None
        self.reset_frame()
        self.record()
        return True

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
        for button in (self.generate, self.edit, self.copy, *self.copy_images):
            button.setEnabled(False)
        self.reveal.setEnabled(False)
        self.copy_images[1].setVisible(not self.mode.currentData())
        self.custom.setVisible(self.ratio.currentData() is None)
        self.canvas.update()
        if not self.source:
            return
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
            self.status.setText("画布比例无效。", "danger")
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
        text = prompt_text(canvas, origin, scaled, self.canvas.angle, self.preset.currentData(),
                           self.language.currentData(), self.notes.toPlainText(), self.directions, self.mode.currentData())
        if text != self.prompt_key:
            self.edited_prompt = None
            self.prompt_key = text
        for button in (self.generate, self.edit, self.copy, *self.copy_images):
            button.setEnabled(True)
        if shape.contains(bounds.adjusted(.01, .01, -.01, -.01)):
            self.status.setText("照片已铺满画布。缩小或移动照片可留出扩图空间。")
        else:
            self.status.setText("蓝灰色区域待补全。")

    def prompt(self):
        return self.edited_prompt or self.prompt_key

    def edit_prompt(self):
        dialog = Dialog(self)
        dialog.setWindowTitle("扩图提示词")
        dialog.resize(610, 520)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit(self.prompt())
        layout.addWidget(editor)
        layout.addWidget(paragraph("更改构图、风格、语言或补充要求时会重新生成提示词。"))
        row = QHBoxLayout()
        for title, action in (("恢复默认", lambda: editor.setPlainText(self.prompt_key)),
                              ("取消", dialog.reject), ("保存", dialog.accept)):
            button = Button(title)
            if title == "保存":
                button.setObjectName("soft")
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
            self.status.setText(f"提示词复制失败：{exc}", "danger")
            return
        self.status.setText("提示词已复制，请粘贴到 ChatGPT。", "success")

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
        self.update_source_button(busy)
        self.to_watermark.setEnabled(not busy and bool(self.source))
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
                self.status.setText("无法创建临时目录。", "danger")
                return
            folder = Path(self.temp.path())
        if not self.asset.current():
            self.status.setText("原片已更改，请重新载入。", "danger")
            return
        canvas, origin = self.canvas.target
        data = dict(source_size=self.canvas.size_px, canvas=canvas, origin=origin, scaled=self.canvas.scaled,
                    angle=self.angle.value(), zoom=self.zoom.value(),
                    single=self.mode.currentData(), directions=self.directions,
                    preset=self.preset.currentData(), notes=self.notes.toPlainText(), prompt=self.prompt(),
                    action=action)
        self.action = action
        self.result_path = None
        self.set_busy(True)
        self.status.setText("正在准备素材…", "busy")
        self.process.start(str(self.python()), ["-B", "-X", "utf8", "-u", str(APP_DIR / "outpaint.py"),
                                                 str(self.source), str(folder)])
        # 通过标准输入传递用户编辑的多行文字，避免命令行转义和长度限制。
        self.process.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        self.process.closeWriteChannel()

    def read_lines(self):
        while self.process.canReadLine():
            kind, _, value = bytes(self.process.readLine()).decode("utf8", "replace").strip().partition("\t")
            if kind == "STAGE":
                self.status.setText(value, "busy")
            elif kind == "RESULT":
                self.result_path = Path(value)

    def failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_busy(False)
            self.status.setText("无法启动素材处理进程，请检查运行库。", "danger")

    def finished(self, code, exit_status):
        self.read_lines()
        self.set_busy(False)
        errors = bytes(self.process.readAllStandardError()).decode("utf8", "replace").strip()
        result = self.result_path
        if code or exit_status != QProcess.ExitStatus.NormalExit or not result or not result.exists():
            self.status.setText("处理失败，请检查图片或保存目录。", "danger")
            QMessageBox.warning(self, "处理失败", errors[-800:] or "素材处理进程异常退出。")
            return
        if self.action == "export":
            self.output = result
            self.reveal.setEnabled(True)
            self.studio.settings.setValue("expandFolder", str(result.parent))
            self.status.setText("素材已导出。" + self.upload_hint(), "success")
            return
        try:
            copy_png(self.window(), result)
            self.status.setText(f"已复制 {result.name}，请粘贴到 ChatGPT。", "success")
        except (OSError, ValueError, MemoryError, Image.DecompressionBombError) as exc:
            self.status.setText(f"读取预览或复制失败：{exc}", "danger")
