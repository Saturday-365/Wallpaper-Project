"""模型清理预览。大文件校验和删除均在后台线程进行。"""

from os.path import commonpath

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from model_storage import CORE, OPTIONAL, RETIRED, UNKNOWN, clean, scan


def space(size):
    for unit, scale in (("GB", 10**9), ("MB", 10**6), ("KB", 1000)):
        if size >= scale:
            return f"{size / scale:.2f} {unit}"
    return f"{size} B"


class Worker(QThread):
    def __init__(self, parent, selected):
        super().__init__(parent)
        self.data, self.runtime = parent.data, parent.runtime
        self.selected = selected
        self.result = self.error = None

    def run(self):
        try:
            if self.selected is None:
                self.result = scan(self.data, self.runtime, self.isInterruptionRequested)
            else:
                self.result = clean(self.data, self.runtime, self.selected)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class StorageDialog(QDialog):
    def __init__(self, parent, data, runtime):
        super().__init__(parent)
        self.data, self.runtime = data, runtime
        self.worker = None
        self.rows = []
        self.setWindowTitle("模型与存储管理")
        self.resize(840, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        title = QLabel("本机模型与历史组件")
        title.setObjectName("heading")
        layout.addWidget(title)
        note = QLabel("仅可勾选通过校验且当前功能不再使用的历史组件。展开可查看文件路径和大小。"
                      "如仍使用旧版工作台，请保留相应组件。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["组件 / 文件", "状态", "大小", "判定依据 / 路径"])
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setStyleSheet("QTreeWidget {background:white; border:1px solid #dae1ec;}"
                                "QTreeWidget::item {padding:5px;}"
                                "QTreeWidget::item:selected {background:#e3efff; color:#123966;}"
                                "QTreeWidget::indicator:unchecked {background:white; border:1px solid #7088a8;"
                                "border-radius:3px;} QHeaderView::section {padding:5px;}")
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i, width in enumerate((236, 94, 106)):
            self.tree.setColumnWidth(i, width)
        self.tree.itemChanged.connect(self.update_total)
        self.tree.currentItemChanged.connect(self.show_detail)
        layout.addWidget(self.tree)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.detail)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        layout.addWidget(self.progress)
        actions = QHBoxLayout()
        self.status = QLabel()
        self.status.setWordWrap(True)
        actions.addWidget(self.status, 1)
        self.refresh = QPushButton("重新扫描")
        self.refresh.clicked.connect(self.reload)
        actions.addWidget(self.refresh)
        self.remove = QPushButton("清理选中项…")
        self.remove.setObjectName("primary")
        self.remove.clicked.connect(self.confirm)
        actions.addWidget(self.remove)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        self.close_button = close
        actions.addWidget(close)
        layout.addLayout(actions)
        self.reload()

    def reject(self):
        if self.worker is None:
            super().reject()
        elif not self.deleting:
            self.cancelled = True
            self.status.setText("正在取消扫描…")
            self.worker.requestInterruption()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)

    def reload(self):
        self.rows.clear()
        self.tree.clear()
        self.detail.setText(str(self.data))
        self.start_task(False)

    def start_task(self, deleting):
        self.cancelled = False
        self.deleting = deleting
        self.status.setText("正在复核并清理选中项…" if deleting else "正在校验文件，较大模型需要一些时间…")
        self.progress.show()
        self.close_button.setText("关闭" if deleting else "取消扫描")
        self.close_button.setEnabled(not deleting)
        for widget in (self.remove, self.refresh, self.tree):
            widget.setEnabled(False)
        self.worker = Worker(self, self.selected() if deleting else None)
        self.worker.finished.connect(self.completed)
        self.worker.start()

    def completed(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if self.cancelled:
            self.reject()
            return
        self.progress.hide()
        self.close_button.setText("关闭")
        for widget in (self.refresh, self.close_button, self.tree):
            widget.setEnabled(True)
        if worker.error:
            self.status.setText("操作未完成，请重新扫描。")
            QMessageBox.warning(self, "模型与存储管理", worker.error)
            if self.deleting:
                self.reload()
            return
        if self.deleting:
            removed, errors = worker.result
            box = QMessageBox(self)
            box.setWindowTitle("模型清理结果")
            box.setText(f"已删除 {space(removed)}。" + ("部分文件未能删除，请查看详情。" if errors else ""))
            if errors:
                box.setDetailedText("\n".join(errors))
            box.exec()
            self.reload()
            return
        self.populate(worker.result)

    def populate(self, groups):
        self.tree.blockSignals(True)
        order = (RETIRED, CORE, OPTIONAL, UNKNOWN)
        for group in sorted(groups, key=lambda g: (order.index(g.state), g.name)):
            row = QTreeWidgetItem(self.tree, [group.name, group.state, space(group.size), group.reason])
            self.rows.append((row, group))
            if group.state == RETIRED:
                row.setCheckState(0, Qt.CheckState.Unchecked)
            row.setToolTip(3, group.reason)
            for item in group.files:
                child = QTreeWidgetItem(row, [item.path.name, "", space(item.size) if item.identity else "—",
                                              str(item.path)])
                child.setToolTip(3, str(item.path))
        self.tree.blockSignals(False)
        if self.rows:
            self.tree.setCurrentItem(self.rows[0][0])
        self.update_total()

    def show_detail(self, row, _previous):
        if not row:
            return
        if row.parent():
            self.detail.setText(row.text(3))
        else:
            group = self.rows[self.tree.indexOfTopLevelItem(row)][1]
            try:
                location = commonpath([item.path.parent for item in group.files])
            except ValueError:
                location = "分布在不同磁盘，请展开查看"
            self.detail.setText(f"{group.reason}　共 {len(group.files)} 项\n{location}")

    def selected(self):
        return [group for row, group in self.rows if group.state == RETIRED
                and row.checkState(0) == Qt.CheckState.Checked]

    def update_total(self):
        selected = self.selected()
        available = sum(g.size for _, g in self.rows if g.state == RETIRED)
        self.status.setText(f"历史组件 {space(available)}　已选 {space(sum(g.size for g in selected))}"
                            if available else "未找到可清理的历史组件。")
        self.remove.setEnabled(bool(selected) and self.worker is None)

    def confirm(self):
        selected = self.selected()
        if not selected or self.worker:
            return
        box = QMessageBox(self)
        box.setWindowTitle("确认永久删除")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"永久删除以下组件，共 {space(sum(g.size for g in selected))}？\n\n"
                    + "\n".join(f"{g.name}　{space(g.size)}" for g in selected))
        box.setInformativeText("请先关闭所有旧版工作台。旧版可能需要重新下载这些组件。"
                               "删除不会经过回收站，可展开详情核对全部路径。")
        box.setDetailedText("\n".join(f"{item.path}　{space(item.size)}" for g in selected for item in g.files))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() == QMessageBox.StandardButton.Yes:
            self.start_task(True)
