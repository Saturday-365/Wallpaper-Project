"""批量制作的界面、流程与恢复验证。所有输出均在临时目录。"""

from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import Qt, QEventLoop, QTimer, QProcess
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import batch_worker
from batch_queue import BatchQueue, without_weibo_code
import qt_prototype as studio
from qt_workspace_pages import ModelDownload


def wait_for(condition, timeout=12):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("等待批量队列响应超时")
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()


class BatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(studio, "USER_DATA", self.root))
        self.enterContext(patch.object(ModelDownload, "start"))
        self.w = studio.Studio()
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.show()
        self.addCleanup(self.close)
        self.b = self.w.batch
        self.q = self.b.queue
        self.w.tabs.setCurrentWidget(self.b)
        self.b.controls["folder"].setText(str(self.root / "out"))
        self.images = self.root / "照片"
        self.images.mkdir()
        self.photos = [self.images / p for p in ("a.jpg", "b.png", "子目录/a.jpg")]
        for p in self.photos:
            p.parent.mkdir(exist_ok=True)
            Image.new("RGB", (320, 480), "teal").save(p)
        self.w.models.model = self.root / "mock.pt"
        self.w.models.model.touch()
        self.app.processEvents()

    def close(self):
        if self.q.running:
            self.q.control("stop")
            wait_for(lambda: not self.q.running)
        self.w.close()
        self.app.processEvents()

    def populate(self):
        self.b.add([str(self.images), str(self.photos[0])])
        wait_for(lambda: not self.q.imports)
        self.assertEqual([t.name for t in self.q.tasks], ["a", "b", "a (2)"])

    def test_naming_order_enter_and_validation(self):
        self.populate()
        b, q = self.b, self.q
        b.controls["naming"].setCurrentIndex(b.controls["naming"].findData("number"))
        b.controls["start"].setValue(8)
        b.controls["prefix"].setText("夏日")
        b.controls["suffix"].setText("-A")
        b.apply.click()
        self.assertEqual([t.name for t in q.tasks], ["夏日 008-A", "夏日 009-A", "夏日 010-A"])
        b.down.click()
        self.assertEqual(q.tasks[1].path, str(self.photos[0]))
        b.up.click()
        self.assertEqual(q.tasks[0].path, str(self.photos[0]))
        for name in ("", "CON", "a/b", "夏日 009-a"):
            with self.assertRaises(ValueError):
                q.rename(q.tasks[0], name)
        b.controls["naming"].setCurrentIndex(b.controls["naming"].findData("manual"))
        b.rename.click()
        editor = b.table.findChild(QLineEdit)
        editor.setText("山川")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        wait_for(lambda: b.current == q.tasks[1])
        self.assertEqual(q.tasks[0].name, "山川")
        self.assertEqual(b.files.selected, q.tasks[1])
        self.assertEqual(b.filename.name, "b.png")
        wait_for(lambda: b.selected_pix is not None)
        self.assertTrue(any(f.isVisible() for f in b.table.findChildren(QLineEdit)))

    def test_weibo_code_and_suffix_follow_manual_edits(self):
        b, q = self.b, self.q
        self.w.suffix.setText("收藏")
        q.append([str(self.images / f"赵今麦angel_2026-04-18_5289108512442191_0{i}.jpg") for i in (1, 2)])
        first, second = q.tasks
        self.assertEqual(first.name, "赵今麦angel_2026-04-18-收藏")
        self.assertEqual(second.name, first.name + " (2)")
        b.controls["remove_text"].setText("angel")
        self.assertIn("赵今麦_2026-04-18-收藏", b.example.toolTip())
        b.apply.click()
        self.assertEqual(first.name, "赵今麦_2026-04-18-收藏")
        q.rename(second, "手动精简")
        b.controls["fixed"].setText("春日")
        self.assertEqual(second.name, "手动精简-春日")
        self.assertEqual(first.name, "赵今麦_2026-04-18-春日")
        self.assertEqual(self.w.suffix.text(), "收藏")
        self.w.suffix.setText("壁纸")
        self.assertEqual(second.name, "手动精简-春日")
        first.state = "done"
        b.inherit.click()
        self.assertEqual(second.name, "手动精简-壁纸")
        self.assertEqual(first.name, "赵今麦_2026-04-18-春日")
        b.controls["fixed"].clear()
        self.assertEqual(second.name, "手动精简")
        b.controls["fixed"].setText("不可/用")
        b.validate_suffix()
        self.assertEqual(second.name, "手动精简")
        self.assertEqual(b.controls["fixed"].text(), "")

    def test_only_remove_weibo_code_and_keep_description(self):
        code = "_4797357268406709_05"
        for stem in ("赵今麦_2022-07-31", "赵今麦angel_2022-07-31_海边", "小_林", "无日期的照片"):
            self.assertEqual(without_weibo_code(stem + code), stem)
            self.assertEqual(without_weibo_code(stem + code + "-无水印 (2)"), stem + "-无水印 (2)")
        for stem in ("1797961694508_d", "无日期_12345_01", "人名_2023-02-28_001",
                     "小李_20240101999", "2026-04-01_1234", "姓名_2026-04-01_海边_精修",
                     "姓名_4797357268406709", "姓名" + code + "_说明", code):
            self.assertEqual(without_weibo_code(stem), stem)
        self.w.suffix.setText("收藏")
        self.q.append([str(self.images / "赵今麦_2022-07-31_4797357268406709_05.jpg")])
        self.assertEqual(self.q.tasks[0].name, "赵今麦_2022-07-31-收藏")

    def test_same_day_only_numbers_actual_collisions(self):
        q = self.q
        q.options.update(naming="manual", fixed="收藏")
        q.append([str(self.images / f"小林_2026-01-01_4797357268406709_{i:02}.jpg") for i in range(1, 4)])
        for task in q.tasks:
            q.rename(task, "小林_2026-01-01")
        self.assertEqual([t.name for t in q.tasks], ["小林_2026-01-01-收藏",
                         "小林_2026-01-01-收藏 (2)", "小林_2026-01-01-收藏 (3)"])

    def test_enter_deletes_tail_and_retains_suffix_after_reload(self):
        b, q = self.b, self.q
        mode = b.controls["naming"]
        mode.setCurrentIndex(mode.findData("manual"))
        b.controls["fixed"].setText("壁纸")
        q.append([str(self.images / "姜珮瑶_2026-09-21_5345657550537670_02.jpg"), str(self.photos[0])])
        b.rename.click()
        editor = b.table.findChild(QLineEdit)
        self.app.processEvents()
        self.assertEqual(editor.selectedText(), "_5345657550537670_02")
        QTest.keyClick(editor, Qt.Key.Key_Backspace)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        wait_for(lambda: b.current is q.tasks[1])
        self.assertEqual(q.tasks[0].name, "姜珮瑶_2026-09-21-壁纸")
        q.shutdown()
        restored = BatchQueue(self.w, self.root, {})
        self.addCleanup(restored.shutdown)
        self.assertEqual(restored.options["fixed"], "壁纸")
        self.assertFalse(restored.options["follow_suffix"])
        restored.options["fixed"] = "收藏"
        restored.apply_names(suffix_only=True)
        self.assertEqual(restored.tasks[0].name, "姜珮瑶_2026-09-21-收藏")

    def test_failure_filter_retry_skip_and_clear(self):
        self.populate()
        b, q = self.b, self.q
        q.skip(q.tasks[0])
        q.tasks[1].state = q.tasks[2].state = "failed"
        q.touch()
        b.failures.click()
        self.assertTrue(b.rows[q.tasks[0]].isHidden())
        with patch.object(b, "begin") as begin:
            b.retry_all.click()
            begin.assert_called_once()
        self.assertEqual([t.state for t in q.tasks], ["skipped", "wait", "wait"])
        b.table.setCurrentItem(b.rows[q.tasks[1]])
        b.remove.click()
        self.assertEqual(len(q.tasks), 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            b.clear_all.click()
        self.assertFalse(q.tasks)
        self.assertIsNone(b.current)
        self.assertTrue(all(p.exists() for p in self.photos))

    def test_replaced_file_refreshes_current_preview_on_retry(self):
        missing = self.images / "补回.png"
        self.q.append([str(missing)])
        task = self.q.tasks[0]
        task.state = "failed"
        self.q.touch()
        wait_for(lambda: self.b.details.text() == "读取失败")
        missing.write_bytes(self.photos[1].read_bytes())
        with patch.object(self.b, "begin") as begin:
            self.b.retry_all.click()
            begin.assert_called_once()
        wait_for(lambda: self.b.selected_pix and not self.b.selected_pix.isNull())
        self.assertIn("320 × 480", self.b.details.text())

    def test_interrupted_queue_and_rename_recovery(self):
        self.populate()
        q = self.q
        q.options.update(quality="4k", save_copy=True)
        one, two, three = q.tasks
        one.state = "done"
        two.state = "generate"
        two.percent = 60
        staged = self.root / "stage"
        staged.mkdir()
        three.state = "publish"
        three.pending = str(self.root / "saved")
        three.identity = staged.stat().st_ino
        self.assertTrue(q.save())
        staged.rename(three.pending)
        q.shutdown()
        restored = BatchQueue(self.w, self.root, {})
        self.addCleanup(restored.shutdown)
        self.assertEqual([t.state for t in restored.tasks], ["done", "wait", "done"])
        self.assertEqual(restored.tasks[1].percent, 0)
        self.assertEqual(restored.tasks[2].output, three.pending)
        self.assertEqual(restored.options["quality"], "4k")
        self.assertTrue(restored.options["save_copy"])
        self.assertFalse(restored.running)

    def test_reopen_after_process_exits_without_shutdown(self):
        directory = self.root / "crash"
        script = """
import os, sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from batch_queue import BatchQueue
app = QCoreApplication([])
q = BatchQueue(app, Path(sys.argv[1]), dict(prefix='夏天'))
q.append(sys.argv[2:])
q.tasks[0].state = 'done'
q.tasks[1].state = 'generate'
q.rename(q.tasks[2], '明天')
assert q.save()
os._exit(0)
"""
        subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script, str(directory),
                        *map(str, self.photos)], cwd=Path(studio.__file__).parent, check=True, timeout=15)
        restored = BatchQueue(self.w, directory, {})
        self.addCleanup(restored.shutdown)
        self.assertFalse(restored.issue)
        self.assertEqual([t.state for t in restored.tasks], ["done", "wait", "wait"])
        self.assertEqual(restored.tasks[-1].name, "明天")
        self.assertEqual(restored.options["prefix"], "夏天")

    def test_concurrent_windows_and_unreadable_journal(self):
        self.populate()
        q = self.q
        self.assertTrue(q.save())
        another = BatchQueue(self.w, self.root, {})
        self.assertTrue(another.issue)
        self.assertFalse(another.save())
        another.shutdown()
        q.shutdown()
        q.file.write_text("broken", encoding="utf8")
        bad = BatchQueue(self.w, self.root, {})
        self.assertTrue(bad.issue)
        bad.shutdown()
        self.assertEqual(q.file.read_text(encoding="utf8"), "broken")

    def test_mark_ambiguity_and_keep_original(self):
        self.populate()
        q = self.q
        q.options["ambiguity"] = "mark"
        q.active = t = q.tasks[0]
        t.state = "detect"
        with patch.object(q, "send") as send:
            q.gate = dict(stage="review", reason="两侧均有候选")
            q.at_gate()
            send.assert_called_once_with("mark")
            self.assertEqual(t.state, "review")
            self.assertFalse(q.paused)
        q.active = None
        q.resolve(t, "original")
        self.assertEqual(t.state, "wait")
        job = dict(q.options, path=t.path, name=t.name, reserved=[], choice=t.choice)
        with patch.object(batch_worker, "gate", return_value="go"), patch.object(batch_worker, "report"), \
                patch.object(batch_worker, "export") as export, \
                patch.object(batch_worker, "inspect_photo", return_value={"left": (1,), "right": (2,)}), \
                patch.object(batch_worker.repair, "render_photo") as repair:
            batch_worker.process(job)
            repair.assert_not_called()
            self.assertEqual(export.call_args.args[0], self.photos[0])

    def test_actual_worker_pause_append_and_safe_stop(self):
        self.populate()
        q, b, w = self.q, self.b, self.w
        wait_for(lambda: not b.files.pool.activeThreadCount())
        self.photos[0].unlink()
        original = self.photos[1].read_bytes()
        q.changed.connect(lambda: q.control("pause") if q.active is q.tasks[1] and not
                          q.request and not q.paused and q.active.state == "detect" and not q.gate else None)
        b.start.click()
        w.tabs.setCurrentWidget(w.guide)
        wait_for(lambda: q.paused)
        self.assertIs(w.tabs.currentWidget(), w.guide)
        self.assertEqual(q.gate["stage"], "generate")
        self.assertEqual(q.tasks[0].state, "failed")
        self.assertEqual(q.gate["method"], "未检出水印")
        self.assertIn("a.jpg", q.tasks[0].log[-1])
        q.rename(q.tasks[2], "第三张")
        new = self.images / "更多.png"
        new.write_bytes(original)
        b.add([str(new)])
        wait_for(lambda: len(q.tasks) == 4)
        w.export()
        self.assertIn("批量", w.status.text())
        w.watermark.run("preview")
        self.assertIn("批量", w.watermark.status.text())
        q.control("stop")
        wait_for(lambda: not q.running)
        self.assertEqual([t.state for t in q.tasks], ["failed", "wait", "wait", "wait"])
        self.assertEqual(self.photos[1].read_bytes(), original)
        self.assertFalse(list((self.root / "out").iterdir()))
        self.assertEqual(q.process.state(), QProcess.ProcessState.NotRunning)

    def test_pause_resume_at_same_checkpoint_and_ambiguity(self):
        self.populate()
        q = self.q
        q.running = True
        q.active = t = q.tasks[0]
        t.state = "detect"
        q.options["ambiguity"] = "pause"
        with patch.object(q, "send") as send:
            q.gate = dict(stage="review", reason="两侧均有候选")
            q.at_gate()
            self.assertTrue(q.paused)
            q.resolve(t, "left")
            send.assert_called_once_with("left")
            t.state = "repair"
            q.control("pause")
            q.gate = dict(stage="generate", method="LaMa", name=t.name)
            q.at_gate()
            self.assertTrue(q.paused)
            self.assertEqual(t.state, "repair")
            q.control("resume")
            self.assertEqual(t.state, "generate")
            send.assert_called_with("go")
            q.skip(t)
            q.gate = dict(stage="export")
            q.at_gate()
            send.assert_called_with("skip")
        q.active = None
        q.end()

    def test_worker_uses_original_and_reserves_existing_name(self):
        photo = self.photos[0]
        original = photo.read_bytes()
        self.q.append([str(photo)])
        dest = Path(self.q.options["folder"])
        (dest / "a").mkdir(parents=True)
        job = dict(self.q.options, path=str(photo), name="a", reserved=["A (2)"])
        with patch.object(batch_worker, "gate", return_value="go"), patch.object(batch_worker, "report"), \
                patch.object(batch_worker, "export", return_value=dest/"a (3)") as export, \
                patch.object(batch_worker.repair, "render_photo") as repair:
            batch_worker.process(job)
            repair.assert_not_called()
            self.assertEqual(export.call_args.args[0], photo)
            self.assertEqual(export.call_args.kwargs["name"], "a (3)")
            self.assertEqual(photo.read_bytes(), original)

    def test_temporary_repair_and_extra_copy(self):
        photo = self.photos[0]
        dest = Path(self.q.options["folder"])
        job = dict(self.q.options, path=str(photo), name="夏日", reserved=[], save_copy=True)
        def render(source, preview, *args):
            Image.open(source).save(preview)
            return "OpenCV Telea"
        with patch.object(batch_worker, "gate", return_value="go"), patch.object(batch_worker, "report"), \
                patch.object(batch_worker, "export", return_value=dest/"夏日") as export, \
                patch.object(batch_worker, "inspect_photo", return_value={"right": (2, 3, 40, 50)}), \
                patch.object(batch_worker.repair, "render_photo", render):
            batch_worker.process(job)
            self.assertFalse(export.call_args.args[0].exists())
            with Image.open(dest/"修补照片/夏日-无水印.png") as saved:
                self.assertEqual(saved.size, (320, 480))

    def test_window_sizes_and_shortcuts(self):
        self.populate()
        self.b.controls["naming"].setCurrentIndex(self.b.controls["naming"].findData("number"))
        self.app.processEvents()
        self.w.set_theme("dark")
        self.assertIs(self.w.tabs.widget(1), self.b)
        self.assertEqual(self.w.tabs.count(), 7)
        for size in ((760, 540), (780, 580), (1160, 780)):
            self.w.resize(*size)
            self.app.processEvents()
            self.assertTrue(self.w.rail.nav.rect().contains(self.w.rail.nav.tabRect(6)))
            self.assertLessEqual(self.b.details.geometry().right(), self.b.details.parentWidget().width())
            self.assertGreater(self.b.table.columnWidth(2), 55)
            for key in ("start", "digits"):
                field = self.b.controls[key]
                self.assertGreater(field.lineEdit().width(), 20)
