"""空间壁纸 Qt 制作界面；SHARP 推理通过独立进程执行。"""

import sys
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QSize, QStandardPaths, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPalette, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QProgressBar, QPushButton,
    QTabWidget, QVBoxLayout, QWidget,
)

from export_wallpaper import APP_DIR, RUNTIME, USER_DATA, wallpaper_title
from qt_crop_view import CropView
from qt_expand import ExpandPage
from qt_design import ACCENT, STYLE, SURFACE, Backdrop, ChoiceBox, Inspector, PathEdit, symbol
from qt_workspace_pages import GuidePage, ModelPage
from qt_wallpaper_preview import PreviewPage


RATIOS = {"自由裁切": None, "16:9": (16, 9), "16:10": (8, 5), "4:3": (4, 3),
          "21:9": (7, 3), "3:2": (3, 2), "1:1": (1, 1), "3:4": (3, 4), "9:16": (9, 16)}
QUALITIES = {"720p": 1280*720, "1080p": 1920*1080, "1440p": 2560*1440,
             "4k": 3840*2160, "original": None}


def load_preview(path):
    # 预览与后端使用同一套 EXIF 方向约定。只将缩略图送往 Qt 画布。
    with Image.open(path) as src:
        if src.format not in {"JPEG", "PNG"}:
            raise ValueError("请选择 JPG 或 PNG 照片。")
        upright = ImageOps.exif_transpose(src)
        width, height = upright.size
        upright.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        rgba = upright.convert("RGBA")
        rgb = Image.new("RGB", rgba.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        image = QImage(rgb.tobytes(), rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
        return QPixmap.fromImage(image), width, height


def apply_workbench_theme(app):
    app.setWindowIcon(QIcon(str(APP_DIR / "workbench.ico")))
    # 弹层窗口和列表委托也读取调色板，确保文字与所在表面使用同一套颜色。
    app.setStyle("Fusion")
    palette = app.style().standardPalette()
    role = QPalette.ColorRole
    for key, color in {
        role.Window: SURFACE, role.WindowText: "#1d2430", role.Base: "#ffffff",
        role.AlternateBase: "#f5f7fb", role.Text: "#1d2430", role.Button: "#ffffff",
        role.ButtonText: "#1d2430", role.Highlight: ACCENT, role.HighlightedText: "#ffffff",
        role.ToolTipBase: "#ffffff", role.ToolTipText: "#1d2430",
    }.items():
        palette.setColor(key, QColor(color))
    for key in (role.Text, role.WindowText, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor("#788294"))
    app.setPalette(palette)


def label(text, name):
    widget = QLabel(text)
    widget.setObjectName(name)
    return widget


class Studio(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("空间壁纸工作台")
        available = self.screen().availableGeometry()
        self.resize(min(1160, available.width() - 32), min(780, available.height() - 64))
        self.photo = self.result = None
        self.settings = QSettings(str(USER_DATA / "settings.ini"), QSettings.Format.IniFormat)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.readyReadStandardError.connect(self.read_errors)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        root = QWidget()
        root.setObjectName("root")
        self.tabs = QTabWidget()
        shell = Backdrop()
        frame = QVBoxLayout(shell)
        frame.setContentsMargins(0, 14, 0, 0)
        frame.addWidget(self.tabs)
        self.setCentralWidget(shell)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.addTab(root, "制作壁纸")
        self.preview = PreviewPage()
        self.tabs.addTab(self.preview, "壁纸预览")
        self.models = ModelPage(self.settings)
        self.guide = GuidePage()
        self.tabs.addTab(self.models, "模型管理")
        self.tabs.addTab(self.guide, "导入指南")
        self.setStyleSheet(STYLE)
        brand = QWidget()
        mark = QHBoxLayout(brand)
        mark.setContentsMargins(22, 0, 0, 0)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(QSize(30, 30), self.devicePixelRatioF()))
        mark.addWidget(logo)
        self.brand_name = label("空间壁纸工作台", "section")
        mark.addWidget(self.brand_name)
        self.tabs.setCornerWidget(brand, Qt.Corner.TopLeftCorner)
        self.model_status = QPushButton("正在检查模型…")
        self.model_status.setObjectName("badge")
        self.model_status.clicked.connect(lambda: self.tabs.setCurrentWidget(self.models))
        for page in (self.models, self.models.lama):
            page.status_changed.connect(self.refresh_models)
        self.models.sdxl.status_changed.connect(self.refresh_models)
        self.refresh_models()
        badge = QWidget()
        badge_layout = QHBoxLayout(badge)
        badge_layout.setContentsMargins(0, 0, 22, 0)
        badge_layout.addWidget(self.model_status)
        self.tabs.setCornerWidget(badge, Qt.Corner.TopRightCorner)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(label("制作壁纸", "heading"))
        header.addStretch()
        self.choose = QPushButton("选择照片…")
        self.choose.setObjectName("soft")
        self.choose.clicked.connect(self.pick_photo)
        self.choose.setIcon(symbol("photo", "#0759ba"))
        header.addWidget(self.choose)
        self.open_result = QPushButton("打开导出位置")
        self.open_result.clicked.connect(self.guide.open_export)
        self.open_result.setEnabled(False)
        self.open_result.setIcon(symbol("folder"))
        header.addWidget(self.open_result)
        projects = QPushButton("打开 myprojects")
        projects.clicked.connect(self.guide.open_projects)
        header.addWidget(projects)
        layout.addLayout(header)
        body = QHBoxLayout()
        body.setSpacing(16)
        layout.addLayout(body, 1)
        editor = QVBoxLayout()
        body.addLayout(editor, 1)
        self.view = CropView()
        self.view.setMinimumSize(285, 215)
        self.view.choose_photo.connect(self.pick_photo)
        self.view.dropped_photo.connect(self.open_photo)
        editor.addWidget(self.view, 1)
        toolbar = QHBoxLayout()
        self.filename = label("照片预览", "section")
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        toolbar.addWidget(self.filename, 1)
        self.fit = QPushButton("适应窗口")
        self.fit.clicked.connect(self.view.fit_photo)
        self.to_expand = QPushButton("扩展原图")
        self.to_expand.setToolTip("使用未裁切的照片进行智能扩图，保留制作页的选区。")
        self.to_expand.setIcon(symbol("expand"))
        self.to_expand.clicked.connect(self.expand_original)
        self.to_expand.hide()
        toolbar.addWidget(self.to_expand)
        toolbar.addWidget(self.fit)
        editor.addLayout(toolbar)
        self.filename.hide()
        self.fit.hide()

        self.panel = Inspector()
        body.addWidget(self.panel)
        controls = self.panel.controls
        controls.addWidget(label("裁切", "section"))
        row = QHBoxLayout()
        self.ratio = ChoiceBox()
        self.ratio.addItems(RATIOS.keys())
        self.ratio.setAccessibleName("裁切比例")
        row.addWidget(self.ratio, 1)
        self.reset = QPushButton("恢复全图")
        self.reset.clicked.connect(self.reset_crop)
        row.addWidget(self.reset)
        controls.addLayout(row)
        self.dimensions = label("原图   —　　 选区   —", "muted")
        controls.addWidget(self.dimensions)
        controls.addSpacing(9)
        controls.addWidget(label("导出设置", "section"))
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("壁纸名称"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("默认使用照片名称")
        self.name.setAccessibleName("壁纸名称")
        self.name.setEnabled(False)
        name_row.addWidget(self.name, 1)
        controls.addLayout(name_row)
        suffix_row = QHBoxLayout()
        suffix_row.addWidget(QLabel("固定后缀"))
        self.suffix = QLineEdit(self.settings.value("nameSuffix", "", type=str))
        self.suffix.setAccessibleName("固定后缀")
        self.suffix.setPlaceholderText("可选，自动添加连字符")
        self.suffix.setToolTip("自动记住输入的后缀，无需导出。清空后下次仍为空。")
        self.suffix.setClearButtonEnabled(True)
        suffix_row.addWidget(self.suffix, 1)
        controls.addLayout(suffix_row)
        self.title_preview = label("", "muted")
        self.title_preview.setTextFormat(Qt.TextFormat.PlainText)
        controls.addWidget(self.title_preview)
        self.suffix.textChanged.connect(self.suffix_changed)
        self.name.textChanged.connect(self.update_title)
        self.update_title()
        controls.addSpacing(9)
        controls.addWidget(label("画布与文件", "section"))
        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel("像素上限"))
        self.quality = ChoiceBox()
        self.quality.setAccessibleName("画布像素上限")
        for key, title in zip(QUALITIES, ("720p", "1080p", "1440p", "4K", "原图像素")):
            self.quality.addItem(title, key)
        index = self.quality.findData(self.settings.value("quality", "1080p"))
        self.quality.setCurrentIndex(index if index >= 0 else 1)
        quality_row.addWidget(self.quality, 1)
        controls.addLayout(quality_row)
        self.pixels = label("选择照片后显示可用像素", "muted")
        controls.addWidget(self.pixels)
        encoder_row = QHBoxLayout()
        encoder_row.addWidget(QLabel("场景编码"))
        self.encoder = ChoiceBox()
        self.encoder.setAccessibleName("SHARP 场景编码设备")
        for text, key in [("自动选择", "auto"), ("显卡 + CPU", "dml"), ("仅 CPU", "cpu")]:
            self.encoder.addItem(text, key)
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(self.settings.value("encoder", "auto"))))
        self.encoder.setToolTip("自动模式优先通过 DirectML 加速 SHARP 分块编码，其他步骤使用 CPU。")
        encoder_row.addWidget(self.encoder, 1)
        controls.addLayout(encoder_row)
        layer_row = QHBoxLayout()
        layer_row.addWidget(QLabel("遮挡背景"))
        self.layers = ChoiceBox()
        self.layers.setAccessibleName("遮挡背景")
        self.layers.addItem("自动 · 有模型时补全", "auto")
        self.layers.addItem("开启 · 分层补全", "on")
        self.layers.addItem("关闭", "off")
        self.layers.setCurrentIndex(max(0, self.layers.findData(self.settings.value("background", "auto"))))
        self.layers.setToolTip("通过 LaMa 补全侧移时露出的背景。计算设备与智能扩图的 LaMa 模式共用。")
        layer_row.addWidget(self.layers, 1)
        controls.addLayout(layer_row)
        format_row = QHBoxLayout()
        format_row.addWidget(QLabel("导出格式"))
        self.mode = ChoiceBox()
        self.mode.setAccessibleName("导出格式")
        self.mode.addItem("项目文件夹", "folder")
        self.mode.addItem("ZIP 压缩包", "zip")
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.settings.value("format", "folder"))))
        format_row.addWidget(self.mode, 1)
        controls.addLayout(format_row)
        controls.addWidget(QLabel("保存位置"))
        dest_row = QHBoxLayout()
        pictures = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        folder = self.settings.value("destination", "", type=str)
        if not folder:
            # 首次使用 Qt 时读取原版记住的导出目录。
            try:
                folder = (RUNTIME / "export-directory.txt").read_text(encoding="utf-8-sig").strip()
            except (OSError, UnicodeError):
                pass
        self.destination = PathEdit(folder if Path(folder).is_absolute() else str(Path(pictures) / "空间壁纸"))
        self.expand = ExpandPage(self, RATIOS, load_preview)
        self.tabs.insertTab(2, self.expand, "智能扩图")
        self.tab_icons = [symbol(name) for name in ("photo", "eye", "expand", "layers", "book")]
        self.compact = None
        for index in range(self.tabs.count()):
            self.tabs.setTabToolTip(index, f"{self.tabs.tabText(index)}  Ctrl+{index+1}")
            QShortcut(f"Ctrl+{index+1}", self, activated=lambda i=index: self.tabs.setCurrentIndex(i))
        self.destination.setAccessibleName("保存位置")
        self.destination.setToolTip(self.destination.text())
        self.destination.textChanged.connect(self.destination.setToolTip)
        dest_row.addWidget(self.destination)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self.pick_folder)
        dest_row.addWidget(browse)
        controls.addLayout(dest_row)
        controls.addStretch()
        self.generate = QPushButton("生成并导出")
        self.generate.setObjectName("primary")
        self.generate.clicked.connect(self.export)
        self.panel.layout().addWidget(self.generate)
        self.status = label("照片和模型均在本机处理", "muted")
        self.status.setWordWrap(True)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        self.preview_result = QPushButton("预览成品")
        self.preview_result.setObjectName("soft")
        self.preview_result.clicked.connect(self.show_result)
        self.preview_result.hide()
        footer.addWidget(self.preview_result)
        layout.addLayout(footer)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.ratio.currentTextChanged.connect(lambda name: self.view.set_ratio(RATIOS[name]))
        self.view.changed.connect(self.update_dimensions)
        self.quality.currentIndexChanged.connect(self.update_dimensions)
        self.generate.setEnabled(False)
        self.ratio.setEnabled(False)
        self.reset.setEnabled(False)
        last = self.settings.value("lastExport", "", type=str)
        if last and Path(last).is_absolute():
            self.guide.set_export(Path(last))
            self.preview.set_latest(Path(last))
            self.open_result.setEnabled(Path(last).exists())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 窄窗口优先保留完整的页面名称，避免系统的滚动箭头压住最后一个标签。
        self.brand_name.setVisible(self.width() >= 890)
        compact = self.width() < 810
        if compact != self.compact:
            self.compact = compact
            for index, icon in enumerate(self.tab_icons):
                self.tabs.setTabIcon(index, QIcon() if compact else icon)

    def refresh_models(self):
        pages = (self.models, self.models.lama)
        sdxl = self.models.sdxl
        ready = sum(bool(page.model) for page in pages) + int(sdxl.ready("cpu"))
        operations = {page.operation for page in (*pages, sdxl)} - {None}
        label = "正在检查" if operations else "模型就绪" if ready == 3 else "模型可用" if ready else "待下载"
        if "download" in operations:
            label = "下载中"
        elif "offline" in operations:
            label = "导入中"
        self.model_status.setText(f"{label}  {ready}/3")
        self.model_status.setIcon(symbol("dot", "#13a078" if ready == 3 else "#2278da" if operations else "#ce7b0d"))
        lines = []
        for name, page in zip(("SHARP · 空间重建", "LaMa · 扩图和遮挡补全"), pages):
            state = {"check": "检查中", "download": "下载中"}.get(page.operation)
            lines.append(f"{name}　{state or ('已就绪' if page.model else '未就绪')}")
        sdxl_state = {"check": "检查中", "download": "下载中", "offline": "导入中"}.get(sdxl.operation)
        if sdxl_state is None:
            sdxl_state = ("CPU 和 NVIDIA 已就绪" if sdxl.ready("cuda") else
                          "CPU 已就绪" if sdxl.ready("cpu") else "未就绪")
        lines.append(f"SDXL · 生成式扩图　{sdxl_state}")
        self.model_status.setToolTip("\n".join(lines))
        self.model_status.setAccessibleDescription("，".join(lines))

    def expand_original(self):
        self.tabs.setCurrentWidget(self.expand)
        if not self.expand.busy() and self.expand.source != self.photo:
            self.expand.open(self.photo)

    def show_result(self):
        # 用户可能已在预览页打开其他作品，始终定位到这次导出的成品。
        self.preview.pending_latest = self.preview.loaded != self.result
        self.tabs.setCurrentWidget(self.preview)

    def pick_photo(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择照片", "", "照片 (*.jpg *.jpeg *.png)")
        if path:
            self.open_photo(path)

    def open_photo(self, path):
        try:
            preview, w, h = load_preview(path)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "无法打开照片", str(exc))
            return
        self.preview_result.hide()
        self.photo = Path(path).resolve()
        self.name.setText(self.photo.stem.rstrip(" .") or "空间壁纸")
        self.name.setEnabled(True)
        self.ratio.setCurrentIndex(0)
        for i, unit in enumerate(RATIOS.values()):
            self.ratio.model().item(i).setEnabled(not unit or (unit[0] <= w and unit[1] <= h))
        self.view.set_photo(preview, w, h)
        self.filename.setToolTip(str(self.photo))
        self.filename.setText(self.filename.fontMetrics().elidedText(
            self.photo.name, Qt.TextElideMode.ElideMiddle, 198))
        self.filename.show()
        self.generate.setEnabled(True)
        self.to_expand.show()
        self.fit.show()
        self.choose.setText("更换照片…")
        self.ratio.setEnabled(True)
        self.reset.setEnabled(True)
        self.status.setText("拖动选框或四角调整裁切范围，按住 Shift 重新框选，滚轮缩放。")

    def reset_crop(self):
        self.ratio.setCurrentIndex(0)
        self.view.crop = self.view.sceneRect()
        self.view.refresh_crop()

    def suffix_changed(self, text):
        # 后缀独立于当前照片和名称校验，清空也要保存。
        self.settings.setValue("nameSuffix", text)
        self.update_title()

    def update_title(self):
        suffix = self.suffix.text().strip()
        base = self.name.text() if self.photo else "照片名称"
        try:
            title = wallpaper_title(self.photo, base, suffix)
        except ValueError as exc:
            self.title_preview.setText("请检查名称或后缀")
            self.title_preview.setToolTip(str(exc))
            return
        self.title_preview.setToolTip(title)
        self.title_preview.setText(self.title_preview.fontMetrics().elidedText(
            "导出为　" + title, Qt.TextElideMode.ElideMiddle, self.panel.width() - 56))

    def update_dimensions(self):
        if self.view.bounds.isEmpty():
            return
        _, _, w, h = self.view.crop_pixels()
        bounds = self.view.bounds
        text = f"原图  {int(bounds.width())} × {int(bounds.height())}　 选区  {w} × {h}"
        self.dimensions.setText(text if self.dimensions.fontMetrics().horizontalAdvance(text) < 276
                                else text.replace("　 ", "\n"))
        limit = QUALITIES[self.quality.currentData()] or w*h
        self.pixels.setText(f"有效上限   {min(limit, w*h):,} 像素")

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择导出目录", self.destination.text())
        if path:
            self.destination.setText(path)

    def set_busy(self, busy):
        for widget in (self.view, self.panel, self.choose):
            widget.setEnabled(not busy)
        self.progress.setVisible(busy)

    def export(self):
        try:
            title = wallpaper_title(self.photo, self.name.text(), self.suffix.text())
        except ValueError as exc:
            QMessageBox.warning(self, "壁纸名称", str(exc))
            self.name.setFocus()
            return
        folder = Path(self.destination.text().strip())
        if not folder.is_absolute():
            QMessageBox.warning(self, "保存位置", "请选择完整的导出目录。")
            return
        model = self.models.model
        if not model or not model.is_file():
            self.tabs.setCurrentWidget(self.models)
            if model:
                self.models.start("check")
            return
        python = RUNTIME / ("python/python.exe" if (RUNTIME / "python").is_dir() else "venv/Scripts/python.exe")
        args = ["-B", "-X", "utf8", "-u", str(APP_DIR / "export_wallpaper.py"), str(self.photo),
                str(folder), self.mode.currentData(), "--quality", self.quality.currentData(), "--name=" + title,
                "--device", self.encoder.currentData()]
        if self.view.crop != self.view.bounds:
            args.extend(["--crop", *map(str, self.view.crop_pixels())])
        env = QProcessEnvironment.systemEnvironment()
        env.insert("SHARP_WALLPAPER_MODEL", str(model))
        self.background_status = ""
        self.encoder_status = ""
        fill = self.models.lama.model
        if self.layers.currentData() != "off":
            if fill and fill.is_file():
                env.insert("SHARP_LAMA_MODEL", str(fill))
                args.extend(["--background", self.expand.device.currentData()])
            elif self.layers.currentData() == "on":
                self.expand.show_model()
                if fill:
                    self.models.lama.start("check")
                return
            else:
                self.background_status = "未使用补全模型"
        self.process.setProcessEnvironment(env)
        self.errors = bytearray()
        self.result = None
        self.progress.setValue(0)
        self.preview_result.hide()
        self.set_busy(True)
        self.status.setText("0%　正在启动生成程序　正在估算完成时间")
        self.process.start(str(python), args)

    def read_output(self):
        # 按完整行接收 UTF-8，避免阶段消息在中文字符中间分包。
        while self.process.canReadLine():
            line = bytes(self.process.readLine()).decode("utf-8", "replace").rstrip("\r\n")
            kind, _, value = line.partition("\t")
            if kind == "STAGE":
                self.status.setText(value)
            elif kind == "PROGRESS":
                percent, _, message = value.partition("\t")
                if percent.isascii() and percent.isdecimal() and 0 <= int(percent) <= 100 and message:
                    self.progress.setValue(int(percent))
                    self.status.setText(message)
            elif kind == "RESULT":
                self.result = Path(value)
            elif kind == "BACKGROUND":
                self.background_status = value
            elif kind == "ENCODER":
                self.encoder_status = f"编码 {value}"

    def read_errors(self):
        self.errors.extend(bytes(self.process.readAllStandardError()))
        del self.errors[:-8192]

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_busy(False)
            self.status.setText("无法启动 SHARP 推理环境，请按 README 配置运行库。")

    def finished(self, code, exit_status):
        self.read_output()
        self.read_errors()
        self.set_busy(False)
        if code == 0 and exit_status == QProcess.ExitStatus.NormalExit and self.result and self.result.exists():
            note = "　".join(filter(None, (getattr(self, "encoder_status", ""), getattr(self, "background_status", ""))))
            self.status.setText(f"100%　已导出　{self.result}" + (f"　{note}" if note else ""))
            self.guide.set_export(self.result)
            self.preview.set_latest(self.result)
            self.settings.setValue("destination", self.destination.text().strip())
            self.settings.setValue("quality", self.quality.currentData())
            self.settings.setValue("background", self.layers.currentData())
            self.settings.setValue("encoder", self.encoder.currentData())
            self.settings.setValue("format", self.mode.currentData())
            self.settings.setValue("lastExport", str(self.result))
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                self.status.setText(f"100%　已导出　{self.result}（用户设置保存失败）")
            self.open_result.setEnabled(True)
            self.preview_result.show()
        else:
            self.status.setText("生成失败，可调整后重试。")
            QMessageBox.warning(self, "生成失败", self.errors.decode("utf-8", "replace").strip() or "生成进程异常退出。")

    def closeEvent(self, event):
        if self.expand.busy():
            self.tabs.setCurrentWidget(self.expand)
            self.expand.status.setText("正在扩图，请等待保存或取消后再关闭窗口。")
            event.ignore()
        elif self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("正在生成，请在导出完成后关闭窗口。")
            event.ignore()
        else:
            # 直接退出时也写入最后一次编辑，不依赖导出成功。
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                QMessageBox.warning(self, "设置保存失败", "无法保存工作台设置，请检查设置文件的写入权限。\n" +
                                    self.settings.fileName())
            self.models.shutdown()
            self.preview.shutdown()
            super().closeEvent(event)


if __name__ == "__main__":
    if sys.platform == "win32":
        import ctypes
        # 与开始菜单快捷方式共用标识，让任务栏识别工作台窗口。
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WallpaperProject.SharpWallpaperQt")
    app = QApplication(sys.argv)
    apply_workbench_theme(app)
    window = Studio()
    window.show()
    sys.exit(app.exec())
