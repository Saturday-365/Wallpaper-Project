"""空间壁纸 Qt 制作界面；SHARP 推理通过独立进程执行。"""

import sys
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QStandardPaths, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListView, QMainWindow, QMessageBox, QProgressBar, QPushButton, QStyledItemDelegate,
    QTabWidget, QVBoxLayout, QWidget,
)

from export_wallpaper import APP_DIR, RUNTIME, USER_DATA, wallpaper_title
from qt_crop_view import CropView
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


STYLE = """
QMainWindow, QWidget#root, ModelPage, GuidePage { background: #f0f2ee; color: #202b25; }
QWidget { font-family: "Microsoft YaHei UI"; font-size: 10pt; }
QLabel { color: #23332a; }
QLabel#heading { font-size: 20pt; font-weight: bold; }
QLabel#section { font-size: 12pt; font-weight: bold; }
QLabel#muted { color: #54645b; }
QFrame#panel { background: #ffffff; border: 1px solid #d7dfd7; border-radius: 10px; }
QPushButton, QComboBox, QLineEdit { border: 1px solid #becac0; border-radius: 5px;
    padding: 6px 9px; background: #ffffff; color: #25332b; }
QPushButton:hover { background: #e8f0e9; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border-color: #286342; }
QComboBox:hover:enabled { border-color: #64876e; }
QPushButton#primary { background: #286342; color: white; font-weight: bold; padding: 10px; }
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled, QLineEdit:disabled {
    background: #e6eae5; color: #57665c; border-color: #cbd4cd; }
QListView#choices { background: #ffffff; color: #25332b; border: 1px solid #aab8af;
    selection-background-color: #286342; selection-color: #ffffff; outline: none; }
QListView#choices::item { padding: 5px 9px; }
QListView#choices::item:hover:!selected { background: #e6efe8; color: #25332b; }
QListView#choices::item:selected { background: #286342; color: #ffffff; }
QListView#choices::item:disabled { background: #f4f5f3; color: #657168; }
QProgressBar { max-height: 5px; border: none; background: #dce5dc; }
QProgressBar::chunk { background: #41865c; }
QTabWidget::pane { border: 0; background: #f0f2ee; }
QTabBar::tab { padding: 8px 18px; background: #f0f2ee; color: #405047;
    border: 1px solid transparent; border-bottom: 3px solid transparent; }
QTabBar::tab:!selected:hover { background: #e0e9e2; color: #203e2a; }
QTabBar::tab:selected { background: #e1ece3; color: #194b30; border-bottom-color: #286342; }
"""


def apply_workbench_theme(app):
    app.setWindowIcon(QIcon(str(APP_DIR / "workbench.ico")))
    # 弹层窗口和列表委托也读取调色板，确保文字与所在表面使用同一套颜色。
    app.setStyle("Fusion")
    palette = app.style().standardPalette()
    role = QPalette.ColorRole
    for key, color in {
        role.Window: "#f0f2ee", role.WindowText: "#25332b", role.Base: "#ffffff",
        role.AlternateBase: "#f4f5f3", role.Text: "#25332b", role.Button: "#ffffff",
        role.ButtonText: "#25332b", role.Highlight: "#286342", role.HighlightedText: "#ffffff",
        role.ToolTipBase: "#ffffff", role.ToolTipText: "#25332b",
    }.items():
        palette.setColor(key, QColor(color))
    for key in (role.Text, role.WindowText, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor("#657168"))
    app.setPalette(palette)


def choice_box():
    combo = QComboBox()
    view = QListView()
    view.setObjectName("choices")
    combo.setView(view)
    # 用列表委托绘制每行，避免原生菜单跳过 Qt 的文本和选中颜色。
    combo.setItemDelegate(QStyledItemDelegate(combo))
    return combo


def label(text, name):
    widget = QLabel(text)
    widget.setObjectName(name)
    return widget


class Studio(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("空间壁纸工作台")
        self.resize(1060, 650)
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
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(root, "制作壁纸")
        self.preview = PreviewPage()
        self.tabs.addTab(self.preview, "壁纸预览")
        self.models = ModelPage()
        self.guide = GuidePage()
        self.tabs.addTab(self.models, "模型管理")
        self.tabs.addTab(self.guide, "导入指南")
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(label("空间壁纸工作台", "heading"))
        header.addStretch()
        self.choose = QPushButton("选择照片…")
        self.choose.clicked.connect(self.pick_photo)
        header.addWidget(self.choose)
        self.open_result = QPushButton("打开导出位置")
        self.open_result.clicked.connect(self.guide.open_export)
        self.open_result.setEnabled(False)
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
        self.filename.setWordWrap(True)
        toolbar.addWidget(self.filename, 1)
        fit = QPushButton("适应窗口")
        fit.clicked.connect(self.view.fit_photo)
        toolbar.addWidget(fit)
        editor.addLayout(toolbar)
        hint = label("拖动选框移动位置，拖动四角调整大小。Shift 拖动重新框选，滚轮缩放预览。", "muted")
        hint.setWordWrap(True)
        editor.addWidget(hint)

        self.panel = QFrame()
        self.panel.setObjectName("panel")
        self.panel.setFixedWidth(298)
        body.addWidget(self.panel)
        controls = QVBoxLayout(self.panel)
        controls.setContentsMargins(16, 14, 16, 14)
        controls.setSpacing(7)
        controls.addWidget(label("裁切", "section"))
        row = QHBoxLayout()
        self.ratio = choice_box()
        self.ratio.addItems(RATIOS.keys())
        self.ratio.setAccessibleName("裁切比例")
        row.addWidget(self.ratio, 1)
        self.reset = QPushButton("恢复全图")
        self.reset.clicked.connect(self.reset_crop)
        row.addWidget(self.reset)
        controls.addLayout(row)
        self.dimensions = label("原图   —\n选区   —", "muted")
        controls.addWidget(self.dimensions)
        controls.addSpacing(4)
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
        self.suffix.setPlaceholderText("留空关闭，自动加 -")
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
        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel("画布像素上限"))
        self.quality = choice_box()
        self.quality.setAccessibleName("画布像素上限")
        for key, title in zip(QUALITIES, ("720p", "1080p", "1440p", "4K", "原图像素")):
            self.quality.addItem(title, key)
        index = self.quality.findData(self.settings.value("quality", "1080p"))
        self.quality.setCurrentIndex(index if index >= 0 else 1)
        quality_row.addWidget(self.quality, 1)
        controls.addLayout(quality_row)
        self.pixels = label("选择照片后显示可用像素", "muted")
        controls.addWidget(self.pixels)
        controls.addWidget(QLabel("导出格式"))
        self.mode = choice_box()
        self.mode.setAccessibleName("导出格式")
        self.mode.addItem("Wallpaper Engine 项目文件夹", "folder")
        self.mode.addItem("ZIP 压缩包", "zip")
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.settings.value("format", "folder"))))
        controls.addWidget(self.mode)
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
        self.destination = QLineEdit(folder if Path(folder).is_absolute() else str(Path(pictures) / "空间壁纸"))
        dest_row.addWidget(self.destination)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self.pick_folder)
        dest_row.addWidget(browse)
        controls.addLayout(dest_row)
        controls.addStretch()
        self.generate = QPushButton("生成并导出")
        self.generate.setObjectName("primary")
        self.generate.clicked.connect(self.export)
        controls.addWidget(self.generate)
        self.status = label("等待选择照片", "muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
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
        self.photo = Path(path).resolve()
        self.name.setText(self.photo.stem.rstrip(" .") or "空间壁纸")
        self.name.setEnabled(True)
        self.ratio.setCurrentIndex(0)
        for i, unit in enumerate(RATIOS.values()):
            self.ratio.model().item(i).setEnabled(not unit or (unit[0] <= w and unit[1] <= h))
        self.view.set_photo(preview, w, h)
        self.filename.setText(self.photo.name)
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.generate.setEnabled(True)
        self.ratio.setEnabled(True)
        self.reset.setEnabled(True)
        self.status.setText("照片已就绪")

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
            "导出为　" + title, Qt.TextElideMode.ElideMiddle, self.panel.width() - 36))

    def update_dimensions(self):
        if self.view.bounds.isEmpty():
            return
        _, _, w, h = self.view.crop_pixels()
        bounds = self.view.bounds
        self.dimensions.setText(f"原图   {int(bounds.width())} × {int(bounds.height())}\n选区   {w} × {h}")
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
                str(folder), self.mode.currentData(), "--quality", self.quality.currentData(), "--name=" + title]
        if self.view.crop != self.view.bounds:
            args.extend(["--crop", *map(str, self.view.crop_pixels())])
        env = QProcessEnvironment.systemEnvironment()
        env.insert("SHARP_WALLPAPER_MODEL", str(model))
        self.process.setProcessEnvironment(env)
        self.errors = bytearray()
        self.result = None
        self.progress.setValue(0)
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
            self.status.setText(f"100%　已导出　{self.result}")
            self.guide.set_export(self.result)
            self.preview.set_latest(self.result)
            self.settings.setValue("destination", self.destination.text().strip())
            self.settings.setValue("quality", self.quality.currentData())
            self.settings.setValue("format", self.mode.currentData())
            self.settings.setValue("lastExport", str(self.result))
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                self.status.setText(f"100%　已导出　{self.result}（用户设置保存失败）")
            self.open_result.setEnabled(True)
        else:
            self.status.setText("生成失败，可调整后重试。")
            QMessageBox.warning(self, "生成失败", self.errors.decode("utf-8", "replace").strip() or "生成进程异常退出。")

    def closeEvent(self, event):
        if self.process.state() != QProcess.ProcessState.NotRunning:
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
