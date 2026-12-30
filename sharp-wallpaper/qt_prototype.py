"""空间壁纸 Qt 制作界面；SHARP 推理通过独立进程执行。"""

import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QSignalBlocker, QStandardPaths, Qt
from PySide6.QtGui import QColor, QIcon, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QProgressBar,
    QVBoxLayout, QWidget,
)

from export_wallpaper import APP_DIR, RUNTIME, USER_DATA, wallpaper_title
from qt_crop_view import CropView
from qt_batch import BatchPage
from qt_expand import ExpandPage
from qt_shell import Rail, Workspace
from qt_watermark import WatermarkPage
from qt_photo import PhotoReader, load_photo
from qt_design import (
    Status, PhotoLabel, Button, Disclosure, ACCENT, TONES, style, SURFACE, Backdrop, ChoiceBox, Inspector, PathEdit, symbol,
)
from qt_workspace_pages import GuidePage, ModelPage
from qt_wallpaper_preview import PreviewPage


RATIOS = {"自由裁切": None, "16:9": (16, 9), "16:10": (8, 5), "4:3": (4, 3),
          "21:9": (7, 3), "3:2": (3, 2), "1:1": (1, 1), "3:4": (3, 4), "9:16": (9, 16)}
QUALITIES = {"720p": 1280*720, "1080p": 1920*1080, "1440p": 2560*1440,
             "4k": 3840*2160, "original": None}


def apply_workbench_theme(app):
    app.setWindowIcon(QIcon(str(APP_DIR / "workbench-blue.ico")))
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
        # 允许一次拖窄到图标模式，避免宽导航和带文字按钮的旧尺寸提示阻挡缩窗。
        self.setMinimumWidth(760)
        available = self.screen().availableGeometry()
        self.resize(min(1160, available.width() - 32), min(780, available.height() - 64))
        self.photo = self.result = None
        self.encoder_status = ""
        self.settings = QSettings(str(USER_DATA / "settings.ini"), QSettings.Format.IniFormat)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.readyReadStandardError.connect(self.read_errors)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        root = QWidget()
        root.setObjectName("root")
        self.reader = None
        self.asset = None
        self.photo_preview = None
        self.dark = False
        self.reduced_motion = self.settings.value("appearance/reduced_motion", False, type=bool)
        self.opaque = self.settings.value("appearance/opaque", False, type=bool)
        self.tabs = Workspace(self)
        shell = Backdrop()
        frame = QHBoxLayout(shell)
        frame.setContentsMargins(12, 12, 0, 12)
        frame.setSpacing(0)
        frame.addWidget(self.tabs)
        self.setCentralWidget(shell)
        self.tabs.addTab(root, "壁纸制作")
        self.preview = PreviewPage()
        self.tabs.addTab(self.preview, "壁纸预览")
        self.models = ModelPage()
        self.guide = GuidePage()
        self.tabs.addTab(self.models, "模型管理")
        self.tabs.addTab(self.guide, "导入指南")
        self.model_status = Button("正在检查模型…")
        self.model_status.setObjectName("badge")
        self.model_status.clicked.connect(lambda: self.tabs.setCurrentWidget(self.models))
        self.models.status_changed.connect(self.refresh_models)
        self.refresh_models()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 16, 22, 9)
        layout.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(label("壁纸制作", "heading"))
        self.filename = PhotoLabel()
        header.addWidget(self.filename, 1)
        self.choose = Button("选择照片…")
        self.choose.setObjectName("soft")
        self.choose.clicked.connect(self.pick_photo)
        self.choose.setIcon(symbol("photo", "#0759ba"))
        self.open_result = Button("打开导出位置")
        self.open_result.clicked.connect(self.guide.open_export)
        self.open_result.setEnabled(False)
        self.open_result.setIcon(symbol("folder"))
        header.addWidget(self.open_result)
        projects = Button("项目目录")
        projects.setToolTip("打开 Wallpaper Engine 的 myprojects 文件夹")
        projects.clicked.connect(self.guide.open_projects)
        header.addWidget(projects)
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
        self.view.dropped_photo.connect(lambda path: self.import_photo(self, path))
        editor.addWidget(self.view, 1)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.undo = Button()
        self.redo = Button()
        self.crop_history = []
        self.crop_index = -1
        for button, name, key, delta in ((self.undo, "撤销裁切", "Ctrl+Z", -1),
                                         (self.redo, "重做裁切", "Ctrl+Y", 1)):
            button.setAccessibleName(name)
            button.setToolTip(f"{name}  {key}")
            button.setFixedWidth(32)
            button.setObjectName("stepper")
            button.clicked.connect(lambda checked=False, step=delta: self.crop_step(step))
            button.hide()
            toolbar.addWidget(button)
        toolbar.addStretch()
        for key, delta in (("Ctrl+Z", -1), ("Ctrl+Y", 1), ("Ctrl+Shift+Z", 1)):
            shortcut = QShortcut(key, root)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda step=delta: self.crop_step(step))
        self.fit = Button("适应窗口")
        self.fit.clicked.connect(self.view.fit_photo)
        self.to_expand = Button("GPT 扩图")
        self.to_expand.setToolTip("在 GPT 扩图中打开完整照片")
        self.to_expand.clicked.connect(self.expand_original)
        self.to_expand.hide()
        self.to_watermark = Button("去除水印")
        self.to_watermark.clicked.connect(lambda: self.transfer(self.watermark, self))
        self.to_watermark.setToolTip("去除水印")
        self.to_watermark.setAccessibleName("去除水印")
        self.to_expand.setAccessibleName("GPT 扩图")
        self.to_watermark.hide()
        toolbar.addWidget(self.to_watermark)
        toolbar.addWidget(self.to_expand)
        toolbar.addWidget(self.fit)
        editor.addLayout(toolbar)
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
        self.reset = Button("恢复全图")
        self.reset.clicked.connect(self.reset_crop)
        row.addWidget(self.reset)
        controls.addLayout(row)
        self.dimensions = label("原图   —　　 选区   —", "muted")
        controls.addWidget(self.dimensions)
        controls.addSpacing(9)
        controls.addWidget(label("作品命名", "section"))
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
        controls.addWidget(label("导出设置", "section"))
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
        self.expand = ExpandPage(self, RATIOS)
        self.tabs.insertTab(2, self.expand, "GPT 扩图")
        self.watermark = WatermarkPage(self)
        self.tabs.insertTab(3, self.watermark, "去除水印")
        self.batch = BatchPage(self, USER_DATA)
        self.tabs.insertTab(1, self.batch, "批量制作")
        self.rail = Rail(self)
        frame.insertWidget(0, self.rail)
        for page in (self.models, self.guide):
            page.back.clicked.connect(lambda: self.tabs.setCurrentIndex(self.tabs.previous))
        QShortcut("Ctrl+O", self, activated=self.choose_current)
        for index in range(self.tabs.count()):
            nav = self.tabs.bar
            nav.setTabToolTip(index, f"{nav.tabText(index)}  Ctrl+{index+1}")
            QShortcut(f"Ctrl+{index+1}", self, activated=lambda i=index: self.tabs.setCurrentIndex(i))
        self.destination.setAccessibleName("保存位置")
        self.destination.setToolTip(self.destination.text())
        self.destination.textChanged.connect(self.destination.setToolTip)
        dest_row.addWidget(self.destination)
        browse = Button("浏览…")
        browse.clicked.connect(self.pick_folder)
        dest_row.addWidget(browse)
        controls.addLayout(dest_row)
        advanced = Disclosure("高级设置")
        advanced.body.addLayout(encoder_row)
        advanced.body.addWidget(label("自动模式优先使用显卡。", "muted"))
        controls.addWidget(advanced)
        controls.addStretch()
        self.generate = Button("生成并导出")
        self.generate.setObjectName("primary")
        self.generate.clicked.connect(self.export)
        self.panel.layout().addWidget(self.generate)
        self.status = Status("照片和模型均在本机处理")
        self.status.setMinimumHeight(31)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        self.preview_result = Button("预览成品")
        self.preview_result.setObjectName("soft")
        self.preview_result.clicked.connect(self.show_result)
        self.preview_result.hide()
        footer.addWidget(self.preview_result)
        feedback = QVBoxLayout()
        feedback.setSpacing(3)
        feedback.addLayout(footer)
        layout.addLayout(feedback)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        # 为进度条预留空间，生成结束时画布和参数面板保持原位。
        policy = self.progress.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.progress.setSizePolicy(policy)
        self.progress.hide()
        feedback.addWidget(self.progress)
        self.ratio.currentTextChanged.connect(self.change_ratio)
        self.view.committed.connect(self.record_crop)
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

        self.set_theme(self.settings.value("appearance/theme", "light", type=str))
        QApplication.styleHints().colorSchemeChanged.connect(self.system_theme)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "rail"):
            self.rail.adapt(self.width())
            compact = self.width() < 880
            self.to_watermark.setText("" if compact else "去除水印")
            self.to_expand.setText("" if compact else "GPT 扩图")

    def system_theme(self):
        if self.theme == "system":
            self.set_theme("system")

    def preference(self, key, value):
        self.settings.setValue("appearance/" + key, value)
        setattr(self, key, value)
        if key == "reduced_motion":
            self.tabs.effect.clear()
            for status in self.findChildren(Status):
                status.sync_timer()
            self.tabs.bar.animation.stop()
            self.tabs.bar.position_pill(float(self.tabs.currentIndex()))
        else:
            self.set_theme(self.theme)

    def set_theme(self, name):
        self.theme = name
        self.settings.setValue("appearance/theme", name)
        dark = name == "dark" or (name == "system" and
                                  QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        self.dark = dark
        self.tabs.effect.clear()
        shell = self.centralWidget()
        shell.dark, shell.glass, shell.surface = dark, not self.opaque, None
        role = QPalette.ColorRole
        palette = QApplication.palette()
        for key, token in ((role.Window, "surface"), (role.WindowText, "ink"), (role.Text, "ink"),
                           (role.Base, "paper"), (role.Button, "paper"), (role.ButtonText, "ink"),
                           (role.PlaceholderText, "muted"), (role.ToolTipBase, "paper"),
                           (role.ToolTipText, "ink"), (role.AlternateBase, "surface")):
            palette.setColor(key, QColor(TONES[token][dark]))
        self.setPalette(palette)
        self.setStyleSheet(style(dark, not self.opaque))
        self.rail.options.setIcon(symbol("settings", TONES["muted"][dark]))
        self.tabs.bar.icons = [tuple(symbol(name, TONES[token][dark]) for token in ("muted", "accent"))
                               for name in ("photo", "batch", "eye", "expand", "eraser", "layers", "book")]
        self.batch.theme(dark)
        for button, icon in ((self.choose, "photo"), (self.open_result, "folder"),
                             (self.watermark.choose, "photo"), (self.expand.choose, "photo"),
                             (self.to_watermark, "eraser"), (self.to_expand, "expand")):
            button.setIcon(symbol(icon, TONES["accent"][dark]))
        for button, icon in ((self.undo, "undo"), (self.redo, "redo")):
            button.setIcon(symbol(icon, TONES["ink"][dark]))
        self.sync_backdrop()
        shell.update()

    def sync_backdrop(self):
        page = self.tabs.currentWidget()
        pix = self.photo_preview
        if page is self.expand:
            pix = self.expand.canvas.photo
        elif page is self.watermark:
            pix = self.watermark.cleaned or self.watermark.original
        elif page in (self.preview, self.batch):
            pix = None
        self.centralWidget().personalize(pix)

    def refresh_models(self):
        models = self.models
        state = {"check": "检查中", "download": "下载中"}.get(models.operation)
        label = state or ("已就绪" if models.model else "待下载")
        color = "#2278da" if state else "#13a078" if models.model else "#ce7b0d"
        self.model_status.setText(f"SHARP {label}")
        self.model_status.setIcon(symbol("dot", color))
        self.model_status.setToolTip(f"SHARP · 空间重建　{label}")
        if hasattr(self, "rail"):
            self.rail.indicator.setIcon(symbol("dot", color))
            self.rail.indicator.setToolTip(self.model_status.toolTip())
        self.model_status.setAccessibleDescription(self.model_status.toolTip())

    def transfer(self, page, source):
        # 各编辑页持有当前照片的显示副本，切换页面无需再次解码原片。
        asset = source.asset
        if not asset:
            return
        if page.busy() or not page.isEnabled():
            page.status.setText("正在处理上一次的照片，请在完成后重新导入。")
        elif not asset.current():
            page.status.setText("原片已移动或更改，请重新选择照片。", "danger")
        elif not asset.matches(page.asset):
            if page.isVisible():
                self.tabs.reveal_photo(page.canvas)
            page.open(asset.path, asset)
        self.tabs.setCurrentWidget(page)

    def expand_original(self):
        self.transfer(self.expand, self)

    def show_result(self):
        # 用户可能已在预览页打开其他作品，始终定位到这次导出的成品。
        self.preview.set_latest(self.result)
        self.preview.pending_latest = self.preview.loaded != self.result
        self.tabs.setCurrentWidget(self.preview)

    def choose_current(self):
        buttons = (self.choose, self.batch.choose, self.preview.file, self.expand.choose, self.watermark.choose)
        index = self.tabs.currentIndex()
        if 0 <= index < len(buttons):
            buttons[index].click()

    def pick_photo(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择照片", "", "照片 (*.jpg *.jpeg *.png)")
        if path:
            self.import_photo(self, path)

    def import_photo(self, page, path):
        if self.reader is not None:
            page.status.setText("另一张照片正在载入，请稍后再试。")
            return
        if not page.choose.isEnabled():
            return
        page.status.setText("正在载入照片…", "busy")
        self.reader = PhotoReader(page, path)
        self.reader.finished.connect(self.finish_import)
        self.reader.start()
        # 仅锁定本页编辑区，运行中的其他任务和导航保持可用。
        (self.tabs.widget(0) if page is self else page).setEnabled(False)

    def finish_import(self):
        reader, self.reader = self.reader, None
        page = reader.parent()
        target = self.tabs.widget(0) if page is self else page
        target.setEnabled(True)
        reader.deleteLater()
        try:
            photo = reader.result()
        except (OSError, ValueError) as exc:
            page.status.setText(f"无法打开照片。{exc}", "danger")
            return
        self.tabs.reveal_photo(self.view if page is self else page.canvas)
        if page is self:
            self.open_photo(photo.path, photo)
        else:
            page.open(photo.path, photo)

    def open_photo(self, path, prepared=None, repaired_from=None):
        try:
            asset = prepared or load_photo(path)
            preview, (w, h) = asset.pixmap, asset.size
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "无法打开照片", str(exc))
            return
        # 修补结果与原片同尺寸时沿用原片的裁切和自定义作品名。
        preserve = (repaired_from is not None and self.photo in (repaired_from, Path(path))
                    and self.view.bounds.width() == w and self.view.bounds.height() == h)
        if preserve:
            crop, ratio, name = self.view.crop, self.ratio.currentIndex(), self.name.text()
            custom_name = name != self.photo.stem
        self.preview_result.hide()
        self.asset = asset
        self.photo = asset.path
        for tool in (self.expand, self.watermark):
            tool.update_source_button()
        self.name.setText(self.photo.stem.rstrip(" .") or "空间壁纸")
        self.name.setEnabled(True)
        with QSignalBlocker(self.ratio):
            self.ratio.setCurrentIndex(0)
        for i, unit in enumerate(RATIOS.values()):
            self.ratio.model().item(i).setEnabled(not unit or (unit[0] <= w and unit[1] <= h))
        self.photo_preview = preview
        self.view.set_photo(preview, w, h)
        if preserve:
            with QSignalBlocker(self.ratio):
                self.ratio.setCurrentIndex(ratio)
            self.view.unit = RATIOS[self.ratio.currentText()]
            self.view.crop = crop
            self.view.refresh_crop()
            if custom_name:
                self.name.setText(name)
        self.sync_backdrop()
        self.filename.set_path(self.photo)
        if not preserve:
            self.crop_history.clear()
            self.crop_index = -1
        self.undo.show()
        self.redo.show()
        self.record_crop()
        self.generate.setEnabled(True)
        self.to_watermark.show()
        self.to_expand.show()
        self.fit.show()
        self.choose.setText("更换照片…")
        self.ratio.setEnabled(True)
        self.reset.setEnabled(True)
        self.status.setText("拖动边角裁切   ·   Shift 重新框选   ·   滚轮缩放")
        return True

    def change_ratio(self, name):
        self.view.set_ratio(RATIOS[name])
        self.record_crop()

    def reset_crop(self):
        with QSignalBlocker(self.ratio):
            self.ratio.setCurrentIndex(0)
        self.view.unit = None
        self.view.crop = self.view.sceneRect()
        self.view.refresh_crop()
        self.record_crop()

    def record_crop(self):
        # 只保存比例与原图坐标，拖动结束记一次，不复制图片。
        state = self.ratio.currentIndex(), self.view.crop_pixels()
        if self.crop_index < 0 or self.crop_history[self.crop_index] != state:
            self.crop_history = self.crop_history[:self.crop_index+1][-99:] + [state]
            self.crop_index = len(self.crop_history)-1
        self.undo.setEnabled(self.view.isEnabled() and self.crop_index > 0)
        self.redo.setEnabled(self.view.isEnabled() and self.crop_index+1 < len(self.crop_history))

    def crop_step(self, delta):
        index = self.crop_index + delta
        if not self.view.isEnabled() or self.view.gesture or not 0 <= index < len(self.crop_history):
            return
        self.crop_index = index
        ratio, rect = self.crop_history[index]
        with QSignalBlocker(self.ratio):
            self.ratio.setCurrentIndex(ratio)
        self.view.unit = RATIOS[self.ratio.currentText()]
        self.view.crop = self.view.bounded_rect(*rect)
        self.view.refresh_crop()
        self.record_crop()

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
        self.generate.setText("正在生成…" if busy else "生成并导出")
        if self.photo:
            self.record_crop()

    def export(self):
        if self.batch.queue.running:
            self.status.setText("批量制作正在使用模型，请等待完成或停止队列。", "danger")
            return
        if not self.asset or not self.asset.current():
            self.status.setText("原片已移动或更改，请重新选择照片。", "danger")
            return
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
        self.encoder_status = ""
        self.process.setProcessEnvironment(env)
        self.errors = bytearray()
        self.result = None
        self.progress.setValue(0)
        self.preview_result.hide()
        self.set_busy(True)
        self.status.setText("0%　正在启动生成程序　正在估算完成时间", "busy")
        self.process.start(str(python), args)

    def read_output(self):
        # 按完整行接收 UTF-8，避免阶段消息在中文字符中间分包。
        while self.process.canReadLine():
            line = bytes(self.process.readLine()).decode("utf-8", "replace").rstrip("\r\n")
            kind, _, value = line.partition("\t")
            if kind == "STAGE":
                self.status.setText(value, "busy")
            elif kind == "PROGRESS":
                percent, _, message = value.partition("\t")
                if percent.isascii() and percent.isdecimal() and 0 <= int(percent) <= 100 and message:
                    self.progress.setValue(int(percent))
                    self.status.setText(message, "busy")
            elif kind == "RESULT":
                self.result = Path(value)
            elif kind == "ENCODER":
                self.encoder_status = f"编码 {value}"

    def read_errors(self):
        self.errors.extend(bytes(self.process.readAllStandardError()))
        del self.errors[:-8192]

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_busy(False)
            self.status.setText("无法启动 SHARP 推理环境，请按 README 配置运行库。", "danger")

    def finished(self, code, exit_status):
        self.read_output()
        self.read_errors()
        self.set_busy(False)
        if code == 0 and exit_status == QProcess.ExitStatus.NormalExit and self.result and self.result.exists():
            note = self.encoder_status
            self.status.setText(f"100%　已导出　{self.result}" + (f"　{note}" if note else ""), "success")
            self.guide.set_export(self.result)
            self.preview.set_latest(self.result)
            self.settings.setValue("destination", self.destination.text().strip())
            self.settings.setValue("quality", self.quality.currentData())
            self.settings.setValue("encoder", self.encoder.currentData())
            self.settings.setValue("format", self.mode.currentData())
            self.settings.setValue("lastExport", str(self.result))
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                self.status.setText(f"100%　已导出　{self.result}（用户设置保存失败）", "danger")
            self.open_result.setEnabled(True)
            self.preview_result.show()
        else:
            self.status.setText("生成失败，可调整后重试。", "danger")
            QMessageBox.warning(self, "生成失败", self.errors.decode("utf-8", "replace").strip() or "生成进程异常退出。")

    def closeEvent(self, event):
        if self.batch.queue.running:
            self.tabs.setCurrentWidget(self.batch)
            self.batch.notify("批量任务尚未结束。请先停止队列，再关闭窗口。")
            event.ignore()
        elif self.reader is not None:
            loading = self.reader.parent()
            self.tabs.setCurrentWidget(self.tabs.widget(0) if loading is self else loading)
            loading.status.setText("正在载入照片，请在完成后关闭窗口。", "busy")
            event.ignore()
        elif self.watermark.busy():
            self.tabs.setCurrentWidget(self.watermark)
            self.watermark.status.setText("正在处理照片，请在完成后关闭窗口。", "busy")
            event.ignore()
        elif self.expand.busy():
            self.tabs.setCurrentWidget(self.expand)
            self.expand.status.setText("正在导出素材，请在导出完成后关闭窗口。", "busy")
            event.ignore()
        elif self.process.state() != QProcess.ProcessState.NotRunning:
            self.tabs.setCurrentIndex(0)
            self.status.setText("正在生成，请在导出完成后关闭窗口。", "busy")
            event.ignore()
        else:
            # 直接退出时也写入最后一次编辑，不依赖导出成功。
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                QMessageBox.warning(self, "设置保存失败", "无法保存工作台设置，请检查设置文件的写入权限。\n" +
                                    self.settings.fileName())
            self.batch.shutdown()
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
