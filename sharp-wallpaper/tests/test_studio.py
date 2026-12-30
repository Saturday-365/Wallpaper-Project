"""工作台交互回归，使用隔离的配置目录，不下载或运行模型。"""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QMimeData, QProcess, QSize, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qt_prototype as studio
import qt_workspace_pages as pages
from outpaint import ORIGINAL, REFERENCE
from qt_photo import stamp


class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(studio, "USER_DATA", self.temp), patch.object(pages.ModelDownload, "start"):
            self.window = studio.Studio()
        self.addCleanup(self.window.close)
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.window.resize(900, 580)
        self.window.show()
        self.app.processEvents()

    def test_navigation_interruptions_and_reduced_motion(self):
        window = self.window
        tabs = window.tabs
        window.expand.notes.setPlainText("延伸云层")
        for index in (3, 0, 4, 3, 6, 5):
            tabs.setCurrentIndex(index)
            self.app.processEvents()
            self.assertEqual(tabs.bar.currentIndex(), index)
        self.assertEqual(window.models.back.text(), "返回GPT 扩图")
        window.models.back.click()
        self.assertIs(tabs.currentWidget(), window.expand)
        self.assertEqual(window.expand.notes.toPlainText(), "延伸云层")
        window.preference("reduced_motion", True)
        tabs.setCurrentIndex(3)
        self.assertEqual(tabs.bar.pill, 3.)
        self.assertIsNone(tabs.effect.frame)
        self.assertTrue(tabs.effect.isHidden())
        window.expand.precision.toggle.click()
        self.assertFalse(window.expand.precision.content.isHidden())

    def test_theme_and_backdrop_keep_photo_intact(self):
        window = self.window
        path = self.temp / "颜色.png"
        Image.new("RGB", (400, 800), "orange").save(path)
        window.open_photo(path)
        pixmap = window.photo_preview
        shell = window.centralWidget()
        self.assertTrue(shell.tint)
        window.set_theme("dark")
        self.assertFalse(window.models.scroll.widget().autoFillBackground())
        self.assertFalse(window.guide.scroll.widget().autoFillBackground())
        self.assertEqual(shell.texture().cacheKey(), shell.texture().cacheKey())
        window.preference("opaque", True)
        self.assertIsNone(shell.tint)
        self.assertEqual(pixmap.cacheKey(), window.view.scene().items()[0].pixmap().cacheKey())
        self.assertEqual(window.settings.value("appearance/theme"), "dark")
        self.assertTrue(window.settings.value("appearance/opaque", type=bool))

    def test_background_import_keeps_page_and_rejects_bad_input(self):
        w = self.window
        path = self.temp / "测试.png"
        Image.new("RGB", (700, 400), "teal").save(path)
        for page, index in ((w, 0), (w.expand, 3), (w.watermark, 4)):
            w.tabs.setCurrentIndex(index)
            w.import_photo(page, path)
            self.assertFalse(page.choose.isEnabled())
            w.tabs.setCurrentIndex(5)
            self.assertTrue(w.reader.wait(10000))
            self.app.processEvents()
            self.assertIsNone(w.reader)
            self.assertTrue(page.choose.isEnabled())
            self.assertEqual(w.tabs.currentIndex(), 5)
            self.assertEqual(w.photo if page is w else page.source, path)
        self.assertEqual(set(w.watermark.corners), {"left", "right"})
        w.import_photo(w, self.temp / "缺失.png")
        self.assertTrue(w.reader.wait(10000))
        self.app.processEvents()
        self.assertEqual(w.photo, path)
        self.assertIn("无法打开照片", w.status.text())

    def test_repair_preserves_composition_for_same_source(self):
        w = self.window
        original, fixed = self.temp / "原片.png", self.temp / "修补.png"
        for path in (original, fixed):
            Image.new("RGB", (400, 800), "orange").save(path)
        w.open_photo(original)
        w.name.setText("海边")
        w.ratio.setCurrentText("1:1")
        w.to_expand.click()
        self.assertIsNotNone(w.tabs.effect.shared)
        w.expand.zoom.setValue(70)
        w.expand.turn(12)
        w.expand.move_photo(20, 40)
        target = w.expand.canvas.target
        w.expand.open(fixed, repaired_from=original)
        self.assertEqual(w.expand.canvas.target, target)
        self.assertEqual(w.expand.angle.value(), 12)
        w.open_photo(fixed, repaired_from=original)
        self.assertEqual(w.view.crop_pixels(), (0, 200, 400, 400))
        self.assertEqual(w.name.text(), "海边")
        self.assertEqual(w.photo, fixed)

    def test_photo_drop_uses_copy_and_filters_urls(self):
        for canvas in (self.window.view, self.window.expand.canvas, self.window.watermark.canvas):
            event = Mock()
            data = QMimeData()
            event.mimeData.return_value = data
            data.setUrls([QUrl("https://example.org/file.png")])
            canvas.dragEnterEvent(event)
            self.assertFalse(canvas.drag_active)
            data.setUrls([QUrl.fromLocalFile(str(self.temp / "照片.JPG"))])
            canvas.dragEnterEvent(event)
            self.assertTrue(canvas.drag_active)
            with patch.object(self.window, "import_photo") as load:
                canvas.dropEvent(event)
                load.assert_called_once()
            event.setDropAction.assert_called_with(Qt.DropAction.CopyAction)
            self.assertFalse(canvas.drag_active)

    def test_cross_page_reuse_survives_importing_another_file(self):
        w = self.window
        first, second = self.temp / "海.png", self.temp / "山.png"
        Image.new("RGB", (1024, 768), "teal").save(first)
        Image.new("RGB", (410, 730), "gray").save(second)
        w.open_photo(first)
        w.expand.open(second)
        # 最近一次打开的文件不同，传图仍应复用当前编辑页的版本。
        with patch("qt_photo.decode", side_effect=AssertionError("切页不应解码")):
            w.to_watermark.click()
            self.assertIs(w.watermark.asset, w.asset)
            w.tabs.setCurrentWidget(w.expand)
            w.expand.to_watermark.click()
            self.assertIs(w.watermark.asset, w.expand.asset)
            w.watermark.use_current.click()
            self.assertIs(w.watermark.asset, w.asset)
            w.tabs.setCurrentWidget(w.expand)
            w.expand.use_current.click()
            self.assertIs(w.expand.asset, w.asset)
        Image.new("RGB", (900, 601), "orange").save(first)
        w.tabs.setCurrentIndex(0)
        w.to_expand.click()
        self.assertEqual(w.expand.status.state, "danger")
        self.assertFalse(w.asset.current())
        w.open_photo(first)
        self.assertTrue(w.expand.use_current.isEnabled())
        w.expand.use_current.click()
        self.assertEqual(w.expand.canvas.size_px, (900, 601))

    def test_never_apply_replaced_source_after_worker_finishes(self):
        w = self.window
        photo = self.temp / "替换.png"
        Image.new("RGB", (640, 800)).save(photo)
        w.import_photo(w, photo)
        self.assertTrue(w.reader.wait(10000))
        Image.new("RGB", (801, 800)).save(photo)
        self.app.processEvents()
        self.assertIsNone(w.photo)
        self.assertEqual(w.status.state, "danger")
        self.assertTrue(w.choose.isEnabled())

    def test_preview_worker_failure_and_no_focus_stealing(self):
        w, page = self.window, self.window.watermark
        source = self.temp / "原图.png"
        Image.new("RGB", (800, 600)).save(source)
        page.open(source)
        page.action = "expand"
        page.pending_method = "测试"
        page.set_busy(True)
        page.output = self.temp / "成品.png"
        page.reader = studio.PhotoReader(page, page.output)
        page.reader.finished.connect(page.finish_preview)
        page.reader.start()
        self.assertTrue(page.reader.wait(10000))
        self.app.processEvents()
        self.assertFalse(page.busy())
        self.assertTrue(page.choose.isEnabled())
        self.assertEqual(page.status.state, "danger")
        self.assertIsNone(page.cleaned)
        Image.new("RGB", (800, 600), "orange").save(page.output)
        page.saved_stamp = stamp(page.output)
        w.tabs.setCurrentWidget(w.guide)
        page.reader = studio.PhotoReader(page, page.output)
        page.reader.finished.connect(page.finish_preview)
        page.reader.start()
        self.assertTrue(page.reader.wait(10000))
        self.app.processEvents()
        self.assertIs(w.tabs.currentWidget(), w.guide)
        self.assertIsNone(w.expand.source)
        self.assertIsNotNone(page.cleaned)

    def test_hidden_and_reduced_status_stops_timer(self):
        w = self.window
        w.status.setText("正在处理…", "busy")
        self.assertTrue(w.status.timer.isActive())
        w.tabs.setCurrentWidget(w.guide)
        self.assertFalse(w.status.timer.isActive())
        w.guide.back.click()
        self.assertTrue(w.status.timer.isActive())
        w.preference("reduced_motion", True)
        self.assertFalse(w.status.timer.isActive())
        w.status.setText("完成", "success")
        w.preference("reduced_motion", False)
        self.assertFalse(w.status.timer.isActive())
        self.assertGreater(w.status.contentsMargins().left(), 0)
        w.status.setText("就绪")
        self.assertEqual(w.status.contentsMargins().left(), 0)

    def test_crop_undo_redo_branch_and_repair(self):
        w = self.window
        source, repaired = self.temp / "初始.png", self.temp / "修补.png"
        for path in (source, repaired):
            Image.new("RGB", (800, 600)).save(path)
        w.open_photo(source)
        self.assertFalse(w.undo.isEnabled())
        w.ratio.setCurrentText("1:1")
        w.view.crop = w.view.bounded_rect(0, 30, 400, 400)
        w.view.committed.emit()
        w.reset.click()
        self.assertEqual(w.view.crop_pixels(), (0, 0, 800, 600))
        w.undo.click()
        self.assertEqual(w.ratio.currentText(), "1:1")
        self.assertEqual(w.view.crop_pixels(), (0, 30, 400, 400))
        w.open_photo(repaired, repaired_from=source)
        w.undo.click()
        self.assertEqual(w.view.crop_pixels(), (100, 0, 600, 600))
        w.redo.click()
        self.assertEqual(w.view.crop_pixels(), (0, 30, 400, 400))
        w.ratio.setCurrentText("16:9")
        self.assertFalse(w.redo.isEnabled())
        w.open_photo(source)
        self.assertFalse(w.undo.isEnabled())
        self.assertFalse(w.redo.isEnabled())

    def test_busy_state_preserves_layout_and_text_is_plain(self):
        w = self.window
        path = self.temp / ("山谷与海边" * 15 + ".png")
        Image.new("RGB", (720, 480)).save(path)
        w.open_photo(path)
        for width in (780, 900, 1160, 780):
            w.resize(width, 580)
            self.app.processEvents()
            self.assertEqual(w.width(), width)
            self.assertEqual(w.filename.toolTip(), str(path))
            self.assertTrue(w.filename.text().endswith(".png"))
            before = w.view.geometry()
            w.set_busy(True)
            self.app.processEvents()
            self.assertEqual(w.view.geometry(), before)
            self.assertFalse(w.undo.isEnabled())
            w.set_busy(False)
            self.app.processEvents()
            self.assertEqual(w.view.geometry(), before)
        self.assertEqual(w.status.textFormat(), Qt.TextFormat.PlainText)

    def test_small_window_and_crop(self):
        window = self.window
        photo = self.temp / "山谷.png"
        Image.new("RGB", (800, 600)).save(photo)
        window.open_photo(str(photo))
        window.ratio.setCurrentText("16:9")
        self.app.processEvents()
        self.assertEqual(window.view.crop_pixels(), (0, 75, 800, 450))
        self.assertEqual(window.name.text(), "山谷")
        self.assertTrue(window.generate.isEnabled())
        scroll = window.panel.findChild(QScrollArea)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        self.assertLess(scroll.geometry().bottom(), window.generate.geometry().top())
        folder = str(self.temp / ("文件夹" * 20))
        window.destination.setText(folder)
        window.destination.grab()
        self.assertEqual(window.destination.text(), folder)
        self.assertEqual(window.destination.toolTip(), folder)

    def test_expansion_uses_uncropped_photo_and_validates_ratio(self):
        window = self.window
        photo = self.temp / "竖幅.png"
        Image.new("RGB", (800, 1000)).save(photo)
        window.open_photo(photo)
        window.ratio.setCurrentText("1:1")
        page = window.expand
        window.tabs.setCurrentWidget(page)
        self.app.processEvents()
        page.use_current.click()
        self.assertEqual(page.canvas.size_px, (800, 1000))
        page.minimum.setCurrentIndex(page.minimum.findData(2560))
        self.assertEqual(page.canvas.target, ((2560, 1440), (880, 220)))
        page.position.setValue(0)
        self.assertEqual(page.canvas.target[1], (0, 220))
        page.ratio.setCurrentText("自定义")
        page.custom.setText("0:9")
        self.assertFalse(page.generate.isEnabled())
        page.custom.setText("21：9")
        self.assertTrue(page.generate.isEnabled())
        self.assertIn("图二", page.prompt())
        self.assertEqual(window.view.crop_pixels()[2:], (800, 800))

    def test_watermark_export_and_handoff(self):
        window = self.window
        source = self.temp / "样片.png"
        photo = Image.new("RGBA", (1600, 1600), (40, 80, 120, 205))
        for x in range(1255, 1535, 11):
            photo.paste("white", (x, 1534, x + 5, 1560))
        photo.save(source)
        original = source.read_bytes()
        window.open_photo(source)
        window.to_watermark.click()
        page = window.watermark
        self.assertIs(window.tabs.currentWidget(), page)
        self.assertEqual(page.mark.currentData(), "right")
        self.assertEqual(Path(page.dest.text()), source.parent)
        self.assertEqual(page.suffix.text(), "无水印")
        page.zoom.click()
        self.assertEqual(page.canvas.photo.size(), QSize(480, 208))
        page.preview.click()
        self.assertTrue(page.process.waitForFinished(90000))
        self.assertTrue(page.busy())
        self.assertFalse(page.save.isEnabled())
        self.assertTrue(page.reader.wait(10000))
        self.app.processEvents()
        self.assertFalse(page.busy())
        self.assertTrue(page.method, page.status.text())
        self.assertIsNone(page.output)
        self.assertTrue(page.compare.isEnabled())
        page.compare.pressed.emit()
        page.compare.released.emit()
        conflict = source.with_name("样片-无水印.png")
        conflict.write_bytes(b"keep")
        page.expand.click()
        self.assertTrue(page.process.waitForFinished(30000))
        result = source.with_name("样片-无水印 (2).png")
        self.assertEqual(page.output, result, page.status.text())
        self.assertEqual(conflict.read_bytes(), b"keep")
        self.assertEqual(window.expand.source, result)
        self.assertIs(window.tabs.currentWidget(), window.expand)
        self.assertEqual(result.read_bytes(), (Path(page.temp.path()) / "preview.png").read_bytes())
        with Image.open(result) as saved:
            self.assertEqual(saved.size, photo.size)
            self.assertEqual(saved.getchannel("A").tobytes(), photo.getchannel("A").tobytes())
        window.tabs.setCurrentWidget(page)
        page.wallpaper.click()
        self.assertEqual(window.tabs.currentIndex(), 0)
        self.assertEqual(window.photo, result)
        self.assertFalse(source.with_name("样片-无水印 (3).png").exists())
        page.dest.setText(str(self.temp / "输出"))
        page.suffix.setText("修复")
        page.save.click()
        self.assertTrue(page.process.waitForFinished(30000))
        self.assertEqual(page.output, self.temp / "输出/样片-修复.png")
        self.assertEqual(source.read_bytes(), original)

    def test_manual_mask_required_and_source_change(self):
        source = self.temp / "原片.jpg"
        Image.new("RGB", (720, 480)).save(source)
        window = self.window
        window.expand.open(source)
        window.expand.to_watermark.click()
        page = window.watermark
        self.assertEqual(page.source, source)
        self.assertFalse(page.save.isEnabled())
        page.mark.setCurrentIndex(page.mark.findData("left"))
        self.assertTrue(page.adjust.isEnabled())
        self.assertFalse(page.preview.isEnabled())
        page.masks["left"] = ((30, 110, 200, 160), True)
        page.reset_result()
        page.suffix.setText("../越界")
        page.save.click()
        self.assertFalse(page.busy())
        self.assertFalse(page.output)
        page.suffix.setText("无水印")
        source.write_bytes(b"changed")
        page.save.click()
        self.assertIn("原片已更改", page.status.text())

    def test_model_status_opens_management(self):
        window = self.window
        window.models.idle()
        self.assertEqual(window.model_status.text(), "SHARP 待下载")
        window.model_status.click()
        self.assertIs(window.tabs.currentWidget(), window.models)
        window.models.model = self.temp / "test.pt"
        window.models.idle()
        self.assertEqual(window.model_status.text(), "SHARP 已就绪")

    def test_optional_download_independent_from_sharp(self):
        models = self.window.models
        models.model = self.temp / "sharp.pt"
        with patch.object(models.lama.job, "start") as start:
            models.lama.action.click()
            self.assertEqual(start.call_args.args[1][-2:], ["download", "lama"])
            self.assertEqual(models.model, self.temp / "sharp.pt")
            self.assertEqual(models.lama.spec.cache.name, "inpainting_lama_2025jan.onnx")

    def test_storage_opens_preview_only(self):
        with patch.object(pages, "StorageDialog") as dialog:
            self.window.models.storage.click()
            dialog.assert_called_once_with(self.window.models, pages.USER_DATA, pages.RUNTIME)
            dialog.return_value.exec.assert_called_once()

    def test_navigation_fits_and_expansion_keeps_crop(self):
        window = self.window
        bar = window.tabs.tabBar()
        for width in (900, 780, 1160):
            window.resize(width, 580)
            self.app.processEvents()
            self.assertTrue(bar.rect().contains(bar.tabRect(bar.count() - 1)))
        path = self.temp / "竖图.png"
        Image.new("RGB", (400, 800)).save(path)
        window.open_photo(path)
        window.ratio.setCurrentText("1:1")
        window.to_expand.click()
        self.assertIs(window.tabs.currentWidget(), window.expand)
        self.assertEqual(window.expand.canvas.size_px, (400, 800))
        self.assertEqual(window.view.crop_pixels(), (0, 200, 400, 400))

    def test_preview_drop_filters_and_never_moves_files(self):
        page = self.window.preview
        event = Mock()
        data = QMimeData()
        event.mimeData.return_value = data
        for path in [self.temp, self.temp / "作品.ZIP", self.temp / "project.json", self.temp / "index.html"]:
            data.setUrls([QUrl.fromLocalFile(str(path))])
            with patch.object(page, "open_project") as load:
                page.dropEvent(event)
                load.assert_called_once_with(path)
                event.setDropAction.assert_called_with(Qt.DropAction.CopyAction)
        for items in ([QUrl("https://example.com/a.zip")], [QUrl.fromLocalFile("a.png")], [], [QUrl(), QUrl()]):
            data.setUrls(items)
            self.assertIsNone(page.dropped_project(event))

    def test_preview_aspect_and_framing(self):
        page = self.window.preview
        self.window.tabs.setCurrentWidget(page)
        self.assertFalse(page.aspect.isEnabled())
        image = QImage(1600, 900, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.black)
        page.photo.set_image(image)
        page.show_preview(page.photo)
        self.assertEqual(page.aspect.currentText(), "原始比例")
        self.assertFalse(page.framing.isEnabled())
        with patch.object(page, "screen") as screen:
            screen.return_value.size.return_value = QSize(1920, 1080)
            page.aspect.setCurrentText("当前屏幕")
            self.assertFalse(page.framing.isEnabled())
            screen.return_value.size.return_value = QSize(1280, 1024)
            page.update_screen_preview()
            self.assertTrue(page.framing.isEnabled())
            page.framing.setValue(25)
            for preset, direction in (("9:16", "左"), ("32:9", "上"), ("16:10", "左")):
                page.aspect.setCurrentText(preset)
                target = QSize(*map(int, preset.split(":")))
                self.assertEqual(page.area.source_size, target)
                self.assertIn(direction, page.framing_label.text())
                self.assertEqual(page.photo.framing, 25)
                page.update_screen_preview()
                self.assertEqual(page.area.source_size, target)
            page.aspect.setCurrentText("16:9")
            self.assertFalse(page.framing.isEnabled())
            self.assertIsNone(page.photo.framing)
            page.aspect.setCurrentIndex(0)
            self.assertEqual(page.area.source_size, image.size())

    def test_preview_canvas_belongs_to_window_before_first_load(self):
        window = self.window
        page = window.preview
        handle = window.windowHandle()
        native_id = window.winId()
        canvas = page.canvas
        self.assertIs(canvas.window(), window)
        self.assertGreaterEqual(page.stack.indexOf(canvas), 0)
        self.assertIsNone(canvas.scene)
        window.tabs.setCurrentWidget(page)
        page.switch_mode(False)
        self.assertIs(page.stack.currentWidget(), page.empty)
        self.assertFalse(canvas.isVisible())
        self.assertFalse(page.strength.isEnabled())

        # 首次读取失败时仍显示欢迎页，后续有效作品沿用同一个画布。
        page.job = Mock(scene=None, error="读取失败")
        page.finish_load()
        self.assertEqual(page.status.text(), "读取失败")
        self.assertIs(page.stack.currentWidget(), page.empty)
        camera = dict(width=320, height=180, fx=200, fy=200, cx=160, cy=90,
                      nearDepth=1., maxPixels=57600)
        scene = SimpleNamespace(title="测试", camera=camera, points=bytes(40),
                                strength=50, smoothing=0, detail=0, framing=50)
        for name in ("首次", "切换"):
            with self.subTest(name=name):
                page.job = Mock(scene=scene, path=self.temp / name, original=QImage(), texture=QImage())
                page.finish_load()
                self.app.processEvents()
                self.assertIs(page.canvas, canvas)
                self.assertIs(canvas.scene, scene)
                self.assertIs(window.windowHandle(), handle)
                self.assertEqual(window.winId(), native_id)

    def test_preview_controls_fit_and_restore_project_values(self):
        window = self.window
        window.resize(1160, 704)
        page = window.preview
        window.tabs.setCurrentWidget(page)
        page.details.setText("山谷\n场景尺寸　2560 × 1440\n画布上限　2,073,600 像素\n高斯点数　1,177,785")
        # 独立检查布局与文件值恢复，不依赖显卡创建上下文。
        scene = SimpleNamespace(strength=32, smoothing=48, detail=73, framing=50)
        page.canvas = Mock(scene=scene)
        page.set_motion_controls(True)
        page.framing.setValue(20)
        page.restore.click()
        self.app.processEvents()
        self.assertEqual([s.value() for s in (page.strength, page.smoothing, page.detail, page.framing)],
                         [32, 48, 73, 50])
        self.assertEqual(page.values[page.detail].text(), "73%")
        scroll = page.findChild(QScrollArea)
        self.assertEqual(scroll.verticalScrollBar().maximum(), 0)

    def test_preview_action_reopens_export_after_viewing_another_project(self):
        window = self.window
        window.result = self.temp
        window.errors = bytearray()
        window.finished(0, QProcess.ExitStatus.NormalExit)
        self.assertTrue(window.preview_result.isVisible())
        window.preview.loaded = self.temp / "其他作品"
        window.preview.pending_latest = False
        with patch.object(window.preview, "open_project") as load:
            window.preview_result.click()
            self.assertIs(window.tabs.currentWidget(), window.preview)
            load.assert_called_once_with(window.result)

    def test_direction_controls_follow_visible_gaps(self):
        page = self.window.expand
        self.window.tabs.setCurrentWidget(page)
        path = self.temp / "构图.png"
        Image.new("RGB", (900, 1080)).save(path)
        page.open(path)
        top = page.direction_fields["top"]
        self.assertFalse(top.isVisible())
        page.zoom.setValue(79)
        self.assertTrue(top.isVisible())
        top.setText("延伸发丝")
        self.assertIn("延伸发丝", page.prompt())
        page.mode.setCurrentIndex(1)
        self.assertFalse(page.copy_images[1].isVisible())
        self.assertNotIn("图二", page.prompt())
        page.reset_frame()
        self.assertNotIn("延伸发丝", page.prompt())

    def test_position_sliders_snap_and_direct_copy(self):
        page = self.window.expand
        path = self.temp / "构图.png"
        Image.new("RGB", (800, 1000)).save(path)
        self.window.tabs.setCurrentWidget(page)
        page.open(path)
        page.notes.setPlainText("海边的风，柔和的光。")
        with patch("qt_expand.copy_text") as copy:
            page.copy.click()
            self.assertIn("海边的风", copy.call_args.args[1])
            self.assertEqual(copy.call_args.args[1], page.prompt())
        self.assertTrue(page.copy_images[1].isEnabled())
        page.axes[0].setValue(150)
        page.axes[1].setValue(40)
        page.adjust_axis(1, -1)
        self.assertEqual(page.canvas.target[1], (150, 39))
        page.adjust_axis(1, 0)
        self.assertEqual(page.canvas.target[1], (150, 4))
        page.reset_frame()
        self.assertEqual(page.canvas.target[1], (496, 4))
        self.assertEqual(page.canvas.snap_edges((1, 1)), [0, 0])
        page.turn(90)
        self.assertEqual(page.canvas.snap_edges((101, -99)), [100, -100])

    def test_zoom_rotation_history_and_materials(self):
        page = self.window.expand
        path = self.temp / "构图.png"
        Image.new("RGB", (800, 1000)).save(path)
        self.window.tabs.setCurrentWidget(page)
        page.open(path)
        page.move_photo(300, 40)
        page.canvas.zoomed.emit(25, 500., 240.)
        self.assertEqual(page.canvas.target[1], (250, -10))
        page.reset_frame()
        page.turn(-8.5)
        self.assertIn("逆时针旋转 8.5°", page.prompt())
        page.history_step(-1)
        self.assertEqual(page.angle.value(), 0)
        page.history_step(1)
        self.assertEqual(page.angle.value(), -8.5)
        page.language.setCurrentIndex(1)
        page.notes.setPlainText("Sea and sky")
        self.assertIn("counterclockwise", page.prompt())
        self.assertIn("Sea and sky", page.prompt())
        page.dest.setText(str(self.temp))
        with patch.object(QMessageBox, "warning") as warning:
            page.generate.click()
            self.assertTrue(page.process.waitForFinished(15000))
            warning.assert_not_called()
        self.assertTrue((page.output / ORIGINAL).is_file())
        with Image.open(page.output / REFERENCE) as guide:
            self.assertEqual(guide.size, page.canvas.target[0])
        self.assertEqual((page.output / "扩图提示词.txt").read_text(encoding="utf8"), page.prompt())
        page.zoom.setValue(120)
        self.assertFalse(page.reveal.isEnabled())
