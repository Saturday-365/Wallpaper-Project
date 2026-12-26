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


class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(studio, "USER_DATA", self.temp), patch.object(studio.ModelPage, "start"):
            self.window = studio.Studio()
        self.addCleanup(self.window.close)
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.window.resize(900, 580)
        self.window.show()
        self.app.processEvents()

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

    def test_model_status_opens_management(self):
        window = self.window
        window.models.idle()
        self.assertEqual(window.model_status.text(), "SHARP 待下载")
        window.model_status.click()
        self.assertIs(window.tabs.currentWidget(), window.models)
        window.models.model = self.temp / "test.pt"
        window.models.idle()
        self.assertEqual(window.model_status.text(), "SHARP 已就绪")

    def test_legacy_cleanup_requires_confirmation_and_keeps_other_files(self):
        data = self.temp / "appdata"
        runtime = self.temp / "runtime"
        weights = data / "models"
        weights.mkdir(parents=True)
        runtime.mkdir()
        legacy = [weights / "inpainting_lama_2025jan.onnx",
                  weights / "inpainting_lama_2025jan.onnx.part", runtime / "lama.onnx"]
        keep = [weights / "sharp.pt", runtime / "custom.onnx", self.temp / "lama.onnx"]
        for file in legacy + keep:
            file.write_bytes(b"test")
        button = self.window.models.cleanup_lama
        with (patch.object(pages, "USER_DATA", data), patch.object(pages, "RUNTIME", runtime),
              patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as confirm,
              patch.object(QMessageBox, "information") as done):
            button.click()
            self.assertTrue(all(path.is_file() for path in legacy + keep))
            self.assertTrue(all(str(path) in confirm.call_args.args[2] for path in legacy))
            done.assert_not_called()
            confirm.return_value = QMessageBox.StandardButton.Yes
            button.click()
            self.assertFalse(any(path.exists() for path in legacy))
            self.assertTrue(all(path.is_file() for path in keep))
            done.assert_called_once()

    def test_navigation_fits_and_expansion_keeps_crop(self):
        window = self.window
        bar = window.tabs.tabBar()
        for width in (900, 780, 1160):
            window.resize(width, 580)
            self.app.processEvents()
            self.assertTrue(bar.rect().contains(bar.tabRect(4)))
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
