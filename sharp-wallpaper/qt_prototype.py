"""空间壁纸 Qt 制作界面；SHARP 推理通过独立进程执行。"""

import os
import sys
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QProcess, QProcessEnvironment, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from export_wallpaper import APP_DIR, RUNTIME
from qt_crop_view import CropView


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


def model_path():
    override = os.environ.get("SHARP_WALLPAPER_MODEL")
    if override:
        return Path(override)
    bundled = RUNTIME / "sharp.pt"
    if bundled.is_file():
        return bundled
    return Path(os.environ["LOCALAPPDATA"]) / "SharpWallpaper/models/sharp_2572gikvuh.pt"


STYLE = """
QMainWindow, QWidget#root { background: #f0f2ee; color: #202b25; }
QWidget { font-family: "Microsoft YaHei UI"; font-size: 10pt; }
QLabel { color: #23332a; }
QLabel#heading { font-size: 20pt; font-weight: bold; }
QLabel#section { font-size: 12pt; font-weight: bold; }
QLabel#muted { color: #54645b; }
QFrame#panel { background: #ffffff; border: 1px solid #d7dfd7; border-radius: 10px; }
QPushButton, QComboBox, QLineEdit { border: 1px solid #becac0; border-radius: 5px;
    padding: 6px 9px; background: #ffffff; color: #25332b; }
QPushButton:hover { background: #e8f0e9; }
QPushButton#primary { background: #286342; color: white; font-weight: bold; padding: 10px; }
QPushButton:disabled, QPushButton#primary:disabled { background: #e6eae5; color: #78857c; }
QProgressBar { max-height: 5px; border: none; background: #dce5dc; }
QProgressBar::chunk { background: #41865c; }
"""


def label(text, name):
    widget = QLabel(text)
    widget.setObjectName(name)
    return widget


class Studio(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("空间壁纸工作台 · Qt 原型")
        self.resize(1060, 650)
        self.photo = self.result = None
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.readyReadStandardError.connect(self.read_errors)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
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
        controls.setContentsMargins(16, 18, 16, 18)
        controls.setSpacing(9)
        controls.addWidget(label("裁切", "section"))
        row = QHBoxLayout()
        self.ratio = QComboBox()
        self.ratio.addItems(RATIOS.keys())
        self.ratio.setAccessibleName("裁切比例")
        row.addWidget(self.ratio, 1)
        self.reset = QPushButton("恢复全图")
        self.reset.clicked.connect(self.reset_crop)
        row.addWidget(self.reset)
        controls.addLayout(row)
        self.dimensions = label("原图   —\n选区   —", "muted")
        controls.addWidget(self.dimensions)
        controls.addSpacing(10)
        controls.addWidget(label("导出设置", "section"))
        controls.addWidget(QLabel("画布像素上限"))
        self.quality = QComboBox()
        for key, title in zip(QUALITIES, ("720p", "1080p", "1440p", "4K", "原图像素")):
            self.quality.addItem(title, key)
        self.quality.setCurrentIndex(1)
        controls.addWidget(self.quality)
        self.pixels = label("选择照片后显示可用像素", "muted")
        controls.addWidget(self.pixels)
        controls.addWidget(QLabel("导出格式"))
        self.mode = QComboBox()
        self.mode.addItem("Wallpaper Engine 项目文件夹", "folder")
        self.mode.addItem("ZIP 压缩包", "zip")
        controls.addWidget(self.mode)
        controls.addWidget(QLabel("保存位置"))
        dest_row = QHBoxLayout()
        pictures = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        self.destination = QLineEdit(str(Path(pictures) / "空间壁纸"))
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
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.open_result = QPushButton("打开导出位置")
        self.open_result.clicked.connect(self.show_result)
        self.open_result.hide()
        header.insertWidget(2, self.open_result)
        self.ratio.currentTextChanged.connect(lambda name: self.view.set_ratio(RATIOS[name]))
        self.view.changed.connect(self.update_dimensions)
        self.quality.currentIndexChanged.connect(self.update_dimensions)
        self.generate.setEnabled(False)
        self.ratio.setEnabled(False)
        self.reset.setEnabled(False)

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
        self.ratio.setCurrentIndex(0)
        for i, unit in enumerate(RATIOS.values()):
            self.ratio.model().item(i).setEnabled(not unit or (unit[0] <= w and unit[1] <= h))
        self.view.set_photo(preview, w, h)
        self.filename.setText(self.photo.name)
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.generate.setEnabled(True)
        self.ratio.setEnabled(True)
        self.reset.setEnabled(True)
        self.open_result.hide()
        self.status.setText("照片已就绪")

    def reset_crop(self):
        self.ratio.setCurrentIndex(0)
        self.view.crop = self.view.sceneRect()
        self.view.refresh_crop()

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
        folder = Path(self.destination.text().strip())
        if not folder.is_absolute():
            QMessageBox.warning(self, "保存位置", "请选择完整的导出目录。")
            return
        model = model_path()
        if not model.is_file():
            QMessageBox.warning(self, "缺少模型", "请先在原版生成器的“模型管理”下载模型，再回来生成。")
            return
        python = RUNTIME / ("python/python.exe" if (RUNTIME / "python").is_dir() else "venv/Scripts/python.exe")
        args = ["-X", "utf8", "-u", str(APP_DIR / "export_wallpaper.py"), str(self.photo),
                str(folder), self.mode.currentData(), "--quality", self.quality.currentData()]
        if self.view.crop != self.view.bounds:
            args.extend(["--crop", *map(str, self.view.crop_pixels())])
        env = QProcessEnvironment.systemEnvironment()
        env.insert("SHARP_WALLPAPER_MODEL", str(model))
        self.process.setProcessEnvironment(env)
        self.errors = bytearray()
        self.result = None
        self.open_result.hide()
        self.set_busy(True)
        self.status.setText("正在启动生成程序…")
        self.process.start(str(python), args)

    def read_output(self):
        # 按完整行接收 UTF-8，避免阶段消息在中文字符中间分包。
        while self.process.canReadLine():
            line = bytes(self.process.readLine()).decode("utf-8", "replace").rstrip("\r\n")
            kind, _, value = line.partition("\t")
            if kind == "STAGE":
                self.status.setText(value)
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
            self.status.setText(f"已导出　{self.result}")
            self.open_result.show()
        else:
            self.status.setText("生成失败，可调整后重试。")
            QMessageBox.warning(self, "生成失败", self.errors.decode("utf-8", "replace").strip() or "生成进程异常退出。")

    def show_result(self):
        directory = self.result if self.result.is_dir() else self.result.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def closeEvent(self, event):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("正在生成，请在导出完成后关闭窗口。")
            event.ignore()
        else:
            super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Studio()
    window.show()
    sys.exit(app.exec())
