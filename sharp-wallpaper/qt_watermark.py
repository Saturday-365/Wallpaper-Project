"""单张照片去水印，预览与导出共用同一张全分辨率修补图。"""

import json
from dataclasses import replace
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QProcess, QRectF, QTemporaryDir, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QVBoxLayout, QWidget,
)

from expand_repair import repair_mask
from export_wallpaper import APP_DIR, RUNTIME, wallpaper_title
from qt_design import (
    Status, PhotoLabel, Button, Dialog, CANVAS, Switch, clipped_canvas, ChoiceBox, Inspector, PathEdit, PhotoTarget,
)
from qt_photo import PhotoReader, load_photo, stamp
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


class PhotoCanvas(PhotoTarget):

    def __init__(self):
        super().__init__()
        self.setMinimumSize(250, 180)
        self.photo = None
        self.box = None

    def mousePressEvent(self, event):
        if not self.photo and event.button() == Qt.MouseButton.LeftButton:
            self.choose.emit()

    def paintEvent(self, event):
        with QPainter(self) as p:
            clipped_canvas(p, self.rect())
            if self.welcome(p, "拖入要去水印的照片"):
                return
            p.fillRect(self.rect(), QColor(CANVAS))
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            area = QRectF(self.rect())
            size = self.photo.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(0, 0, size.width(), size.height())
            target.moveCenter(area.center())
            p.drawPixmap(target, self.photo, QRectF(self.photo.rect()))
            if self.box:
                x, y, w, h = self.box
                p.setPen(QPen(QColor("#55eaff"), 2))
                p.drawRect(QRectF(target.x()+x*target.width(), target.y()+y*target.height(),
                                  w*target.width(), h*target.height()))


class WatermarkPage(QWidget):
    def __init__(self, studio):
        super().__init__()
        self.studio = studio
        self.asset = self.repaired = self.reader = self.output_asset = None
        self.source = self.original = self.cleaned = self.output = None
        self.method = None
        self.saved_target = self.saved_stamp = None
        self.masks, self.corners = {}, {}
        self.temp = QTemporaryDir()
        self.process = QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)

        page = QVBoxLayout(self)
        page.setContentsMargins(22, 16, 22, 18)
        page.setSpacing(14)
        header = QHBoxLayout()
        title = QLabel("去除水印")
        title.setObjectName("heading")
        header.addWidget(title)
        self.filename = PhotoLabel()
        header.addWidget(self.filename, 1)
        self.zoom = Button("放大水印")
        self.zoom.setCheckable(True)
        self.zoom.setObjectName("mode")
        self.zoom.toggled.connect(lambda: self.display())
        header.addWidget(self.zoom)
        self.use_current = Button("使用制作页照片")
        self.use_current.clicked.connect(lambda: self.studio.transfer(self, self.studio))
        header.addWidget(self.use_current)
        self.choose = Button("选择照片…")
        self.choose.setObjectName("soft")
        self.choose.clicked.connect(self.pick)
        header.addWidget(self.choose)
        page.addLayout(header)
        main = QHBoxLayout()
        page.addLayout(main, 1)
        main.setSpacing(16)
        self.canvas = PhotoCanvas()
        self.canvas.choose.connect(self.pick)
        self.canvas.dropped.connect(lambda path: self.studio.import_photo(self, path))
        main.addWidget(self.canvas, 1)
        self.panel = Inspector()
        main.addWidget(self.panel)
        body = self.panel.controls

        def heading(text):
            label = QLabel(text)
            label.setObjectName("section")
            body.addWidget(label)

        heading("水印位置")
        self.mark = ChoiceBox()
        self.mark.setAccessibleName("水印位置")
        for name, side in (("请选择位置", ""), ("左下角", "left"), ("右下角", "right")):
            self.mark.addItem(name, side)
        self.mark.currentIndexChanged.connect(self.reset_result)
        row = QHBoxLayout()
        row.addWidget(self.mark, 1)
        self.adjust = Button("调整水印选区…")
        self.adjust.clicked.connect(self.edit_mask)
        row.addWidget(self.adjust)
        body.addLayout(row)
        row = QHBoxLayout()
        self.preview = Button("预览去水印")
        self.preview.setObjectName("soft")
        self.preview.clicked.connect(lambda: self.run("preview"))
        row.addWidget(self.preview)
        self.compare = Button("按住看原图")
        self.compare.pressed.connect(lambda: self.display(True))
        self.compare.released.connect(self.display)
        row.addWidget(self.compare)
        body.addLayout(row)
        self.info = paragraph("优先使用 LaMa，备用 OpenCV Telea。")
        self.info.setObjectName("muted")
        body.addWidget(self.info)
        body.addSpacing(10)
        heading("导出设置")
        self.dest = PathEdit()
        self.dest.setPlaceholderText("默认保存在原图目录")
        self.dest.setAccessibleName("导出目录")
        self.dest.textChanged.connect(self.dest.setToolTip)
        row = QHBoxLayout()
        row.addWidget(self.dest, 1)
        browse = Button("浏览…")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        body.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("文件后缀"))
        self.suffix = QLineEdit("无水印")
        self.suffix.setAccessibleName("去水印文件后缀")
        self.suffix.setClearButtonEnabled(True)
        self.suffix.textChanged.connect(self.update_name)
        row.addWidget(self.suffix, 1)
        body.addLayout(row)
        self.name = paragraph("原文件名-无水印.png")
        self.name.setObjectName("value")
        body.addWidget(self.name)
        body.addWidget(paragraph("按原尺寸保存 PNG，遇到重名自动编号。"))
        body.addStretch()

        self.save = Button("导出修补图")
        self.save.setObjectName("primary")
        self.save.clicked.connect(lambda: self.run("save"))
        self.panel.layout().addWidget(self.save)
        row = QHBoxLayout()
        self.expand = Button("保存并扩图")
        self.wallpaper = Button("保存并制作壁纸")
        self.expand.clicked.connect(lambda: self.run("expand"))
        self.wallpaper.clicked.connect(lambda: self.run("wallpaper"))
        row.addWidget(self.expand)
        row.addWidget(self.wallpaper)
        self.panel.layout().addLayout(row)
        footer = QHBoxLayout()
        self.status = Status("选择一张照片，自动检查左右下角的白色水印。")
        footer.addWidget(self.status, 1)
        self.reveal = Button("打开导出位置")
        self.reveal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output.parent))))
        footer.addWidget(self.reveal)
        page.addLayout(footer)
        self.set_busy(False)

    def busy(self):
        return self.reader is not None or self.process.state() != QProcess.ProcessState.NotRunning

    def update_source_button(self, locked=False):
        source = self.studio.asset
        changed = source and not source.matches(self.asset)
        self.use_current.setVisible(bool(changed))
        self.use_current.setEnabled(bool(changed) and not locked and not self.busy())

    def showEvent(self, event):
        super().showEvent(event)
        self.update_source_button()

    def set_busy(self, busy):
        for widget in (self.panel, self.canvas, self.choose):
            widget.setEnabled(not busy)
        self.update_source_button(busy)
        self.save.setText("处理中…" if busy else "导出修补图")
        self.mark.setEnabled(bool(self.corners))
        side = self.mark.currentData()
        if not side:
            self.zoom.setChecked(False)
        self.zoom.setEnabled(bool(side) and not busy)
        self.adjust.setEnabled(bool(side))
        self.preview.setEnabled(side in self.masks)
        self.compare.setEnabled(self.cleaned is not None)
        self.reveal.setEnabled(bool(self.output) and not busy)
        for button in (self.save, self.expand, self.wallpaper):
            button.setEnabled(side in self.masks)

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择照片", "", "照片 (*.jpg *.jpeg *.png)")
        if path:
            self.studio.import_photo(self, path)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "选择导出目录", self.dest.text())
        if path:
            self.dest.setText(path)

    def open(self, path, prepared=None):
        if not path or self.busy():
            return
        try:
            asset = prepared or load_photo(path)
            source, corners = asset.path, asset.corners
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            QMessageBox.warning(self, "无法打开照片", str(exc))
            return
        self.zoom.setChecked(False)
        self.source, self.asset = source, asset
        self.choose.setText('更换照片…')
        self.original, self.dimensions, self.corners = asset.pixmap, asset.size, corners
        self.filename.set_path(source)
        self.dest.setText(str(source.parent))
        self.update_name()
        self.masks = asset.candidates.copy()
        side = next(iter(self.masks)) if len(self.masks) == 1 else ""
        self.mark.blockSignals(True)
        self.mark.setCurrentIndex(self.mark.findData(side))
        self.mark.blockSignals(False)
        self.reset_result()

    def update_name(self):
        if self.source:
            try:
                self.name.setText(wallpaper_title(self.source, suffix=self.suffix.text()) + ".png")
            except ValueError:
                self.name.setText("请缩短后缀并避开文件名禁用字符。")

    def reset_result(self):
        self.output_asset = self.repaired = self.method = self.cleaned = self.output = None
        self.info.setText("优先使用 LaMa，备用 OpenCV Telea。")
        side = self.mark.currentData()
        if not self.corners:
            text = "图片太小，短边至少需要 128 像素。"
        elif side in self.masks:
            text = "已选中" + self.mark.currentText() + "水印，可调整选区或直接导出。"
        elif side:
            text = "请点击“调整水印选区”手动框选水印。"
        else:
            text = ("两侧均有候选。" if self.masks else "未检测到明显水印。") + "请选择水印位置。"
        self.status.setText(text)
        self.display()
        self.studio.sync_backdrop()
        self.set_busy(False)

    def display(self, original=False):
        show_source = original or not self.cleaned
        self.canvas.photo = self.original if show_source else self.cleaned
        self.canvas.box = None
        side = self.mark.currentData()
        zoomed = self.zoom.isChecked() and side
        self.zoom.setText("查看全图" if zoomed else "放大水印")
        if zoomed:
            # 局部对比直接取自完整图像的底角，避免先缩小整图造成细节丢失。
            patch = (self.corners if show_source else self.repaired.corners)[side]
            self.canvas.photo = QPixmap.fromImage(QImage(patch.tobytes(), 480, 208, 1440, QImage.Format.Format_RGB888))
        if not self.cleaned and side in self.masks:
            w, h = self.dimensions
            unit = min(w, h) / 1600
            x, y, right, bottom = self.masks[side][0]
            self.canvas.box = ((x * unit + (w - 480*unit if side == "right" else 0)) / w,
                               (h + (y-208)*unit) / h, (right-x)*unit/w, (bottom-y)*unit/h)
            if zoomed:
                self.canvas.box = x/480, y/208, (right-x)/480, (bottom-y)/208
        self.canvas.update()

    def run(self, action):
        if self.studio.batch.queue.running:
            self.status.setText("批量制作正在使用模型，请等待完成或停止队列。", "danger")
            return
        side = self.mark.currentData()
        if self.busy() or side not in self.masks:
            return
        if not self.temp.isValid():
            self.status.setText("无法创建临时目录。", "danger")
            return
        try:
            if not self.asset.current():
                raise ValueError("原片已更改，请重新载入。")
            self.action = action
            preview = Path(self.temp.path()) / "preview.png"
            box, solid = self.masks[side]
            data = dict(source=str(self.source), preview=str(preview), side=side, box=box,
                        solid=solid, method=self.method if self.repaired and self.repaired.current() else None)
            if action != "preview":
                folder = Path(self.dest.text().strip())
                if not folder.is_absolute():
                    raise ValueError("请选择完整的保存目录。")
                suffix = self.suffix.text().strip()
                wallpaper_title(self.source, suffix=suffix)
                self.target = folder, suffix
                # 仅复用同一来源、选区和命名下的未更改成品。
                if (self.output and self.output_asset and self.saved_target == self.target and self.output.is_file()
                        and stamp(self.output) == self.saved_stamp):
                    self.forward()
                    return
                data.update(folder=str(folder), suffix=suffix)
            elif self.cleaned:
                self.display()
                return
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc).replace("壁纸名称", "文件名"), "danger")
            return
        self.set_busy(True)
        self.status.setText("正在保存…" if self.method else "正在修补原尺寸照片…", "busy")
        python = RUNTIME / ("python/python.exe" if (RUNTIME / "python").is_dir() else "venv/Scripts/python.exe")
        self.process.start(str(python), ["-B", "-X", "utf8", str(APP_DIR / "expand_repair.py")])
        self.process.write(json.dumps(data).encode("utf8"))
        self.process.closeWriteChannel()

    def failed(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_busy(False)
            self.status.setText("无法启动水印处理进程，请检查运行库。", "danger")

    def finished(self, code, state):
        errors = bytes(self.process.readAllStandardError()).decode("utf8", "replace").strip()
        try:
            if code or state != QProcess.ExitStatus.NormalExit:
                raise ValueError(errors[-400:] or "水印处理进程异常退出。")
            result = json.loads(bytes(self.process.readAllStandardOutput()))
            method = result["method"]
            if self.action != "preview":
                output = Path(result["output"])
                self.saved_target, self.saved_stamp = self.target, stamp(output)
                self.output = output
                self.output_asset = None
            if self.repaired and self.repaired.current() and self.method == method:
                self.finish_result()
                return
            # 推理进程结束后仍需解码全分辨率 PNG。保持原页锁定，允许用户访问其他页面。
            self.pending_method = method
            self.status.setText("正在载入修补结果…", "busy")
            self.reader = PhotoReader(self, Path(self.temp.path()) / "preview.png")
            self.reader.finished.connect(self.finish_preview)
            self.reader.start()
        except (ValueError, KeyError, OSError) as exc:
            self.status.setText(f"处理失败，请检查选区和保存位置。{exc}", "danger")
        finally:
            if self.reader is None:
                self.set_busy(False)

    def finish_preview(self):
        reader, self.reader = self.reader, None
        reader.deleteLater()
        try:
            photo = reader.result()
            if photo.size != self.dimensions:
                raise ValueError("修补后的照片尺寸与原图不一致。")
            self.studio.tabs.reveal_photo(self.canvas)
            self.repaired, self.cleaned = photo, photo.pixmap
            self.method = self.pending_method
            self.finish_result()
        except (ValueError, OSError) as exc:
            saved = f"已保存至 {self.output}。" if self.output and self.action != "preview" else ""
            self.status.setText(f"{saved}无法载入修补预览。{exc}", "danger")
        finally:
            self.set_busy(False)

    def finish_result(self):
        w, h = self.dimensions
        self.info.setText(f"本次修补　{self.method}　·　{w} × {h}")
        self.display()
        self.studio.sync_backdrop()
        if self.action != "preview":
            self.output_asset = replace(self.repaired, path=self.output, version=self.saved_stamp)
        if self.action == "preview":
            self.status.setText("正在预览修补结果，尚未导出。可按住按钮对比原图。", "success")
        elif self.action != "save" and not self.isVisible():
            self.status.setText("照片已保存。再次点击对应按钮可继续编辑。", "success")
        else:
            self.forward()

    def forward(self):
        self.status.setText(f"已保存　{self.output}", "success")
        if self.action == "save":
            return
        prepared = self.output_asset
        if not prepared or not prepared.current():
            self.status.setText("修补图已移动或更改，请重新保存。", "danger")
            return
        if self.action == "expand":
            if self.studio.expand.busy() or not self.studio.expand.isEnabled():
                self.status.setText("图片已保存。扩图任务正在运行，完成后请再次点击跳转。", "success")
                return
            if self.studio.expand.open(self.output, prepared, self.source):
                self.studio.tabs.setCurrentWidget(self.studio.expand)
        elif self.action == "wallpaper":
            if self.studio.process.state() != QProcess.ProcessState.NotRunning or not self.studio.tabs.widget(0).isEnabled():
                self.status.setText("图片已保存。壁纸正在生成，完成后请再次点击跳转。", "success")
                return
            if self.studio.open_photo(self.output, prepared, self.source):
                self.studio.tabs.setCurrentIndex(0)

    def edit_mask(self):
        side = self.mark.currentData()
        box, solid = self.masks.get(side, ((10, 122, 470, 202), False))
        dialog = Dialog(self)
        dialog.setWindowTitle("调整水印选区")
        body = QVBoxLayout(dialog)
        body.setContentsMargins(20, 18, 20, 18)
        body.setSpacing(12)
        body.addWidget(QLabel("拖动重画选区，红色部分将被修补。"))
        checkbox = Switch("整框修补（适用于漏检的文字）")
        checkbox.setChecked(solid)
        view = MaskPreview(self.corners[side], box, checkbox)
        checkbox.toggled.connect(lambda: view.update())
        body.addWidget(view)
        body.addWidget(checkbox)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("应用选区")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("soft")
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
            self.reset_result()
        dialog.deleteLater()
