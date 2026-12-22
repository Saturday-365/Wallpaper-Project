"""在模型管理页检查、导入和下载 SDXL 组件。"""

import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from qt_design import ChoiceBox, PathEdit
from sdxl_setup import DEFAULT_SOURCES, FILES, ROOT, groups, source_url


COMPONENTS = {"model": "SDXL 模型", "lib": "共用推理库", "cuda": "NVIDIA 运行库"}


def data_size(size):
    return f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.1f} MB"


class SdxlPanel(QWidget):
    status_changed = Signal()

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.inventory = {}
        self.operation = None
        self.pausing = self.closing = False
        self.job = QProcess(self)
        self.job.readyReadStandardOutput.connect(self.read_lines)
        self.job.finished.connect(self.finished)
        self.job.errorOccurred.connect(self.process_error)

        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        title = QLabel("SDXL 生成式扩图")
        title.setObjectName("section")
        body.addWidget(title)

        form = QFormLayout()
        body.addLayout(form)
        self.device = ChoiceBox()
        self.device.addItem("CPU", "cpu")
        self.device.addItem("NVIDIA 显卡 · CUDA 12.8", "cuda")
        driver = Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/nvcuda.dll"
        default = "cuda" if driver.is_file() else "cpu"
        saved = self.settings.value("sdxl/device", default, type=str)
        self.device.setCurrentIndex(max(0, self.device.findData(saved)))
        form.addRow("安装目标", self.device)

        local = QHBoxLayout()
        self.folder = PathEdit(self.settings.value("sdxl/localFolder", "", type=str))
        self.folder.setReadOnly(True)
        self.folder.setPlaceholderText("自动检查本机 Hugging Face 缓存")
        self.folder.setAccessibleName("额外扫描目录")
        self.folder.setToolTip("可选择 SDXL 模型快照、Hugging Face 缓存或存放 wheel 的目录。")
        local.addWidget(self.folder, 1)
        self.browse = QPushButton("选择目录…")
        self.browse.clicked.connect(self.pick_folder)
        local.addWidget(self.browse)
        self.clear = QPushButton("清除")
        self.clear.clicked.connect(lambda: self.set_folder(""))
        local.addWidget(self.clear)
        form.addRow("本机文件", local)

        self.sources = QPushButton("下载源设置…")
        self.sources.clicked.connect(self.edit_sources)
        form.addRow("下载来源", self.sources)
        self.location = QLabel(str(ROOT))
        self.location.setWordWrap(True)
        self.location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("安装目录", self.location)
        self.rows = {}
        for key, name in COMPONENTS.items():
            row = QLabel("等待检查")
            row.setWordWrap(True)
            form.addRow(name, row)
            self.rows[key] = row

        self.status = QLabel("正在检查本机组件…")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        body.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        body.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.action = QPushButton("下载缺失组件")
        self.action.setObjectName("primary")
        self.action.clicked.connect(self.download)
        buttons.addWidget(self.action)
        self.import_local = QPushButton("仅导入本机文件")
        self.import_local.clicked.connect(lambda: self.start("offline"))
        buttons.addWidget(self.import_local)
        self.check = QPushButton("重新检查")
        self.check.clicked.connect(lambda: self.start("check"))
        buttons.addWidget(self.check)
        self.open_directory = QPushButton("打开安装目录")
        self.open_directory.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT))))
        buttons.addWidget(self.open_directory)
        buttons.addStretch()
        body.addLayout(buttons)
        self.device.currentIndexChanged.connect(self.device_changed)
        self.start("check")

    def ready(self, device):
        return all(self.inventory.get(key, {}).get("ready") == len(FILES[key]) for key in groups(device))

    def device_changed(self):
        self.settings.setValue("sdxl/device", self.device.currentData())
        self.update_controls()

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择 SDXL 模型快照或组件目录", self.folder.text())
        if path:
            self.set_folder(path)

    def set_folder(self, path):
        self.settings.setValue("sdxl/localFolder", path)
        self.folder.setText(path)
        self.folder.setToolTip(path or "选填。可选 SDXL 模型快照、Hugging Face 缓存或存放 wheel 的目录。")
        self.start("check")

    def edit_sources(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("SDXL 下载源")
        layout = QVBoxLayout(dialog)
        help_text = QLabel("留空使用官方地址。填写 HTTPS 基础地址可换用镜像，所有文件仍按固定版本和 SHA-256 校验。")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        form = QFormLayout()
        layout.addLayout(form)
        edits = {}
        for key, base in DEFAULT_SOURCES.items():
            edit = PathEdit(self.settings.value("sdxl/source/" + key, "", type=str))
            edit.setPlaceholderText(base)
            edit.setMinimumWidth(300)
            edit.setAccessibleName(COMPONENTS[key] + "下载源")
            form.addRow(COMPONENTS[key], edit)
            edits[key] = edit
        examples = QLabel("模型和共用库的镜像需保留官方文件路径。NVIDIA 地址应指向包含 CUDA 12.8 wheel 的目录。")
        examples.setWordWrap(True)
        layout.addWidget(examples)
        controls = QDialogButtonBox()
        controls.addButton("保存", QDialogButtonBox.ButtonRole.AcceptRole)
        controls.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        reset = controls.addButton("恢复官方地址", QDialogButtonBox.ButtonRole.ResetRole)

        def restore_defaults():
            for edit in edits.values():
                edit.clear()

        reset.clicked.connect(restore_defaults)
        layout.addWidget(controls)

        def save():
            values = {key: edit.text().strip() for key, edit in edits.items()}
            try:
                for key, base in values.items():
                    source_url(key, FILES[key][0][0], base)
            except ValueError as exc:
                QMessageBox.warning(dialog, "地址无法使用", str(exc))
                return
            for key, base in values.items():
                self.settings.setValue("sdxl/source/" + key, base)
            dialog.accept()

        controls.accepted.connect(save)
        controls.rejected.connect(dialog.reject)
        dialog.exec()
        self.update_controls()

    def download(self):
        if self.operation == "download":
            self.pausing = True
            self.action.setEnabled(False)
            self.job.kill()
            return
        device = self.device.currentData()
        remaining = self.remaining(device)
        estimate = f"预计下载 {data_size(remaining)}。" if remaining else "会优先校验并复用本机文件。"
        if QMessageBox.question(self, "安装 SDXL 组件",
                                estimate + "缺失或校验失败的文件将从设定的来源下载。") == QMessageBox.StandardButton.Yes:
            self.start("download")

    def remaining(self, device):
        return sum(self.inventory.get(key, {}).get("remaining", sum(size for _, size, _ in FILES[key]))
                   for key in groups(device))

    def start(self, operation):
        if self.job.state() != QProcess.ProcessState.NotRunning:
            return
        self.operation = operation
        self.update_controls()
        self.status.setText({"check": "正在检查本机组件…", "offline": "正在校验本机文件…",
                             "download": "正在准备下载…"}[operation])
        self.progress.setVisible(operation != "check")
        self.progress.setRange(0, 0)
        worker = Path(__file__).with_name("sdxl_setup.py")
        args = ["-B", "-X", "utf8", "-u", str(worker), self.device.currentData()]
        if self.folder.text():
            args.extend(["--folder", self.folder.text()])
        if operation == "check":
            args.append("--check")
        elif operation == "offline":
            args.append("--offline")
        else:
            for key in DEFAULT_SOURCES:
                base = self.settings.value("sdxl/source/" + key, "", type=str)
                if base:
                    args.append(f"--{key}-source={base}")
        self.job.start(sys.executable, args)

    def read_lines(self):
        while self.job.canReadLine():
            line = bytes(self.job.readLine()).decode("utf-8", "replace").rstrip("\r\n")
            kind, _, value = line.partition("\t")
            if kind == "INVENTORY":
                self.inventory = json.loads(value)
            elif kind == "PROGRESS":
                percent, _, stage = value.partition("\t")
                self.progress.setRange(0, 100)
                self.progress.setValue(int(percent))
                self.status.setText(stage)
            elif kind == "STAGE":
                self.status.setText(value)

    def finished(self, code, exit_status):
        self.read_lines()
        errors = bytes(self.job.readAllStandardError()).decode("utf-8", "replace").strip()
        offline = self.operation == "offline"
        self.operation = None
        if self.closing:
            return
        if self.pausing:
            self.pausing = False
            self.start("check")
            return
        self.update_controls()
        if code or exit_status != QProcess.ExitStatus.NormalExit:
            self.status.setText(errors[-600:] or "组件操作中断，重新检查后可继续。")
        elif offline and not self.ready(self.device.currentData()):
            self.status.setText("本机导入结束，所选设备仍有组件待安装。")

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.operation = None
            self.update_controls()
            self.status.setText("无法启动 SDXL 组件管理进程。")

    def update_controls(self):
        device = self.device.currentData()
        ready = self.ready(device)
        busy = self.operation is not None
        local = any(self.inventory.get(key, {}).get("local") for key in groups(device))
        for key, row in self.rows.items():
            info = self.inventory.get(key)
            if info:
                status = [f"{info['ready']}/{len(FILES[key])} 已安装"]
                for field, text in (("local", "本机有文件待校验"), ("partial", "可续传"), ("missing", "缺失")):
                    if info[field]:
                        status.append(f"{info[field]} 项{text}")
                row.setText(" · ".join(status))
        if not busy:
            self.progress.hide()
            self.status.setText("所选设备的组件已就绪。" if ready else
                                f"预计需下载 {data_size(self.remaining(device))}。本机候选文件将在安装时校验。")
        for widget in (self.device, self.check, self.browse, self.sources):
            widget.setEnabled(not busy)
        self.clear.setEnabled(not busy and bool(self.folder.text()))
        self.open_directory.setEnabled(ROOT.is_dir())
        self.import_local.setEnabled(not busy and not ready and local)
        self.action.setEnabled(self.operation == "download" or (not busy and not ready))
        self.action.setText("暂停下载" if self.operation == "download" else "已安装" if ready else "下载缺失组件")
        self.sources.setToolTip("\n".join(self.settings.value("sdxl/source/" + key, "", type=str) or default
                                          for key, default in DEFAULT_SOURCES.items()))
        self.status_changed.emit()

    def shutdown(self):
        self.closing = True
        if self.job.state() != QProcess.ProcessState.NotRunning:
            self.job.kill()
            self.job.waitForFinished()
