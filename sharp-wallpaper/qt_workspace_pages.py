"""工作台的模型管理和 Wallpaper Engine 导入页面。"""

import sys
from pathlib import Path
import winreg

from PySide6.QtCore import QProcess, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QScrollArea, QVBoxLayout, QWidget,
)

from export_wallpaper import RUNTIME, USER_DATA
from qt_design import Button, GlassFrame, Status
from qt_model_worker import lama_model, sharp_model
from qt_model_storage import StorageDialog


def paragraph(text):
    widget = QLabel(text)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def scroll_page(widget):
    outer = QVBoxLayout(widget)
    outer.setContentsMargins(0, 0, 0, 0)
    widget.scroll = scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setObjectName("inspector")
    outer.addWidget(scroll)
    content = QWidget()
    content.setObjectName("contents")
    scroll.setWidget(content)
    content.setAutoFillBackground(False)
    scroll.viewport().setAutoFillBackground(False)
    layout = QVBoxLayout(content)
    layout.setContentsMargins(22, 16, 22, 18)
    layout.setSpacing(16)
    return layout


def card(layout):
    panel = GlassFrame()
    panel.setObjectName("panel")
    layout.addWidget(panel)
    body = QVBoxLayout(panel)
    body.setContentsMargins(22, 18, 22, 18)
    body.setSpacing(10)
    return body


class ModelDownload(QWidget):
    status_changed = Signal(str)

    def __init__(self, optional=False):
        super().__init__()
        self.optional = optional
        self.spec = lama_model() if optional else sharp_model()
        self.model = None
        self.operation = None
        self.pausing = False
        self.job = QProcess(self)
        self.job.readyReadStandardOutput.connect(self.read_lines)
        self.job.finished.connect(self.finished)
        self.job.errorOccurred.connect(self.failed_to_start)

    def add_card(self, page):
        layout = card(page)
        row = QHBoxLayout()
        title = QLabel("LaMa" if self.optional else "SHARP")
        title.setObjectName("section")
        row.addWidget(title)
        tag = QLabel("水印修补  ·  可选  ·  93 MB" if self.optional else "壁纸制作  ·  必需  ·  2.81 GB")
        tag.setObjectName("muted")
        row.addWidget(tag)
        row.addStretch()
        self.recheck = Button("重新检查")
        self.recheck.clicked.connect(lambda: self.start("check"))
        self.action = Button("下载模型")
        self.action.setObjectName("soft")
        self.action.clicked.connect(self.toggle_download)
        row.addWidget(self.recheck)
        row.addWidget(self.action)
        layout.addLayout(row)
        self.state = Status("正在检查本机模型…")
        layout.addWidget(self.state)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.location = paragraph("")
        self.location.setObjectName("muted")
        layout.addWidget(self.location)
        note = paragraph("去除水印与微博批量处理共用此模型。未安装时使用 OpenCV Telea。" if self.optional
                         else "SHARP 仅限非商业科学研究和学术开发，许可不包含产品开发。")
        note.setObjectName("muted")
        layout.addWidget(note)

    def start(self, operation):
        if self.job.state() != QProcess.ProcessState.NotRunning:
            return
        self.operation = operation
        self.pausing = False
        self.model = None
        self.location.setText(f"下载位置　{self.spec.cache}")
        self.recheck.setEnabled(False)
        downloading = operation == "download"
        self.status_changed.emit("模型下载中" if downloading else "正在检查模型…")
        self.action.setText("暂停下载" if downloading else "下载模型")
        self.action.setEnabled(downloading)
        self.state.setText("正在连接模型服务器…" if downloading else "正在检查本机模型…")
        self.progress.show()
        self.action.show()
        self.progress.setRange(0, 0)
        worker = Path(__file__).with_name("qt_model_worker.py")
        self.job.start(sys.executable, ["-B", "-X", "utf8", "-u", str(worker), operation]
                       + (["lama"] if self.optional else []))

    def toggle_download(self):
        if self.operation == "download":
            # 子进程只写临时文件，校验完成后才原子替换正式权重。
            self.pausing = True
            self.action.setEnabled(False)
            self.job.kill()
        else:
            self.start("download")

    def read_lines(self):
        while self.job.canReadLine():
            line = bytes(self.job.readLine()).decode("utf-8", "replace").rstrip("\r\n")
            kind, _, value = line.partition("\t")
            if kind == "BYTES":
                received = int(value)
                self.progress.setRange(0, 100)
                self.progress.setValue(received * 100 // self.spec.size)
                self.state.setText(f"已下载 {received / 1048576:,.1f} / {self.spec.size / 1048576:,.1f} MiB")
            elif kind == "STAGE":
                self.state.setText(value)
            elif kind == "READY":
                self.model = Path(value)
                self.state.setText("已安装，去除水印时优先使用" if self.optional else "已安装，可离线制作壁纸", "success")
                self.location.setText(f"正在使用　{value}")
                self.progress.setRange(0, 100)
                self.progress.setValue(100)

    def finished(self, code, exit_status):
        self.read_lines()
        errors = bytes(self.job.readAllStandardError()).decode("utf-8", "replace").strip()
        if self.pausing:
            self.start("check")
            return
        if code or exit_status != QProcess.ExitStatus.NormalExit:
            self.model = None
            self.state.setText(errors or "模型操作中断，可重试。", "danger")
        self.idle()

    def failed_to_start(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.state.setText("无法启动模型管理进程，请检查 Qt 环境。", "danger")
            self.idle()

    def idle(self):
        self.operation = None
        self.status_changed.emit("模型已就绪" if self.model else "模型未就绪")
        if self.progress.maximum() == 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(0)
        self.action.setText("已安装" if self.model else
                            ("继续下载" if Path(str(self.spec.cache) + ".part").is_file() else "下载模型"))
        self.progress.hide()
        self.action.setVisible(self.model is None)
        self.action.setEnabled(self.model is None)
        self.recheck.setEnabled(True)

    def shutdown(self):
        if self.job.state() != QProcess.ProcessState.NotRunning:
            self.pausing = False
            self.job.kill()
            self.job.waitForFinished()


class ModelPage(ModelDownload):
    def __init__(self):
        super().__init__()
        page = scroll_page(self)
        heading = QLabel("模型管理")
        heading.setObjectName("heading")
        header = QHBoxLayout()
        header.addWidget(heading)
        header.addStretch()
        self.back = Button("返回上一页")
        header.addWidget(self.back)
        page.addLayout(header)
        page.setSpacing(16)
        self.add_card(page)
        self.lama = ModelDownload(optional=True)
        optional = QVBoxLayout(self.lama)
        optional.setContentsMargins(0, 0, 0, 0)
        self.lama.add_card(optional)
        page.addWidget(self.lama)
        self.lama.start("check")
        cleanup = card(page)
        title = QLabel("历史模型与组件")
        title.setObjectName("section")
        cleanup.addWidget(title)
        cleanup.addWidget(paragraph("扫描后可查看路径、大小和用途，确认后再清理。"
                                    "当前制作所需的 SHARP 和水印修补可用的 LaMa 会保留。"))
        self.storage = Button("扫描历史模型…")
        self.storage.clicked.connect(self.manage_storage)
        cleanup.addWidget(self.storage, alignment=Qt.AlignmentFlag.AlignLeft)
        page.addStretch()
        self.start("check")

    def manage_storage(self):
        dialog = StorageDialog(self, USER_DATA, RUNTIME)
        dialog.exec()
        dialog.deleteLater()

    def shutdown(self):
        self.lama.shutdown()
        super().shutdown()


def find_projects():
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 431960"
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | view) as handle:
                install, _ = winreg.QueryValueEx(handle, "InstallLocation")
            projects = Path(install) / "projects/myprojects"
            if projects.is_dir():
                return projects
        except OSError:
            continue
    return None


class GuidePage(QWidget):
    def __init__(self):
        super().__init__()
        self.exported = None
        layout = scroll_page(self)
        header = QHBoxLayout()
        title = QLabel("导入指南")
        title.setObjectName("heading")
        header.addWidget(title)
        subtitle = QLabel("Wallpaper Engine")
        subtitle.setObjectName("muted")
        header.addWidget(subtitle)
        header.addStretch()
        self.back = Button("返回上一页")
        header.addWidget(self.back)
        layout.addLayout(header)

        def step(number, title, text):
            body = card(layout)
            top = QHBoxLayout()
            badge = QLabel(str(number))
            badge.setObjectName("step")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(32, 32)
            top.addWidget(badge)
            heading = QLabel(title)
            heading.setObjectName("section")
            top.addWidget(heading)
            top.addStretch()
            body.addLayout(top)
            body.addWidget(paragraph(text))
            return body, top

        first, actions = step(1, "找到导出的作品", "找到包含 project.json 的作品文件夹。若导出的是 ZIP，请先全部解压。")
        self.path_label = paragraph("")
        self.path_label.setObjectName("muted")
        first.addWidget(self.path_label)
        self.open_button = Button("打开导出位置")
        self.open_button.clicked.connect(self.open_export)
        actions.addWidget(self.open_button)
        _, actions = step(2, "复制到本地项目目录", r"把整个作品文件夹复制到 myprojects，最终路径应为 myprojects\作品名\project.json。")
        button = Button("打开项目目录")
        button.clicked.connect(self.open_projects)
        actions.addWidget(button)
        step(3, "在 Wallpaper Engine 中应用", "打开“已安装”，按壁纸名称找到作品并应用。若未显示，先核对目录层级，再重新启动 Wallpaper Engine。")
        layout.addStretch()
        self.set_export(None)

    def set_export(self, path):
        self.exported = path
        self.path_label.setText(f"上次导出　{path}" if path else "完成首次导出后，此处会显示作品位置。")
        self.open_button.setEnabled(bool(path and path.exists()))

    def open_export(self):
        if self.exported and self.exported.exists():
            folder = self.exported if self.exported.is_dir() else self.exported.parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            QMessageBox.information(self, "导出位置", "作品已移动或尚未生成。")

    def open_projects(self):
        projects = find_projects()
        if projects is None:
            folder = QFileDialog.getExistingDirectory(self, "请选择 Steam 中的 wallpaper_engine 安装目录")
            if not folder:
                return
            projects = Path(folder) / "projects/myprojects"
            if not projects.is_dir():
                QMessageBox.warning(self, "项目目录", "所选目录下找不到 projects/myprojects。请在 Steam 库中右键 Wallpaper Engine，选择“管理 → 浏览本地文件”。")
                return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(projects)))
