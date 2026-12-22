"""覆盖旧版项目读取及不完整场景，测试不依赖图形设备。"""

import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preview_scene import load_scene


class PreviewTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.camera = dict(width=2560, height=1440, fx=2000, fy=2000, cx=1280, cy=720, nearDepth=1.)
        self.points = bytes(range(40))
        self.scene = ('loadSharpScene(' + json.dumps(self.camera) + ',40,[\n"'
                      + base64.b64encode(self.points).decode() + '"\n]);\n')
        (self.root / "scene.js").write_text(self.scene, encoding="ascii")
        (self.root / "project.json").write_text('{"title":"山谷","type":"web"}', encoding="utf-8")

    def test_folder_manifest_and_archive(self):
        package = self.root / "作品.zip"
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in ("project.json", "scene.js"):
                archive.write(self.root / name, "作品/" + name)
        for path in (self.root, self.root / "project.json", package):
            with self.subTest(path=path):
                scene = load_scene(path)
                self.assertEqual((scene.title, scene.points, scene.strength), ("山谷", self.points, 50))
                self.assertEqual(scene.camera["maxPixels"], 1920 * 1080)
                self.assertEqual(scene.smoothing, 0)
                self.assertEqual(scene.detail, 0)
                self.assertEqual(scene.framing, 50)

    def test_framing_defaults_and_limits(self):
        for value, expected in [(0, 0), (78, 78), (120, 100), (-1, 0), (None, 50)]:
            with self.subTest(value=value):
                project = {"type": "web", "general": {"properties": {"framing": {"value": value}}}}
                (self.root / "project.json").write_text(json.dumps(project), encoding="utf8")
                self.assertEqual(load_scene(self.root).framing, expected)

    def test_smoothing_is_independent_of_motion(self):
        for value, expected in [(60, 60), (0, 0), (135, 100), (-5, 0), (None, 0)]:
            with self.subTest(value=value):
                properties = {"parallax": {"value": 0}, "smoothing": {"value": value}, "detail": {"value": 80}}
                project = {"type": "web", "general": {"properties": properties}}
                (self.root / "project.json").write_text(json.dumps(project), encoding="utf8")
                scene = load_scene(self.root)
                self.assertEqual((scene.strength, scene.smoothing), (0, expected))
                self.assertEqual(scene.detail, 80)

    def test_truncated_scene(self):
        (self.root / "scene.js").write_text(self.scene.splitlines()[0], encoding="ascii")
        with self.assertRaises(ValueError):
            load_scene(self.root)

    def test_old_lama_scene_uses_native_points_without_rewriting_project(self):
        camera = dict(self.camera, backgroundPoints=1, floatingPoints=1)
        marked = bytearray(self.points)
        marked[15] |= 0x80
        added = bytearray(self.points)
        added[35] |= 0x80
        data = base64.b64encode(marked + added + self.points).decode()
        legacy = f'loadSharpScene({json.dumps(camera)},120,[\n"{data}"\n]);\n'
        path = self.root / "scene.js"
        path.write_text(legacy, encoding="ascii")
        scene = load_scene(self.root)
        self.assertEqual(scene.points, self.points * 2)
        self.assertNotIn("backgroundPoints", scene.camera)
        self.assertEqual(path.read_text("ascii"), legacy)

    def test_optional_original_in_folder_and_zip(self):
        self.assertEqual(load_scene(self.root).original, b"")
        (self.root / "original.png").write_bytes(b"full image")
        package = self.root / "作品.zip"
        with zipfile.ZipFile(package, "w") as archive:
            for name in ("project.json", "scene.js", "original.png"):
                archive.write(self.root / name, "山谷/" + name)
        for source in (self.root, package):
            self.assertEqual(load_scene(source).original, b"full image")
