"""用独立进程模拟重启，避免同进程的 QSettings 缓存掩盖写入失败。"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "win32", "工作台依赖 Windows")
class SuffixSettingsTest(unittest.TestCase):
    def test_restart_without_export(self):
        app_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, LOCALAPPDATA=directory)
            for expected, value in [("", "收藏"), ("收藏", "山河 2026"), ("山河 2026", ""), ("", "")]:
                with self.subTest(expected=expected, value=value):
                    subprocess.run(
                        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                         "--session", expected, value],
                        cwd=app_dir, env=env, check=True, timeout=30,
                    )


if __name__ == "__main__":
    if sys.argv[1:2] != ["--session"]:
        unittest.main()

    expected, value = sys.argv[2:]
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from unittest.mock import patch
    from qt_prototype import QApplication, ModelPage, Studio

    app = QApplication([])
    with patch.object(ModelPage, "start"):
        window = Studio()
    try:
        assert window.suffix.text() == expected, (window.suffix.text(), expected)
        if expected:
            # 即使正在编辑的壁纸名称为空，也要保存新后缀或清空操作。
            window.photo = Path("庭院.jpg")
            window.name.setText(window.photo.stem)
            assert window.title_preview.toolTip() == f"庭院-{expected}"
            window.name.clear()
        window.suffix.setText(value)
    finally:
        window.close()
        app.processEvents()
