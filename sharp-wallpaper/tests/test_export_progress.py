"""无需模型即可验证两种导出格式的完成时机和时间估算。"""

from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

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

    def run_export(self, mode):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        photo = root / "照片.jpg"
        photo.touch()
        def reconstruct(photo, ply, preview, crop, progress):
            preview.write_bytes(b"preview")
            (preview.parent / "project.json").write_text("{}", encoding="utf-8")
        with patch.object(exporter, "PORTABLE", False), patch.object(exporter.shutil, "which", return_value="node"), \
                patch.object(exporter, "reconstruct", reconstruct), patch.object(exporter.subprocess, "run") as build:
            build.return_value.returncode = 0
            return exporter.export(photo, root / "exports", mode)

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
