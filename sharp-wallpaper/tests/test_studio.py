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
from qt_sdxl_models import SdxlPanel
from sdxl_setup import FILES


class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with (patch.object(studio, "USER_DATA", self.temp), patch.object(studio.ModelPage, "start"),
              patch.object(SdxlPanel, "start")):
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
        page.minimum.setCurrentIndex(1)
        self.assertEqual(page.canvas.target, ((2560, 1440), (880, 220)))
        page.position.setValue(0)
        self.assertEqual(page.canvas.target[1], (0, 220))
        page.ratio.setCurrentText("自定义")
        page.custom.setText("0:9")
        self.assertFalse(page.generate.isEnabled())
        page.custom.setText("21：9")
        self.assertTrue(page.generate.isEnabled())
        with patch("qt_expand.installed", return_value=False):
            page.generate.click()
        self.assertIs(window.tabs.currentWidget(), window.models)
        self.assertEqual(window.view.crop_pixels()[2:], (800, 800))

    def test_model_status_opens_management(self):
        window = self.window
        window.models.idle()
        self.assertEqual(window.model_status.text(), "待下载  0/2")
        window.model_status.click()
        self.assertIs(window.tabs.currentWidget(), window.models)
        window.models.model = self.temp / "test.pt"
        window.models.idle()
        self.assertEqual(window.model_status.text(), "模型可用  1/2")
        self.assertIn("SDXL · 生成式扩图　未就绪", window.model_status.toolTip())
        panel = window.models.sdxl
        panel.inventory = {key: dict(ready=len(FILES[key]), local=0, partial=0, missing=0, remaining=0)
                           for key in ("model", "lib")}
        panel.update_controls()
        self.assertEqual(window.model_status.text(), "模型就绪  2/2")
        self.assertIn("SDXL · 生成式扩图　CPU 已就绪", window.model_status.toolTip())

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

    def test_sdxl_shortcut_leads_to_matching_model_controls(self):
        window = self.window
        page = window.expand
        window.tabs.setCurrentWidget(page)
        page.engine.setCurrentIndex(page.engine.findData("cuda"))
        path = self.temp / "备份"
        path.mkdir()
        panel = window.models.sdxl
        with patch("qt_expand.installed", return_value=False), patch.object(page.process, "start") as start:
            page.generate_image()
            start.assert_not_called()
        self.assertIs(window.tabs.currentWidget(), window.models)
        self.assertEqual(panel.device.currentData(), "cuda")
        with patch.object(panel, "start") as check:
            panel.set_folder(str(path))
        check.assert_called_once_with("check")
        self.assertEqual(window.settings.value("sdxl/localFolder"), str(path))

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

    def test_zoom_anchor_and_crop_export_without_model(self):
        page = self.window.expand
        path = self.temp / "构图.png"
        Image.new("RGB", (800, 1000)).save(path)
        self.window.tabs.setCurrentWidget(page)
        page.open(path)
        page.move_photo(300, 40)
        page.canvas.zoomed.emit(25, 500., 240.)
        self.assertEqual(page.canvas.target[1], (250, -10))
        page.reset_frame()
        page.zoom.setValue(300)
        page.dest.setText(str(self.temp))
        with patch("qt_expand.installed", return_value=False), patch.object(page.process, "start") as start:
            page.generate.click()
            args = start.call_args.args[1]
            self.assertEqual(args[args.index("--zoom")+1], "300")
            self.assertEqual(args[args.index("--origin")+1:args.index("--zoom")], ["-304", "-996"])
        page.set_busy(False)

    def test_local_generation_uses_selected_sdxl_device(self):
        window = self.window
        page = window.expand
        window.tabs.setCurrentWidget(page)
        path = self.temp / "原图.png"
        Image.new("RGB", (800, 1000)).save(path)
        page.open(path)
        page.engine.setCurrentIndex(page.engine.findData("cuda"))
        page.dest.setText(str(self.temp))
        page.prompt.setText("-window, soft light")
        self.assertTrue(page.prompt.isVisible())
        with patch("qt_expand.installed", return_value=True), patch.object(page.process, "start") as start:
            page.seed.setText("-1")
            page.generate.click()
            start.assert_not_called()
            page.seed.setText("42")
            page.generate.click()
            args = start.call_args.args[1]
            self.assertEqual(args[-5:], ["--device", "cuda", "--prompt=-window, soft light",
                                         "--seed", "42"])
            self.assertTrue(page.cancel.isEnabled())
            self.assertFalse(page.engine.isEnabled())
        page.set_busy(False)
        self.assertTrue(page.engine.isEnabled())
