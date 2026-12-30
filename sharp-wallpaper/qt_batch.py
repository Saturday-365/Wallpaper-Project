"""批量制作工作区。队列在切换页面后仍由主窗口持有。"""

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QEvent, QProcess, QSignalBlocker, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QMessageBox, QPlainTextEdit, QProgressBar, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from batch_queue import BatchQueue, LABELS, TERMINAL, compose, proposed, weibo_code
from qt_batch_files import FileLoader
from qt_design import (Button, ChoiceBox, Dialog, GlassFrame, Inspector, NumberField, PathEdit,
                       PhotoLabel, Switch, TONES, symbol)


def label(text, role="muted"):
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def row(layout, *widgets):
    line = QHBoxLayout()
    line.setSpacing(6)
    for widget in widgets:
        if widget is None:
            line.addStretch()
        else:
            line.addWidget(widget)
    layout.addLayout(line)
    return line


def action(text, slot, role=""):
    button = Button(text)
    button.setObjectName(role)
    button.clicked.connect(slot)
    return button


def duration(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes//60:02}:{minutes%60:02}:{seconds:02}"


class CountField(NumberField, QSpinBox):
    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange:
            # Qt 换肤后会重设无按钮数值框内部布局，即使控件宽度未变。
            QTimer.singleShot(0, self, self.fit_editor)

    def fit_editor(self):
        self.lineEdit().setGeometry(self.rect().adjusted(4, 2, -4, -2))


class Names(QStyledItemDelegate):
    """只编辑名称列。Enter 提交后显式移到下一项，避免 Qt 默认横向跳列。"""

    def __init__(self, page):
        super().__init__(page.table)
        self.page = page

    def createEditor(self, parent, option, index):
        task = self.page.queue.tasks[index.row()]
        if index.column() != 2 or task.state != "wait":
            return None
        editor = QLineEdit(parent)
        editor.task = task
        editor.setAccessibleName("壁纸名称")
        # Qt 在开始编辑后默认全选，等默认焦点处理结束再定位尾段。
        QTimer.singleShot(0, editor, lambda: self.select_tail(editor))
        return editor

    def setEditorData(self, editor, index):
        base = editor.task.base or editor.task.name
        if not editor.isModified() and editor.text() != base:
            editor.setText(base)

    @staticmethod
    def select_tail(editor):
        if editor.isModified():
            return
        base = editor.text()
        code = weibo_code(base)
        # Qt 的光标按 UTF-16 单元计，昵称中也可能包含表情。
        if code:
            start = len(base[:code.start()].encode("utf-16-le")) // 2
            editor.setSelection(start, len(code.group()))
        else:
            editor.end(False)

    def setModelData(self, editor, model, index):
        if editor.task.state == "wait":
            try:
                self.page.queue.rename(editor.task, editor.text())
            except ValueError as exc:
                self.page.notify(str(exc))

    def eventFilter(self, editor, event):
        if (event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and hasattr(editor, "task")):
            task = editor.task
            try:
                self.page.queue.rename(task, editor.text())
            except ValueError as exc:
                self.page.notify(str(exc))
                editor.selectAll()
                return True
            self.closeEditor.emit(editor)
            QTimer.singleShot(0, self.page, lambda: self.page.next_name(task))
            return True
        return super().eventFilter(editor, event)


class BatchPage(QWidget):
    def __init__(self, studio, directory):
        super().__init__()
        self.studio = studio
        self.setObjectName("root")
        self.setAcceptDrops(True)
        self.queue = q = BatchQueue(self, directory, dict(folder=studio.destination.text(),
            quality=studio.quality.currentData(), device=studio.encoder.currentData(), mode=studio.mode.currentData()))
        self.files = FileLoader(self)
        self.files.scanned.connect(self.imported)
        self.files.loaded.connect(self.loaded)
        self.rows = {}
        self.current = None
        self.selected_pix = None
        self.was_running = False
        self.controls = {}
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.timing)
        self.notice = QTimer(self, interval=5000, singleShot=True)
        self.notice.timeout.connect(self.summary)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 12)
        layout.setSpacing(12)
        self.choose = action("添加照片…", self.pick, "soft")
        self.add_folder = action("添加文件夹…", self.pick_folder)
        self.remove = action("移除选中", self.remove_selected)
        self.clear_all = action("清空列表", self.clear)
        row(layout, label("批量制作", "heading"), None, self.clear_all, self.remove, self.add_folder, self.choose)
        body = QHBoxLayout()
        body.setSpacing(14)
        layout.addLayout(body, 1)
        card = GlassFrame()
        card.setObjectName("panel")
        body.addWidget(card, 1)
        left = QVBoxLayout(card)
        left.setContentsMargins(12, 12, 12, 12)
        left.setSpacing(9)
        self.count = label("任务队列", "section")
        self.count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.failures = action("只看失败", self.filter, "mode")
        self.failures.setCheckable(True)
        self.retry_all = action("重试全部失败", self.retry_failed)
        row(left, self.count, self.failures, self.retry_all).setStretch(0, 1)
        self.stack = QStackedWidget()
        left.addWidget(self.stack, 1)
        self.empty = QWidget()
        intro = QVBoxLayout(self.empty)
        intro.addStretch()
        self.art = QLabel()
        for widget in (self.art, label("拖入照片或文件夹", "section"), label("支持 JPG、PNG，包含子文件夹")):
            intro.addWidget(widget, alignment=Qt.AlignmentFlag.AlignCenter)
        intro.addStretch()
        self.stack.addWidget(self.empty)
        self.table = table = QTreeWidget()
        table.setObjectName("batch")
        table.setRootIsDecorated(False)
        table.setHeaderLabels(["序号", "原照片", "壁纸名称", "状态", "进度"])
        table.setIconSize(QSize(40, 40))
        table.setUniformRowHeights(True)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setItemDelegate(Names(self))
        table.setAccessibleName("任务列表，双击或按 F2 编辑名称")
        table.header().setStretchLastSection(False)
        table.header().setSectionsMovable(False)
        table.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.itemDoubleClicked.connect(lambda item, col: self.edit(item))
        table.currentItemChanged.connect(self.selected)
        table.itemSelectionChanged.connect(self.refresh_actions)
        table.installEventFilter(self)
        table.viewport().installEventFilter(self)
        self.stack.addWidget(table)
        self.up = action("上移", lambda: self.move_task(-1), "stepper")
        self.down = action("下移", lambda: self.move_task(1), "stepper")
        self.rename = action("命名", lambda: self.edit(self.table.currentItem()), "stepper")
        self.rename.setToolTip("按 F2 编辑，Enter 确认并进入下一张")
        self.skip = action("跳过", self.skip_task, "stepper")
        self.retry = action("重试", self.retry_task, "stepper")
        self.log = action("日志", self.show_log, "stepper")
        row(left, self.up, self.down, self.rename, None, self.skip, self.retry, self.log)
        self.panel = Inspector()
        body.addWidget(self.panel)
        self.settings()
        self.status = label("")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.time_label = label("")
        row(layout, self.status, self.time_label).setStretch(0, 1)
        self.overall, self.progress = QProgressBar(), QProgressBar()
        for bar in (self.overall, self.progress):
            bar.setTextVisible(False)
        self.total_text = label("总体 0%")
        self.now = label("")
        self.now.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.open_folder = action("打开目录", self.reveal)
        self.pause = action("暂停", lambda: q.control("pause" if not q.paused else "resume"))
        self.stop = action("停止", self.stop_queue)
        self.start = action("开始制作", self.begin, "primary")
        foot = QHBoxLayout()
        foot.setSpacing(9)
        layout.addLayout(foot)
        for text, bar, weight in ((self.total_text, self.overall, 1), (self.now, self.progress, 2)):
            group = QVBoxLayout()
            group.setSpacing(5)
            group.addWidget(text)
            group.addWidget(bar)
            foot.addLayout(group, weight)
        for button in (self.open_folder, self.stop, self.pause, self.start):
            foot.addWidget(button)
        q.message.connect(self.notify)
        q.attention.connect(self.attend)
        q.changed.connect(self.refresh)
        q.completed.connect(self.completed)
        self.refresh()
        studio.suffix.textChanged.connect(self.follow_suffix)
        self.follow_suffix(studio.suffix.text())
        if q.issue:
            self.setEnabled(False)
            self.status.setText(q.issue)
        elif q.tasks:
            self.notify("已恢复上次队列，点击开始制作可继续未完成的任务。")

    def settings(self):
        layout = self.panel.controls
        self.preview = QLabel("选中任务预览照片")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setObjectName("batchPreview")
        self.preview.setFixedHeight(142)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.preview)
        self.filename = PhotoLabel()
        self.details = label("")
        self.details.setFixedHeight(20)
        self.details.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.details.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row(layout, self.filename, self.details).setStretch(0, 1)
        self.details.setFixedWidth(164)
        self.problem = label("")
        self.problem.setObjectName("batchError")
        self.problem.setWordWrap(True)
        self.problem.setMaximumHeight(48)
        layout.addWidget(self.problem)
        self.review = action("两侧均有候选 · 确认处理方式", self.resolve, "soft")
        layout.addWidget(self.review)
        layout.addWidget(label("壁纸命名", "section"))
        naming = self.choice("naming", [("去除微博编码", "weibo"), ("使用原文件名", "source"),
                                        ("逐张手动精简", "manual"), ("自动连续编号", "number")])
        self.apply = action("应用规则", self.apply_names)
        self.apply.setToolTip("按原文件名重新生成全部等待项的名称，覆盖手动编辑的正文")
        row(layout, naming, self.apply).setStretch(0, 1)
        remove = QLineEdit()
        remove.setAccessibleName("额外删除的文字")
        remove.setPlaceholderText("可选，无需填写编码")
        remove.setClearButtonEnabled(True)
        self.bind("remove_text", remove)
        self.remove_label = label("额外删除")
        row(layout, self.remove_label, remove).setStretch(1, 1)
        self.fixed_row = QWidget()
        fixed_layout = QHBoxLayout(self.fixed_row)
        fixed_layout.setContentsMargins(0, 0, 0, 0)
        fixed_layout.setSpacing(6)
        fixed = QLineEdit(self.queue.options["fixed"])
        self.controls["fixed"] = fixed
        fixed.setAccessibleName("固定后缀")
        fixed.setPlaceholderText("可选，自动加连字符")
        fixed.setClearButtonEnabled(True)
        fixed.textChanged.connect(self.change_suffix)
        fixed.editingFinished.connect(self.validate_suffix)
        self.inherit = action("沿用", lambda: self.change_suffix(self.studio.suffix.text(), True), "stepper")
        self.inherit.setToolTip("沿用壁纸制作页的固定后缀。手动更改后只影响批量制作。")
        fixed_layout.addWidget(label("固定后缀"))
        fixed_layout.addWidget(fixed, 1)
        fixed_layout.addWidget(self.inherit)
        layout.addWidget(self.fixed_row)
        self.numbers = QWidget()
        form = QVBoxLayout(self.numbers)
        form.setContentsMargins(0, 0, 0, 0)
        for key, name in (("prefix", "前缀"), ("suffix", "后缀")):
            edit = QLineEdit()
            edit.setPlaceholderText(name + "（可选）")
            edit.setAccessibleName(name)
            self.bind(key, edit)
        row(form, self.controls["prefix"], self.controls["suffix"])
        for key, name, limit in (("start", "起始编号", 99999999), ("digits", "编号位数", 9)):
            spin = CountField()
            spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            spin.setRange(0 if key == "start" else 1, limit)
            spin.setAccessibleName(name)
            self.bind(key, spin)
        row(form, label("起始"), self.controls["start"], label("位数"), self.controls["digits"])
        layout.addWidget(self.numbers)
        self.example = label("")
        self.example.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.example)
        self.options = QWidget()
        form = QVBoxLayout(self.options)
        form.setContentsMargins(0, 2, 0, 0)
        form.setSpacing(7)
        self.bind("clean", Switch("自动去水印"))
        form.addWidget(self.controls["clean"])
        self.repair_settings = QWidget()
        repair = QVBoxLayout(self.repair_settings)
        repair.setContentsMargins(0, 0, 0, 0)
        ambiguity = self.choice("ambiguity", [("使用原图", "original"), ("标记待确认", "mark"), ("暂停并询问", "pause")])
        row(repair, label("两侧均检出"), ambiguity).setStretch(1, 1)
        self.bind("save_copy", Switch("另存原尺寸修补图（PNG）"))
        repair.addWidget(self.controls["save_copy"])
        form.addWidget(self.repair_settings)
        form.addWidget(label("生成与导出", "section"))
        for key, caption, source in (("quality", "像素上限", self.studio.quality),
                                     ("device", "场景编码", self.studio.encoder),
                                     ("mode", "导出格式", self.studio.mode)):
            combo = self.choice(key, [(source.itemText(i), source.itemData(i)) for i in range(source.count())])
            row(form, label(caption), combo).setStretch(1, 1)
        folder = PathEdit()
        folder.setAccessibleName("批量导出目录")
        self.bind("folder", folder)
        row(form, folder, action("浏览…", self.destination))
        layout.addWidget(self.options)
        layout.addStretch()

    def choice(self, key, pairs):
        field = ChoiceBox()
        for text, data in pairs:
            field.addItem(text, data)
        self.bind(key, field)
        return field

    def bind(self, key, field):
        value = self.queue.options[key]
        self.controls[key] = field
        if isinstance(field, ChoiceBox):
            field.setCurrentIndex(max(0, field.findData(value)))
            field.currentIndexChanged.connect(lambda: self.setting(key, field.currentData()))
        elif isinstance(field, QSpinBox):
            field.setValue(value)
            field.valueChanged.connect(lambda n: self.setting(key, n))
        elif isinstance(field, Switch):
            field.setChecked(value)
            field.toggled.connect(lambda on: self.setting(key, on))
        else:
            field.setText(value)
            field.textChanged.connect(lambda s: self.setting(key, s))

    def setting(self, key, value):
        self.queue.options[key] = value.strip() if key == "folder" else value
        self.queue.save_timer.start()
        self.naming()
        if key == "folder" and hasattr(self, "open_folder"):
            self.refresh_actions()

    def follow_suffix(self, value):
        if self.queue.options["follow_suffix"] and self.queue.options["fixed"] != value:
            self.change_suffix(value, True)

    def change_suffix(self, value, follow=False):
        q = self.queue
        if q.issue:
            return
        previous = q.options["fixed"]
        q.options["fixed"] = value
        try:
            compose("照片", {**q.options, "naming": "manual"})
            if q.options["naming"] != "number":
                q.apply_names(suffix_only=True)
        except ValueError as exc:
            q.options["fixed"] = previous
            self.notify(str(exc))
            return
        q.options["follow_suffix"] = follow
        if follow:
            with QSignalBlocker(self.controls["fixed"]):
                self.controls["fixed"].setText(value)
        self.inherit.setEnabled(not follow)
        q.save_timer.start()

    def validate_suffix(self):
        field = self.controls["fixed"]
        if field.text() != self.queue.options["fixed"]:
            with QSignalBlocker(field):
                field.setText(self.queue.options["fixed"])
            self.notify("后缀无效，已恢复上一个有效值。")

    def naming(self):
        q = self.queue
        mode = q.options["naming"]
        self.numbers.setVisible(mode == "number")
        self.controls["remove_text"].setVisible(mode == "weibo")
        self.remove_label.setVisible(mode == "weibo")
        self.fixed_row.setVisible(mode != "number")
        self.inherit.setEnabled(not q.options["follow_suffix"])
        self.apply.setVisible(mode != "manual")
        self.apply.setEnabled(any(t.state == "wait" for t in q.tasks))
        self.repair_settings.setVisible(q.options["clean"])
        self.controls["folder"].setToolTip(q.options["folder"])
        if mode == "manual":
            text = "按退格删微博编码，按 Enter 继续"
        else:
            samples = [(t.path, i) for i, t in enumerate(q.tasks) if t.state == "wait"]
            first = samples[0] if samples else ("姓名_2026-01-01_4797357268406709_05.jpg", 0)
            if self.current and mode != "number":
                first = self.current.path, 0
            try:
                text = "示例　" + proposed(*first, q.options)
                if len(samples) > 1 and mode == "number":
                    text += " … " + proposed(*samples[-1], q.options)
            except ValueError:
                text = "请检查名称或后缀"
        self.example.setToolTip(text)
        self.example.setText(self.example.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 258))

    def apply_names(self):
        try:
            self.queue.apply_names()
            self.notify("已应用到全部等待处理的任务。")
        except ValueError as exc:
            self.notify(str(exc))

    def theme(self, dark):
        self.art.setPixmap(symbol("batch", TONES["accent"][dark]).pixmap(46, 46))
        self.choose.setIcon(symbol("photo", TONES["accent"][dark]))
        self.add_folder.setIcon(symbol("folder", TONES["muted"][dark]))
        self.refresh()

    def pick(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "添加照片", "", "照片 (*.jpg *.jpeg *.png)")
        self.add(paths)

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "添加照片文件夹")
        if path:
            self.add([path])

    def destination(self):
        path = QFileDialog.getExistingDirectory(self, "选择导出目录", self.queue.options["folder"])
        if path:
            self.controls["folder"].setText(path)

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.notify("松开即可将照片和文件夹加入队列。")

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.add(paths)

    def add(self, paths):
        if paths and not self.queue.issue:
            self.queue.imports += 1
            self.files.scan(paths)
            self.notify("正在查找照片…")
            self.refresh_actions()

    def imported(self, paths):
        if self.files.closing:
            return
        before = len(self.queue.tasks)
        self.failures.setChecked(False)
        self.queue.finish_import(paths)
        count = len(self.queue.tasks)-before
        self.notify(f"新增 {count} 张，跳过重复 {len(paths)-count} 张。" if paths else "未找到支持的照片。")

    def loaded(self, task, image, info, large):
        if task not in self.rows:
            return
        if not large:
            self.rows[task].setIcon(1, QIcon(QPixmap.fromImage(image)))
        if task is self.current and large:
            self.selected_pix = QPixmap.fromImage(image)
            self.details.setToolTip(info)
            self.details.setText(info if not image.isNull() else "读取失败")
            self.paint_preview()

    def paint_preview(self):
        if self.selected_pix and not self.selected_pix.isNull():
            self.preview.setPixmap(self.selected_pix.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                        Qt.TransformationMode.SmoothTransformation))
        else:
            self.preview.setText("无法读取照片" if self.current else "选中任务预览照片")

    def selected(self, item, previous=None):
        self.current = task = item.task if item and not item.isHidden() else None
        self.details.clear()
        self.selected_pix = None
        if task:
            self.filename.set_path(Path(task.path))
            self.preview.setText("正在载入…")
            self.files.load(task, True)
        else:
            self.files.selected = None
            self.filename.name = ""
            self.filename.clear()
            self.filename.setToolTip("")
            self.details.setToolTip("")
            self.paint_preview()
        self.refresh_actions()
        self.naming()

    def eventFilter(self, obj, event):
        if obj is self.table.viewport() and event.type() == QEvent.Type.Resize:
            self.columns()
        if obj is self.table and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_F2, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.edit(self.table.currentItem())
                return True
        return super().eventFilter(obj, event)

    def columns(self):
        table = self.table
        width = table.viewport().width()
        small = width < 472
        self.count.setText(("任务 " if small else "任务队列  ") + str(len(self.queue.tasks)))
        table.setColumnHidden(0, small)
        table.setColumnWidth(0, 46)
        table.setColumnWidth(1, 62 if small else min(220, int(width*.30)))
        table.setColumnWidth(3, 88)
        table.setColumnWidth(4, 58)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "panel"):
            self.panel.setFixedWidth(304 if self.width() < 810 else 326)
            self.preview.setFixedHeight(108 if self.height() < 660 else 142)
            self.paint_preview()
            self.columns()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self.paint_preview)
        self.columns()

    def refresh(self):
        q = self.queue
        tasks = q.tasks
        table = self.table
        for t in self.rows.keys() - set(tasks):
            table.takeTopLevelItem(table.indexOfTopLevelItem(self.rows.pop(t)))
        for i, t in enumerate(tasks):
            if t not in self.rows:
                item = QTreeWidgetItem()
                item.task = t
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                item.setSizeHint(0, QSize(46, 54))
                item.setSizeHint(1, QSize(60, 54))
                item.setToolTip(1, t.path)
                item.setText(1, Path(t.path).name)
                self.rows[t] = item
                table.addTopLevelItem(item)
                self.files.load(t)
            item = self.rows[t]
            state = LABELS[t.state]
            if t is q.active and t.state != "review":
                if q.paused:
                    state = "已暂停"
                elif q.request:
                    state = {"pause": "正在暂停", "stop": "正在停止", "skip": "正在跳过"}[q.request]
            # 推理阶段只更新发生变化的行，避免反复提交正编辑的名称。
            key = i, t.name, state, t.percent, t.log[-1] if t.log else "", self.studio.dark
            item.setHidden(self.failures.isChecked() and t.state != "failed")
            if getattr(item, "rendered", None) == key:
                continue
            item.rendered = key
            item.setText(0, f"{i+1:02}")
            item.setText(2, t.name)
            item.setToolTip(2, t.name)
            item.setText(3, state)
            item.setText(4, f"{t.percent}%")
            item.setToolTip(3, t.log[-1] if t.log else state)
            color = {"done": ("#007c5e", "#62dbb5"), "failed": TONES["danger"],
                     "review": ("#98560a", "#ffbd60"), "wait": TONES["muted"],
                     "skipped": TONES["muted"]}.get(t.state, TONES["accent"])
            item.setForeground(3, QColor(color[self.studio.dark]))
        self.stack.setCurrentIndex(int(bool(tasks)))
        if tasks and not self.current:
            self.select_first()
        self.columns()
        if self.was_running and not q.running:
            self.notice.stop()
        self.was_running = q.running
        self.options.setEnabled(not q.running)
        self.naming()
        self.refresh_actions()
        self.timing()
        if not self.notice.isActive() or q.request or q.paused:
            self.summary()
        if q.running != self.clock.isActive():
            if q.running:
                self.clock.start()
            else:
                self.clock.stop()

    def refresh_actions(self):
        if not hasattr(self, "start"):
            return
        q = self.queue
        t = self.current
        waiting = bool(t and t.state == "wait")
        position = q.tasks.index(t) if t in q.tasks else -1
        self.up.setEnabled(waiting and position > 0 and q.tasks[position-1].state == "wait")
        self.down.setEnabled(waiting and position+1 < len(q.tasks) and q.tasks[position+1].state == "wait")
        self.rename.setEnabled(waiting)
        self.remove.setEnabled(any(item.task is not q.active for item in self.table.selectedItems()))
        self.clear_all.setEnabled(bool(q.tasks) and not q.running and not q.imports)
        self.log.setEnabled(t is not None)
        failed = any(j.state == "failed" for j in q.tasks)
        self.retry_all.setEnabled(failed)
        self.failures.setEnabled(failed or self.failures.isChecked())
        self.retry.setEnabled(bool(t and t.state in ("skipped", "failed")))
        self.review.setVisible(bool(t and t.state == "review"))
        self.review.setEnabled(t is not q.active or q.paused)
        problem = t.log[-1] if t and t.log and (t.state == "failed" or "修补图保存失败" in t.log[-1]) else ""
        self.problem.setVisible(bool(problem))
        self.problem.setText(self.problem.fontMetrics().elidedText(problem, Qt.TextElideMode.ElideRight, 248))
        self.problem.setToolTip(problem)
        self.skip.setEnabled(bool(t and (t.state in ("wait", "review") or
            (t is q.active and not q.request and t.state not in ("publish", "done")))))
        self.start.setEnabled(not q.running and not q.imports and any(j.state == "wait" for j in q.tasks))
        self.pause.setText("继续" if q.paused else "暂停")
        self.pause.setEnabled(q.running and not q.request and not (q.active and q.active.state == "review"))
        self.stop.setEnabled(q.running and q.request != "stop")
        self.open_folder.setEnabled(bool(q.options["folder"] or (t and t.output)))

    def timing(self):
        q, t = self.queue, self.queue.active
        elapsed = q.seconds()
        count = len(q.tasks)
        done = sum(j.state in TERMINAL for j in q.tasks)
        fraction = done + (t.percent/100 if t and t.state not in TERMINAL else 0)
        percent = int(100*fraction/max(1, count))
        self.overall.setValue(percent)
        self.total_text.setText(f"总体 {percent}%")
        self.progress.setValue(t.percent if t else 100 if count and done == count else 0)
        if t:
            text = f"{t.percent}%  {LABELS[t.state]} · {t.name}  /  {Path(t.path).name}"
        elif q.running:
            text = "已暂停" if q.paused else "准备下一张"
        else:
            text = "处理结束" if count and done == count else "按列表顺序制作"
        self.now.setToolTip(text)
        self.now.setText(self.now.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(95, self.now.width())))
        timing = "已用 " + duration(elapsed)
        if q.running:
            # 跳过和快速失败的照片没有执行完整推理，不计作一张成功样本。
            current = t.percent/100 if t and t.state not in TERMINAL else 0
            progress = q.successes + current
            todo = sum(j.state == "wait" for j in q.tasks)
            if t and t.state not in TERMINAL:
                todo += 1-current
            remaining = elapsed*todo/progress if progress > .15 and elapsed > 1 else None
            timing += "　剩余 " + (duration(remaining) if remaining is not None else "估算中")
        self.time_label.setText(timing)

    def notify(self, message):
        self.status.setText(message)
        self.status.setToolTip(message)
        self.notice.start()

    def summary(self):
        q = self.queue
        counts = Counter(t.state for t in q.tasks)
        text = "　".join(f"{name} {counts[k]}" for k, name in
                        (("done", "完成"), ("wait", "等待"), ("failed", "失败"), ("skipped", "跳过"), ("review", "待确认")))
        if q.request:
            text = {"pause": "正在暂停", "stop": "正在停止", "skip": "正在跳过"}[q.request] + " · 正在等待当前阶段完成"
        elif q.paused:
            text = "已暂停 · 请确认水印位置" if q.active and q.active.state == "review" else "已暂停 · 可从当前阶段继续"
        elif counts["review"] and not q.running:
            text += "　选择待确认项处理"
        self.status.setText(text)
        self.status.setToolTip(text)

    def select_first(self):
        item = next((i for i in self.rows.values() if not i.isHidden()), None)
        self.table.setCurrentItem(item)
        if not item:
            self.selected(None)

    def filter(self):
        for task, item in self.rows.items():
            item.setHidden(self.failures.isChecked() and task.state != "failed")
        self.select_first()

    def edit(self, item):
        if item and item.task.state == "wait":
            self.panel.findChild(QScrollArea).verticalScrollBar().setValue(0)
            self.table.setCurrentItem(item, 2)
            self.table.editItem(item, 2)
        elif item and item.task.state == "done":
            self.studio.preview.pending_latest = False
            self.studio.tabs.setCurrentWidget(self.studio.preview)
            self.studio.preview.open_project(Path(item.task.output))
        elif item and item.task.state == "review":
            self.resolve()
        elif item:
            self.show_log()

    def next_name(self, task):
        tasks = self.queue.tasks
        if task in tasks:
            for t in tasks[tasks.index(task)+1:]:
                if t.state == "wait" and not self.rows[t].isHidden():
                    self.edit(self.rows[t])
                    break

    def move_task(self, direction):
        t = self.current
        tasks = self.queue.tasks
        pos = tasks.index(t)
        other = pos + direction
        if not 0 <= other < len(tasks) or tasks[other].state != "wait" or t.state != "wait":
            return
        tasks.insert(other, tasks.pop(pos))
        self.table.insertTopLevelItem(other, self.table.takeTopLevelItem(pos))
        self.table.setCurrentItem(self.rows[t])
        self.queue.touch()

    def remove_selected(self):
        selected = {i.task for i in self.table.selectedItems() if i.task is not self.queue.active}
        self.queue.tasks[:] = [t for t in self.queue.tasks if t not in selected]
        self.queue.touch()

    def clear(self):
        if QMessageBox.question(self, "清空队列", "移除所有任务和日志？原照片和已导出的文件会保留。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes and not self.queue.running:
            self.failures.setChecked(False)
            self.queue.tasks.clear()
            self.queue.elapsed = 0.
            self.queue.touch()

    def skip_task(self):
        if self.current:
            self.queue.skip(self.current)

    def retry_task(self):
        self.retry_tasks([self.current])

    def retry_failed(self):
        self.retry_tasks([t for t in self.queue.tasks if t.state == "failed"])

    def retry_tasks(self, tasks):
        restart = (not self.queue.running and not any(t.state == "wait" for t in self.queue.tasks)
                   and any(t and t.state == "failed" for t in tasks))
        self.failures.setChecked(False)
        for t in tasks:
            if t and t.state in ("failed", "skipped"):
                t.reset()
                t.note("已重新排队")
                self.files.load(t)
                # 文件补回后选中行可能未改变，显式刷新右侧预览。
                if t is self.current:
                    self.selected(self.rows[t])
        self.queue.touch()
        if restart:
            self.begin()
            return
        self.notify(f"已重新加入队列 {len(tasks)} 项。" + ("" if self.queue.running else "点击开始制作以执行。"))

    def attend(self, task):
        self.failures.setChecked(False)
        self.filter()
        self.table.setCurrentItem(self.rows[task])
        self.panel.findChild(QScrollArea).verticalScrollBar().setValue(0)
        self.notify("两侧均检出水印，队列已暂停。请在右侧确认。")

    def resolve(self):
        task = self.current
        if not task or task.state != "review":
            return
        menu = QMenu(self)
        for title, choice in (("仅修补左下角", "left"), ("仅修补右下角", "right"), ("使用原图", "original")):
            menu.addAction(title, lambda checked=False, c=choice: self.queue.resolve(task, c))
        menu.exec(self.review.mapToGlobal(self.review.rect().bottomLeft()))
        menu.deleteLater()

    def show_log(self):
        if not self.current:
            return
        t = self.current
        dialog = Dialog(self)
        dialog.setWindowTitle("任务日志 · " + t.name)
        layout = QVBoxLayout(dialog)
        log = QPlainTextEdit()
        log.setReadOnly(True)
        def update():
            log.setPlainText("\n".join([t.path, "", *t.log]))
            log.verticalScrollBar().setValue(log.verticalScrollBar().maximum())
        update()
        self.queue.changed.connect(update)
        layout.addWidget(log)
        layout.addWidget(action("关闭", dialog.accept))
        dialog.resize(560, 360)
        dialog.exec()
        self.queue.changed.disconnect(update)
        dialog.deleteLater()

    def reveal(self):
        directory = Path(self.queue.options["folder"])
        if self.current and self.current.output:
            directory = Path(self.current.output).parent
        if not directory.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
            self.notify("导出目录尚未创建或无法打开。")

    def begin(self):
        s = self.studio
        if s.process.state() != QProcess.ProcessState.NotRunning or s.watermark.busy():
            self.notify("单张制作或去水印尚未完成，请稍后开始。")
            return
        if not s.models.model or not s.models.model.is_file():
            self.notify("请在模型管理中确认 SHARP 已就绪。")
            s.tabs.setCurrentWidget(s.models)
            return
        self.notice.stop()
        self.failures.setChecked(False)
        self.filter()
        self.queue.start(s.models.model)

    def stop_queue(self):
        if QMessageBox.question(self, "停止批量制作", "当前阶段结束后停止，保留已完成的壁纸。未导出的任务下次将从头开始。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.queue.control("stop")

    def completed(self, path):
        self.studio.guide.set_export(path)
        self.studio.preview.set_latest(path)
        self.studio.preview.pending_latest = False
        self.studio.open_result.setEnabled(True)
        self.studio.settings.setValue("lastExport", str(path))

    def shutdown(self):
        self.files.shutdown()
        self.queue.shutdown()
