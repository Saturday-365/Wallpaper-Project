"""仅使用临时目录，验证跨版本模型识别和确认后的保护。"""

import base64
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import model_storage as storage
from qt_model_storage import StorageDialog


def sha(content):
    return hashlib.sha256(content).hexdigest()


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runtime = self.base / "runtime"
        self.data = self.base / "用户"
        self.root = self.data / "sdxl/v1"
        self.model = self.root / "model/old.bin"
        self.model.parent.mkdir(parents=True)
        self.model.write_bytes(b"old")
        self.specs, self.external = storage.catalog(self.data, self.runtime)
        self.specs["past"] = storage.Component("历史模型", self.model.parent, {"old.bin": (3, sha(b"old"))},
                                              "旧功能停用", self.root / "install.lock")
        self.enterContext(patch.object(storage, "catalog", return_value=(self.specs, self.external)))

    def scan(self):
        return storage.scan(self.data, self.runtime)

    def clean(self, groups):
        return storage.clean(self.data, self.runtime, groups)

    def test_registered_sdxl_files_and_protected_models(self):
        model = self.specs["sdxl.model"]
        self.assertEqual(sum(row[0] for row in model.files.values()), 6941218469)
        self.assertEqual(len(model.files), 18)
        self.assertEqual(len(self.specs["sdxl.lib"].files), 14)
        self.assertEqual(len(self.specs["sdxl.cuda"].files), 2)
        stamp = self.model.parent / "model_index.installed"
        stamp.write_text(model.files["model_index.json"][1] + " 123")
        self.runtime.mkdir()
        lama = self.runtime / "lama.onnx"
        lama.write_bytes(b"lama")
        sharp = self.data / "models/sharp_2572gikvuh.pt"
        sharp.parent.mkdir()
        sharp.write_bytes(b"sharp")
        groups = {g.key: g for g in self.scan()}
        self.assertEqual(groups["sharp"].state, storage.CORE)
        self.assertEqual(groups["lama"].state, storage.OPTIONAL)
        self.assertEqual(groups["sdxl.model"].state, storage.RETIRED)
        with self.assertRaises(ValueError):
            self.clean([groups["lama"]])
        self.assertEqual(self.clean([groups["past"]]), (3, []))
        self.assertFalse(self.model.exists())
        self.assertTrue(all(p.exists() for p in (sharp, lama, stamp)))

    def test_future_shared_component_and_missing_retirement(self):
        with patch.dict(storage.FEATURES, {"甲": (storage.CORE, {"past"}), "乙": (storage.OPTIONAL, {"past"})}):
            self.assertEqual(self.scan()[0].state, storage.CORE)
            del storage.FEATURES["甲"]
            self.assertEqual(self.scan()[0].state, storage.OPTIONAL)
        self.assertEqual(self.scan()[0].state, storage.RETIRED)
        self.specs["past"] = storage.Component("历史模型", self.model.parent, self.specs["past"].files)
        self.assertEqual(self.scan()[0].state, storage.UNKNOWN)

    def test_changed_after_preview_or_new_reference(self):
        selected = self.scan()
        with patch.dict(storage.FEATURES, {"新功能": (storage.OPTIONAL, {"past"})}):
            with self.assertRaises(ValueError):
                self.clean(selected)
        self.model.write_bytes(b"new")
        with self.assertRaises(ValueError):
            self.clean(selected)
        self.assertEqual(self.model.read_bytes(), b"new")
        self.assertEqual(self.scan()[0].state, storage.UNKNOWN)

    def test_lock_and_hard_link(self):
        selected = self.scan()
        with storage.install_guard(self.root / "install.lock", self.data):
            with self.assertRaises(RuntimeError):
                self.clean(selected)
        os.link(self.model, self.base / "shared")
        self.assertEqual(self.scan()[0].state, storage.UNKNOWN)
        with self.assertRaises(ValueError):
            self.clean(selected)
        self.assertTrue(self.model.exists())

    def test_cancel_scan_and_keep_external_override(self):
        from concurrent.futures import CancelledError
        with self.assertRaises(CancelledError):
            storage.scan(self.data, self.runtime, lambda: True)
        self.external[self.model] = "sharp"
        self.assertEqual(self.scan()[0].state, storage.CORE)

    def test_complete_and_incomplete_downloads(self):
        complete = self.model.with_name("old.bin.part")
        complete.write_bytes(b"old")
        interrupted = self.model.with_suffix(".importing")
        interrupted.write_bytes(b"o")
        selected = [g for g in self.scan() if g.state == storage.RETIRED]
        self.assertEqual(self.clean(selected), (6, []))
        self.assertTrue(interrupted.exists())

    def test_failed_delete_keeps_retry_information(self):
        stamp = self.model.with_suffix(".installed")
        stamp.write_text(sha(b"old"))
        selected = self.scan()
        with patch.object(Path, "unlink", side_effect=PermissionError("文件正在使用")):
            removed, errors = self.clean(selected)
        self.assertEqual(removed, 0)
        self.assertEqual(len(errors), 1)
        self.assertTrue(stamp.exists())

    def test_unregistered_partial_and_collision(self):
        self.model.with_suffix(".bin.part").write_bytes(b"ol")
        self.model.with_name("我的文件").write_bytes(b"user")
        self.specs["second"] = self.specs["past"]
        self.assertTrue(all(g.state == storage.UNKNOWN for g in self.scan()))
        del self.specs["second"]
        self.clean([g for g in self.scan() if g.state == storage.RETIRED])
        self.assertEqual(len(list(self.model.parent.iterdir())), 2)

    def test_record_must_match_and_unknown_files_survive(self):
        lib = self.root / "lib"
        record = lib / "example.dist-info/RECORD"
        record.parent.mkdir(parents=True)
        module = lib / "module.py"
        module.write_bytes(b"123")
        other = lib / "私有数据"
        other.write_bytes(b"123")
        encoded = base64.urlsafe_b64encode(hashlib.sha256(b"123").digest()).decode().rstrip("=")
        raw = f"module.py,sha256={encoded},3\n".encode()
        self.specs["lib"] = storage.Component("运行库", lib, {"example.whl":
            (5, sha(b"wheel"), "example.dist-info/RECORD", sha(raw))}, "停用", wheels=True)
        record.write_bytes(raw.replace(b"module.py", other.name.encode()))
        self.assertFalse(any(g.key == "lib" for g in self.scan()))
        record.write_bytes(raw)
        selected = [g for g in self.scan() if g.key == "lib"]
        self.assertEqual(self.clean(selected), (3 + len(raw), []))
        self.assertTrue(other.exists())
        self.assertTrue(self.model.exists())

    def test_dialog_cancel_and_confirm(self):
        app = QApplication.instance() or QApplication([])
        dialog = StorageDialog(None, self.data, self.runtime)
        self.addCleanup(dialog.close)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dialog.show()

        def wait():
            deadline = time.monotonic() + 10
            while dialog.worker and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.005)
            self.assertIsNone(dialog.worker)

        wait()
        self.assertFalse(dialog.remove.isEnabled())
        row = dialog.rows[0][0]
        self.assertEqual(row.child(0).text(3), str(self.model))
        row.setCheckState(0, Qt.CheckState.Checked)
        self.assertTrue(dialog.remove.isEnabled())
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Cancel):
            dialog.remove.click()
        self.assertTrue(self.model.exists())
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
            dialog.remove.click()
            wait()
        self.assertFalse(self.model.exists())
        self.assertFalse(dialog.remove.isEnabled())
