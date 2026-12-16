"""验证构建脚本只删除旧版工作台安装包和便携包。"""

from pathlib import Path
import runpy
import sys
import tempfile
import unittest

app = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(app))
cleanup = runpy.run_path(str(app / "build-qt-release.py"))["remove_old_packages"]


class ReleaseCleanupTest(unittest.TestCase):
    def test_keeps_current_newer_backups_and_user_files(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old = ["SharpWallpaper-Qt-1.9.9-Windows-x64-Lite.zip", "SharpWallpaper-Qt-1.6.0-Windows-x64-Setup.exe"]
        keep = ["SharpWallpaper-Qt-1.10.0-Windows-x64-Lite.zip", "SharpWallpaper-Qt-2.0.0-Windows-x64-Setup.exe",
                "SharpWallpaper-Qt-1.0.0-Windows-x64-Lite.zip.bak", "作品.zip", "settings.ini", "sharp.pt"]
        for name in old + keep:
            (root / name).touch()
        nested = root / "备份"
        nested.mkdir()
        (nested / old[0]).touch()
        cleanup(root, "1.10.0")
        self.assertEqual({p.name for p in root.iterdir() if p.is_file()}, set(keep))
        self.assertTrue((nested / old[0]).exists())
