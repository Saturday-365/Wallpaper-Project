"""无需模型即可验证两种导出格式的完成时机和时间估算。"""

import base64
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import export_wallpaper as exporter


class ExportProgressTest(unittest.TestCase):
    def setUp(self):
        self.report = self.enterContext(patch.object(exporter, "report"))

    def updates(self):
        return [text.split("\t") for (kind, text), _ in self.report.call_args_list if kind == "PROGRESS"]

    def test_estimate_and_monotonic_updates(self):
        with patch.object(exporter.time, "monotonic", side_effect=[10, 10, 30]), patch.object(exporter, "datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 1, 8, 30)
            progress = exporter.ExportProgress()
            progress.update(0, "读取照片")
            progress.update(25, "估计深度")
            progress.update(25)
            progress.update(20)
        initial, measured = self.updates()
        self.assertIn("正在估算", initial[1])
        self.assertEqual(measured, ["25", "25%　估计深度　预计 08:31:00 完成"])

    def run_export(self, mode, name=None):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        photo = root / "照片.jpg"
        photo.touch()
        def reconstruct(photo, ply, preview, crop, progress, device):
            preview.write_bytes(b"preview")
            (preview.parent / "original.png").write_bytes(b"full image")
            exporter.write_texture(Image.new("RGB", (20, 10)), preview.parent / "texture.js")
            (preview.parent / "index.html").write_bytes((exporter.APP_DIR / "web/index.html").read_bytes())
            manifest = exporter.APP_DIR / "web/project.json"
            (preview.parent / "project.json").write_bytes(manifest.read_bytes())
        with patch.object(exporter, "PORTABLE", False), patch.object(exporter.shutil, "which", return_value="node"), \
                patch.object(exporter, "reconstruct", reconstruct), patch.object(exporter.subprocess, "run") as build:
            build.return_value.returncode = 0
            return exporter.export(photo, root / "exports", mode, name=name)

    def test_custom_title_matches_project_and_output_names(self):
        title = exporter.wallpaper_title(Path("照片.jpg"), "春夜", "山谷")
        self.assertEqual(title, "春夜-山谷")
        folder = self.run_export("folder", title)
        self.assertEqual(folder.name, title)
        self.assertEqual(json.loads((folder / "project.json").read_bytes())["title"], title)
        package = self.run_export("zip", title)
        self.assertEqual(package.name, title + ".zip")
        with zipfile.ZipFile(package) as archive:
            manifest = json.loads(archive.read(title + "/project.json"))
            self.assertEqual(manifest["title"], title)
            properties = manifest["general"]["properties"]
            self.assertEqual(properties["displaymode"]["value"], "parallax")
            self.assertEqual([o["value"] for o in properties["displaymode"]["options"]], ["parallax", "static"])
            smoothing = properties["smoothing"]
            self.assertEqual((smoothing["type"], smoothing["min"], smoothing["value"], smoothing["max"]),
                             ("slider", 0, 60, 100))
            self.assertEqual(smoothing["condition"], "displaymode.value === 'parallax'")
            self.assertEqual([properties[k]["order"] for k in ("displaymode", "parallax", "smoothing")], [0, 1, 2])
            self.assertEqual(archive.read(title + "/original.png"), b"full image")
            self.assertEqual(properties["detail"]["value"], 80)
            self.assertEqual(properties["detail"]["order"], 3)
            self.assertEqual(properties["detail"]["condition"], smoothing["condition"])
            self.assertNotIn("renderer", properties)
            self.assertEqual(properties["fps"]["value"], "30")
            self.assertEqual([o["value"] for o in properties["fps"]["options"]], ["15", "24", "30", "60"])
            framing = properties["framing"]
            self.assertEqual((framing["type"], framing["min"], framing["value"], framing["max"]),
                             ("slider", 0, 50, 100))
            self.assertNotIn("condition", framing)
            self.assertEqual(framing["order"], 4)
            html = archive.read(title + "/index.html")
            self.assertLess(html.index(b'texture.js'), html.index(b'viewer.js'))
            self.assertIn(b'data:image/jpeg;base64,', archive.read(title + "/texture.js"))

    def test_texture_limits_long_edge_without_modifying_original(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "texture.js"
        for size, expected in [((100, 40), (100, 40)), ((50, 5120), (40, 4096))]:
            photo = Image.new("RGB", size, (85, 45, 5))
            exporter.write_texture(photo, path)
            self.assertEqual(photo.size, size)
            url = json.loads(path.read_text("ascii").split("=", 1)[1].strip().rstrip(";"))
            with Image.open(BytesIO(base64.b64decode(url.split(",")[1], validate=True))) as texture:
                self.assertEqual(texture.size, expected)
                self.assertEqual(texture.format, "JPEG")

    def test_suffix_uses_selected_photo_and_validates_combined_length(self):
        photo = Path("江边.傍晚.jpg")
        self.assertEqual(exporter.wallpaper_title(photo, suffix="  "), "江边.傍晚")
        self.assertEqual(exporter.wallpaper_title(photo, suffix=" 系列 "), "江边.傍晚-系列")
        for suffix in ("目录/名字", "结尾.", "山" * 250):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                exporter.wallpaper_title(photo, suffix=suffix)

    def test_reject_invalid_windows_names_before_export(self):
        for name in ("", "  ", "..", "../a", "a\\b", "x:y", "COM1.txt", "名称.", "名称 ", "a\nb"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                exporter.wallpaper_title(Path("照片.jpg"), name)

    def test_folder_and_zip_finish_after_publish(self):
        for mode in ("folder", "zip"):
            with self.subTest(mode=mode):
                self.report.reset_mock()
                output = self.run_export(mode)
                if mode == "folder":
                    self.assertTrue((output / "project.json").is_file())
                else:
                    with zipfile.ZipFile(output) as archive:
                        self.assertEqual(archive.read("照片/preview.jpg"), b"preview")
                values = [int(value) for value, _ in self.updates()]
                self.assertEqual(values, sorted(values))
                self.assertEqual(values[-1], 100)

    def test_publish_failure_never_reports_completion(self):
        with patch.object(exporter, "publish", side_effect=OSError("目标不可写")), self.assertRaises(OSError):
            self.run_export("folder")
        self.assertLess(max(int(value) for value, _ in self.updates()), 100)
