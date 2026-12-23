"""扩图工作区，预览使用缩略图，推理读取完整原片。"""

import os
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSlider,
    QVBoxLayout, QWidget, QSpinBox, QDialog, QCheckBox, QDialogButtonBox,
)
from PIL import Image

from export_wallpaper import APP_DIR, RUNTIME
from outpaint import frame, visible
from expand_repair import detect, repair_mask
from sdxl_setup import installed
from sdxl_expand import model_layout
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
    moved = Signal(int, int)
    zoomed = Signal(int, float, float)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumSize(260, 180)
        self.photo = self.result = None
        self.target = None
        self.drag = None

    def viewport(self):
        width, height = self.target[0] if self.target else self.size_px
        scale = min(self.width() / width, self.height() / height)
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

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.photo is None:
            self.choose.emit()
        elif self.target and self.result is None and self.viewport()[0].contains(event.position()):
            self.drag = event.position(), self.target[1]
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag and self.target:
            point, (x, y) = self.drag
            delta = (event.position() - point) / self.viewport()[1]
            self.moved.emit(round(x + delta.x()), round(y + delta.y()))

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.unsetCursor()

    def wheelEvent(self, event):
        if self.target and self.result is None and event.angleDelta().y():
            box, scale = self.viewport()
            if box.contains(event.position()):
                anchor = (event.position() - box.topLeft()) / scale
                self.zoomed.emit(5 if event.angleDelta().y() > 0 else -5, anchor.x(), anchor.y())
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
            left, top = self.target[1] if self.target else (0, 0)
            width, height = self.scaled if self.target else self.size_px
            painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
            if self.result is not None:
                painter.drawPixmap(box, self.result, QRectF(self.result.rect()))
                return
            tint = QLinearGradient(box.topLeft(), box.bottomRight())
            tint.setColorAt(0, QColor("#41658b"))
            tint.setColorAt(1, QColor("#353458"))
            painter.fillRect(box, tint)
            original = QRectF(box.left()+left*scale, box.top()+top*scale,
                              width*scale, height*scale)
            painter.drawPixmap(original, self.photo, QRectF(self.photo.rect()))
            painter.setPen(QPen(QColor("#ccffffff"), 1.2, Qt.PenStyle.DashLine))
            painter.drawRect(original)


class ExpandPage(QWidget):
    def __init__(self, studio, ratios, loader):
        super().__init__()
        self.studio, self.loader = studio, loader
        self.source = self.output = None
        self.stopping = False
        self.needs_model = True
        self.anchor = None
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_lines)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        page = QVBoxLayout(self)
        page.setContentsMargins(22, 16, 22, 18)
        page.setSpacing(14)
        header = QHBoxLayout()
        title = QLabel("智能扩图")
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
        self.reveal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output.parent))))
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
        self.panel.setStyleSheet("""
            QSpinBox { border: 1px solid #c6d8ec; border-radius: 8px;
                       min-height: 28px; padding-left: 5px; background: #edf4fc; }
            QSpinBox:focus { border-color: #217cef; }
        """)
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

        heading("画面范围")
        self.ratio = choice("目标比例", [(k, v) for k, v in ratios.items() if v] + [("自定义", None)])
        self.custom = QLineEdit("32:9")
        self.custom.setAccessibleName("自定义宽高比例")
        self.custom.setPlaceholderText("宽:高，例如 32:9")
        body.addWidget(self.custom)
        self.minimum = choice("画布尺寸", [("保留原尺寸", 0), ("长边至少 2560", 2560), ("长边至少 3840", 3840)])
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
        row = QHBoxLayout()
        self.position, self.vertical = QSpinBox(), QSpinBox()
        for title, field in (("横向", self.position), ("纵向", self.vertical)):
            field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            field.setRange(-1000000, 1000000)
            field.setKeyboardTracking(False)
            field.setAccessibleName(title + "像素位置")
            field.valueChanged.connect(self.refresh)
            row.addWidget(QLabel(title))
            row.addWidget(field, 1)
        body.addLayout(row)
        body.addWidget(paragraph("拖动照片调整位置，滚轮缩放。蓝色区域将由 AI 补全，框外部分将裁去。"))
        self.mark = choice("水印清理", [("关闭", ""), ("左下角", "left"), ("右下角", "right")])
        self.mark.setEnabled(False)
        self.mark_edit = QPushButton("预览与调整水印选区")
        self.mark_edit.clicked.connect(self.edit_mask)
        self.mark_edit.setEnabled(False)
        body.addWidget(self.mark_edit)
        self.mark.currentIndexChanged.connect(self.refresh)
        hint = paragraph("")
        hint.setObjectName("muted")
        body.addWidget(hint)
        body.addSpacing(10)
        heading("补全与保存")
        self.engine = choice("扩图设备", [("NVIDIA 显卡", "cuda"), ("CPU", "cpu")])
        driver = Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/nvcuda.dll"
        default = "cuda" if driver.is_file() else "cpu"
        selected = self.engine.findData(studio.settings.value("expandEngine", default))
        self.engine.setCurrentIndex(selected if selected >= 0 else self.engine.findData(default))
        self.hint = hint
        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText("背景描述（可选，推荐英文）")
        self.prompt.setAccessibleName("背景描述")
        self.prompt.setMaxLength(300)
        self.prompt.setToolTip("简短描述背景与光线，例如 warm light, dark green wall。留空自动延展。")
        body.addWidget(self.prompt)
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("随机种子（留空每次换图）")
        self.seed.setAccessibleName("随机种子")
        self.seed.setMaxLength(10)
        body.addWidget(self.seed)
        self.manage = QPushButton("管理 SDXL 组件")
        self.manage.clicked.connect(self.show_model)
        body.addWidget(self.manage)
        body.addWidget(QLabel("PNG 保存位置"))
        row = QHBoxLayout()
        self.dest = PathEdit(studio.settings.value("expandFolder", studio.destination.text(), type=str))
        self.dest.setAccessibleName("扩图保存位置")
        self.dest.textChanged.connect(self.dest.setToolTip)
        self.dest.setToolTip(self.dest.text())
        row.addWidget(self.dest, 1)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        body.addLayout(row)
        body.addStretch()
        self.generate = QPushButton("扩图并保存 PNG")
        self.generate.setObjectName("primary")
        self.generate.clicked.connect(self.generate_image)
        self.panel.layout().addWidget(self.generate)
        self.cancel = QPushButton("取消")
        self.cancel.clicked.connect(self.stop)
        self.cancel.hide()
        self.panel.layout().addWidget(self.cancel)
        footer = QHBoxLayout()
        self.status = paragraph("在本机处理，原文件保持不变。")
        self.status.setObjectName("muted")
        footer.addWidget(self.status, 1)
        self.compare = QPushButton("查看原图位置")
        self.compare.setCheckable(True)
        self.compare.toggled.connect(self.toggle_compare)
        footer.addWidget(self.compare)
        self.apply_result = QPushButton("用这张图制作壁纸")
        self.apply_result.setObjectName("soft")
        self.apply_result.clicked.connect(self.apply)
        footer.addWidget(self.apply_result)
        page.addLayout(footer)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        page.addWidget(self.progress)
        for signal in (self.ratio.currentIndexChanged, self.custom.textChanged, self.minimum.currentIndexChanged):
            signal.connect(self.center)
        self.engine.currentIndexChanged.connect(self.change_engine)
        self.studio.models.sdxl.status_changed.connect(self.update_model_link)
        self.change_engine()

    def change_engine(self):
        mode = self.engine.currentData()
        self.studio.settings.setValue("expandEngine", mode)
        self.update_model_link()
        if mode == "cuda":
            hint = "本机生成 · 推荐 12 GB 显存，需 NVIDIA 驱动。"
        else:
            hint = "本机生成 · CPU 推理较慢，建议 32 GB 内存。"
        self.hint.setText(hint)
        self.refresh()

    def update_model_link(self):
        mode = self.engine.currentData()
        self.manage.setToolTip("当前设备的组件已就绪" if self.studio.models.sdxl.ready(mode) else
                               "前往模型管理，检查或安装当前设备的组件")

    @staticmethod
    def python():
        return RUNTIME / ("python/python.exe" if (RUNTIME / "python").is_dir() else "venv/Scripts/python.exe")

    def stop(self):
        if self.busy():
            self.stopping = True
            self.process.kill()

    def showEvent(self, event):
        self.use_current.setEnabled(bool(self.studio.photo) and not self.busy())
        if not self.studio.settings.contains("expandFolder") and not self.source:
            self.dest.setText(self.studio.destination.text())
        super().showEvent(event)

    def show_model(self):
        models = self.studio.models
        self.studio.tabs.setCurrentWidget(models)
        mode = self.engine.currentData()
        panel = models.sdxl
        if panel.operation in (None, "check"):
            panel.device.setCurrentIndex(panel.device.findData(mode))
        models.scroll.ensureWidgetVisible(panel.device)
        panel.device.setFocus()

    def busy(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择照片", "", "照片 (*.jpg *.jpeg *.png)")
        if path:
            self.open(path)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "保存扩图", self.dest.text())
        if path:
            self.dest.setText(path)

    def open(self, path):
        try:
            corners = {}
            photo, w, h = self.loader(path, corners)
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "无法打开照片", str(exc))
            return
        self.source = Path(path).resolve()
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
        self.reset_frame()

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
            self.refresh()
        dialog.deleteLater()

    def center(self):
        self.refresh(centered=True)

    def reset_frame(self):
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

    def refresh(self, *args, centered=False):
        self.output = self.canvas.result = self.canvas.target = None
        self.reveal.setEnabled(False)
        self.compare.setChecked(False)
        self.compare.hide()
        self.apply_result.hide()
        self.generate.setEnabled(False)
        self.custom.setVisible(self.ratio.currentData() is None)
        self.canvas.update()
        if not self.source:
            return
        side = self.mark.currentData()
        self.mark_edit.setEnabled(bool(side))
        try:
            self.unit = self.ratio.currentData()
            if not self.unit:
                x, y = self.custom.text().replace("：", ":").split(":")
                self.unit = int(x), int(y)
            origin = None if centered else (self.position.value(), self.vertical.value())
            canvas, origin, scaled = frame(self.canvas.size_px, self.unit, self.minimum.currentData(),
                                           self.zoom.value(), origin)
        except (ValueError, OverflowError) as exc:
            self.dimensions.setText(str(exc) if "画布" in str(exc) else "请输入正整数宽高比，例如 32:9")
            return
        self.canvas.target = canvas, origin
        self.canvas.scaled = scaled
        self.set_origin(origin)
        w, h = self.canvas.size_px
        note = " · 已适配上限" if w > canvas[0] or h > canvas[1] else ""
        self.dimensions.setText(f"原图  {w} × {h}\n输出  {canvas[0]} × {canvas[1]}{note}")
        try:
            start, size = visible(canvas, origin, scaled)
            if size != canvas:
                model_layout(size, canvas, start)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.needs_model = size != canvas
        self.generate.setText("扩图并保存 PNG" if self.needs_model else "保存构图 PNG")
        if side and side not in self.masks:
            self.status.setText("请先调整水印选区，或关闭清理。")
            return
        self.generate.setEnabled(True)
        if side:
            self.status.setText(f"将清理{self.mark.currentText()}水印，可预览调整。")
        elif self.needs_model:
            self.status.setText("已载入 " + self.source.name)
        else:
            self.status.setText("照片已铺满画布，可直接保存。")

    def toggle_compare(self, checked):
        self.canvas.result = None if checked or not self.output else self.preview
        self.compare.setText("查看扩图效果" if checked else "查看原图位置")
        self.canvas.update()

    def apply(self):
        if self.studio.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("请等待制作页导出完成后再使用扩图。")
            return
        self.studio.open_photo(self.output)
        self.studio.tabs.setCurrentIndex(0)

    def set_busy(self, busy):
        self.generate.setVisible(not busy)
        self.cancel.setVisible(busy)
        self.cancel.setText("取消扩图")
        for widget in (self.canvas, self.choose, self.panel.controls.parentWidget(),
                       self.apply_result, self.compare):
            widget.setEnabled(not busy)
        self.use_current.setEnabled(not busy and bool(self.studio.photo))
        self.progress.setVisible(busy)

    def generate_image(self):
        mode = self.engine.currentData()
        if self.needs_model and not installed(mode):
            self.show_model()
            return
        folder = Path(self.dest.text().strip())
        if not folder.is_absolute():
            self.status.setText("请选择完整的保存目录。")
            return
        self.refresh()
        if not self.generate.isEnabled():
            return
        seed = self.seed.text().strip() if self.needs_model else ""
        if seed and (not seed.isdecimal() or int(seed) >= 2**31):
            self.status.setText("种子请留空或输入 0 至 2147483647 的整数。")
            return
        self.backend = ""
        self.progress.setValue(0)
        self.set_busy(True)
        self.status.setText("正在准备照片…")
        env = QProcessEnvironment.systemEnvironment()
        args = ["-B", "-X", "utf8", "-u", str(APP_DIR / "outpaint.py"),
                str(self.source), str(folder), "--ratio", *map(str, self.unit),
                "--origin", *map(str, self.canvas.target[1]), "--zoom", str(self.zoom.value()),
                "--minimum", str(self.minimum.currentData())]
        side = self.mark.currentData()
        if side:
            box, solid = self.masks[side]
            args.extend(["--watermark", side, *map(str, box)])
            if solid:
                args.append("--solid")
        args.extend(["--device", mode, "--prompt=" + self.prompt.text()])
        if seed:
            args.extend(["--seed", seed])
        self.process.setProcessEnvironment(env)
        self.process.start(str(self.python()), args)

    def read_lines(self):
        while self.process.canReadLine():
            kind, _, value = bytes(self.process.readLine()).decode("utf8", "replace").strip().partition("\t")
            if kind == "PROGRESS":
                percent, _, message = value.partition("\t")
                if percent.isdecimal():
                    self.progress.setValue(int(percent))
                    self.status.setText(message)
            elif kind == "STAGE":
                self.status.setText(value)
            elif kind == "DEVICE":
                self.backend = value
            elif kind == "RESULT":
                self.output = Path(value)

    def failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_busy(False)
            self.status.setText("无法启动补图运行库，请检查安装目录。")

    def finished(self, code, exit_status):
        self.read_lines()
        self.set_busy(False)
        errors = bytes(self.process.readAllStandardError()).decode("utf8", "replace").strip()
        if self.stopping:
            self.stopping = False
            self.status.setText("已取消扩图。")
            return
        if code or exit_status != QProcess.ExitStatus.NormalExit or not self.output or not self.output.exists():
            self.status.setText("扩图失败，可重新选择设备后再试。")
            QMessageBox.warning(self, "扩图失败", errors[-800:] or "补图进程异常退出。")
            return
        self.reveal.setEnabled(True)
        self.studio.settings.setValue("expandFolder", str(self.output.parent))
        try:
            self.preview, _, _ = self.loader(self.output)
        except (ValueError, OSError, Image.DecompressionBombError):
            self.status.setText("已保存 PNG，预览加载失败。")
            return
        self.toggle_compare(False)
        self.compare.show()
        self.apply_result.show()
        self.status.setText(f"{self.backend} · 已保存 {self.output.name}")
