"""扩图工作区，预览使用缩略图，推理读取完整原片。"""

import os
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSlider,
    QVBoxLayout, QWidget,
)
from PIL import Image

from export_wallpaper import APP_DIR, RUNTIME
from outpaint import layout
from sdxl_setup import installed
from qt_design import ChoiceBox, Inspector, PathEdit, paint_welcome
from qt_workspace_pages import paragraph


class ExpansionCanvas(QWidget):
    dropped = Signal(str)
    choose = Signal()

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumSize(260, 180)
        self.photo = self.result = None
        self.target = None

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.dropped.emit(event.mimeData().urls()[0].toLocalFile())
        event.acceptProposedAction()

    def mousePressEvent(self, event):
        if self.photo is None and event.button() == Qt.MouseButton.LeftButton:
            self.choose.emit()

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
            (width, height), (left, top) = self.target or (self.size_px, (0, 0))
            scale = min(self.width() / width, self.height() / height)
            box = QRectF(0, 0, width * scale, height * scale)
            box.moveCenter(QRectF(self.rect()).center())
            if self.result is not None:
                painter.drawPixmap(box, self.result, QRectF(self.result.rect()))
                return
            tint = QLinearGradient(box.topLeft(), box.bottomRight())
            tint.setColorAt(0, QColor("#41658b"))
            tint.setColorAt(1, QColor("#353458"))
            painter.fillRect(box, tint)
            original = QRectF(box.left()+left*scale, box.top()+top*scale,
                              self.size_px[0]*scale, self.size_px[1]*scale)
            painter.drawPixmap(original, self.photo, QRectF(self.photo.rect()))
            painter.setPen(QPen(QColor("#ccffffff"), 1.2, Qt.PenStyle.DashLine))
            painter.drawRect(original)


class ExpandPage(QWidget):
    def __init__(self, studio, ratios, loader):
        super().__init__()
        self.studio, self.loader = studio, loader
        self.source = self.output = None
        self.installing = self.stopping = False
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
        self.location = QLabel("原图位置")
        row.addWidget(self.location)
        row.addStretch()
        center = QPushButton("居中")
        center.clicked.connect(lambda: self.position.setValue(50))
        row.addWidget(center)
        body.addLayout(row)
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.setRange(0, 100)
        self.position.setValue(50)
        self.position.setAccessibleName("原图在扩展画布上的位置")
        body.addWidget(self.position)
        hint = paragraph("虚线内保留原片，蓝色区域由模型补全。大范围扩图可能出现重复纹理。")
        hint.setObjectName("muted")
        body.addWidget(hint)
        body.addSpacing(10)
        heading("补全与保存")
        self.engine = choice("扩图模型", [("SDXL · NVIDIA 显卡", "cuda"), ("SDXL · CPU", "cpu"),
                                           ("LaMa · 快速补边", "lama")])
        driver = Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/nvcuda.dll"
        default = "cuda" if driver.is_file() else "cpu"
        self.engine.setCurrentIndex(max(0, self.engine.findData(studio.settings.value("expandEngine", default))))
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
        self.device = choice("计算设备", [("自动选择", "auto"), ("显卡 · DirectML", "dml"), ("CPU", "cpu")])
        self.device.setCurrentIndex(max(0, self.device.findData(studio.settings.value("fillDevice", "auto"))))
        self.device.currentIndexChanged.connect(
            lambda: studio.settings.setValue("fillDevice", self.device.currentData()))
        self.model = studio.models.lama
        self.manage = QPushButton("管理 LaMa 模型")
        self.manage.clicked.connect(self.manage_model)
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
        for signal in (self.ratio.currentIndexChanged, self.custom.textChanged, self.position.valueChanged,
                       self.minimum.currentIndexChanged):
            signal.connect(self.refresh)
        self.engine.currentIndexChanged.connect(self.change_engine)
        self.change_engine()

    def change_engine(self):
        mode = self.engine.currentData()
        self.studio.settings.setValue("expandEngine", mode)
        lama = mode == "lama"
        for widget in (self.device, self.device.caption):
            widget.setVisible(lama)
        for widget in (self.prompt, self.seed):
            widget.setVisible(not lama)
        self.manage.setVisible(lama or not installed(mode))
        self.manage.setText("管理 LaMa 模型" if lama else "下载 SDXL 组件…")
        if lama:
            hint = "适合小范围补边。大范围扩图建议使用 SDXL。"
        elif mode == "cuda":
            hint = "本机生成 · 推荐 12 GB 显存，需 NVIDIA 驱动。原图像素保留，蓝色区域由模型生成。"
        else:
            hint = "本机生成 · CPU 推理较慢，建议 32 GB 内存。原图像素保留。"
        self.hint.setText(hint)
        self.refresh()

    def manage_model(self):
        if self.engine.currentData() == "lama":
            self.show_model()
            return
        mode = self.engine.currentData()
        size = "10.5 GB（含 CUDA 12.8，建议预留 22 GB）" if mode == "cuda" else "7 GB（建议预留 10 GB）"
        if QMessageBox.question(self, "下载本地扩图组件",
                                f"首次完整下载约 {size}。从 Hugging Face、PyPI 和 PyTorch 获取，"
                                "已安装的组件会复用。照片不会上传。继续下载？") != QMessageBox.StandardButton.Yes:
            return
        self.installing = True
        self.set_busy(True)
        self.progress.setValue(0)
        self.status.setText("正在准备下载本地扩图组件…")
        self.process.setProcessEnvironment(QProcessEnvironment.systemEnvironment())
        self.process.start(str(self.python()), ["-B", "-X", "utf8", "-u", str(APP_DIR / "sdxl_setup.py"), mode])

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
        self.studio.tabs.setCurrentWidget(self.studio.models)
        self.model.recheck.setFocus()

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
            photo, w, h = self.loader(path)
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "无法打开照片", str(exc))
            return
        self.source = Path(path).resolve()
        self.canvas.photo, self.canvas.size_px = photo, (w, h)
        self.position.setValue(50)
        self.refresh()

    def refresh(self):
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
        try:
            self.unit = self.ratio.currentData()
            if not self.unit:
                x, y = self.custom.text().replace("：", ":").split(":")
                self.unit = int(x), int(y)
            self.canvas.target = layout(self.canvas.size_px, self.unit, self.position.value(), self.minimum.currentData())
        except (ValueError, OverflowError) as exc:
            self.dimensions.setText(str(exc) if "画布" in str(exc) else "请输入正整数宽高比，例如 32:9")
            return
        w, h = self.canvas.size_px
        (width, height), _ = self.canvas.target
        self.dimensions.setText(f"原图  {w} × {h}\n输出  {width} × {height}")
        self.location.setText("原图位置 · 左右" if width-w >= height-h else "原图位置 · 上下")
        needed = (w, h) != (width, height)
        self.position.setEnabled(needed)
        self.generate.setEnabled(needed)
        self.status.setText(f"已载入 {self.source.name}" if needed else "照片已符合目标尺寸，无需扩图。")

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
        self.cancel.setText("暂停下载" if self.installing else "取消扩图")
        for widget in (self.canvas, self.choose, self.panel.controls.parentWidget(),
                       self.apply_result, self.compare):
            widget.setEnabled(not busy)
        self.use_current.setEnabled(not busy and bool(self.studio.photo))
        self.progress.setVisible(busy)

    def generate_image(self):
        mode = self.engine.currentData()
        if mode != "lama" and not installed(mode):
            self.manage_model()
            return
        if mode == "lama" and (not self.model.model or not self.model.model.is_file()):
            self.show_model()
            return
        folder = Path(self.dest.text().strip())
        if not folder.is_absolute():
            self.status.setText("请选择完整的保存目录。")
            return
        self.refresh()
        if not self.generate.isEnabled():
            return
        self.backend = ""
        self.progress.setValue(0)
        self.set_busy(True)
        self.status.setText("正在启动补全模型…")
        env = QProcessEnvironment.systemEnvironment()
        args = ["-B", "-X", "utf8", "-u", str(APP_DIR / "outpaint.py"),
                str(self.source), str(folder), "--ratio", *map(str, self.unit),
                "--position", str(self.position.value()), "--minimum", str(self.minimum.currentData())]
        if mode == "lama":
            env.insert("SHARP_LAMA_MODEL", str(self.model.model))
            args.extend(["--device", self.device.currentData()])
        else:
            seed = self.seed.text().strip()
            if seed and (not seed.isdecimal() or int(seed) >= 2**31):
                self.set_busy(False)
                self.status.setText("种子请留空或输入 0 至 2147483647 的整数。")
                return
            args.extend(["--engine", "sdxl", "--device", mode, "--prompt=" + self.prompt.text()])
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
            self.installing = False
            self.status.setText("无法启动补图运行库，请检查安装目录。")

    def finished(self, code, exit_status):
        self.read_lines()
        self.set_busy(False)
        errors = bytes(self.process.readAllStandardError()).decode("utf8", "replace").strip()
        installing, self.installing = self.installing, False
        if self.stopping:
            self.stopping = False
            self.status.setText("已暂停，可继续下载。" if installing else "已取消扩图。")
            return
        if installing:
            if code or not installed(self.engine.currentData()):
                self.status.setText("安装未完成，可继续下载。")
                QMessageBox.warning(self, "组件安装失败", errors[-1000:])
            else:
                self.change_engine()
                self.status.setText("本地组件已就绪。点击“扩图并保存 PNG”开始生成。")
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
