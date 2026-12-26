"""构图几何、提示词及素材导出回归。"""

from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image, ImageColor

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from outpaint import FILL, ORIGINAL, REFERENCE, export_materials, frame, gaps, prompt_text, reference


class ExpandTest(unittest.TestCase):
    def test_limits_and_ratio(self):
        for ratio in [(0, 9), (-1, 2), (1, 99999)]:
            with self.assertRaises(ValueError):
                frame((800, 1000), ratio, 3840, 100)
        canvas, origin, scaled = frame((7000, 8750), (16, 9), 0, 100)
        self.assertLessEqual(canvas[0]*canvas[1], 89_000_000)
        self.assertEqual(canvas[0]*9, canvas[1]*16)
        self.assertEqual(scaled[1], canvas[1])
        self.assertEqual(frame((7000, 8750), (16, 9), 3840, 100)[0], (3840, 2160))

    def test_rotation_and_clipping(self):
        photo = Image.new("RGB", (100, 60), "blue")
        photo.paste("red", (0, 0, 50, 60))
        guide = reference(photo, (200, 200), (50, 70), photo.size, 90)
        self.assertEqual(guide.getpixel((100, 60)), (255, 0, 0))
        self.assertEqual(guide.getpixel((100, 140)), (0, 0, 255))
        self.assertEqual(guide.getpixel((60, 100)), ImageColor.getrgb(FILL))
        cropped = reference(photo, (120, 100), (-50, -10), photo.size, 0)
        self.assertEqual(cropped.getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(cropped.getpixel((50, 50)), ImageColor.getrgb(FILL))

    def test_reference_pixels_follow_zoom_with_same_relative_position(self):
        photo = Image.new("RGB", (120, 80), "red")
        for zoom in (50, 85, 150):
            guide = reference(photo, (400, 200), (140, 60), photo.size, 0, zoom)
            self.assertEqual(guide.size, (zoom*4, zoom*2))
            self.assertEqual(guide.getpixel((zoom*2, zoom)), (255, 0, 0))
            self.assertEqual(guide.getpixel((zoom, zoom)), ImageColor.getrgb(FILL))

    def test_windows_clipboard_formats(self):
        from qt_clipboard import bitmap, unicode_text
        import struct
        text = "神户海边🌊\n逆时针 8.5°"
        self.assertEqual(unicode_text(text).decode("utf-16-le"), "神户海边🌊\r\n逆时针 8.5°\0")
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "参考图.png"
            Image.new("RGB", (15, 21), "red").save(path)
            dib = bitmap(path)
            self.assertEqual(struct.unpack_from("<IiiHH", dib), (40, 15, 21, 1, 24))
            self.assertEqual(dib[40:43], bytes((0, 0, 255)))

    def test_directional_prompts(self):
        args = (12576, 7074), (4046, 740), (4471, 5588)
        prompt = prompt_text(*args, 0, "人像摄影", False, "", {"bottom": "延伸格纹上衣"})
        self.assertIn("编辑图一（构图参考图）", prompt)
        self.assertIn("不能只补左右", prompt)
        self.assertIn("10.46%", prompt)
        self.assertIn("10.55%", prompt)
        self.assertIn("延伸格纹上衣", prompt)
        self.assertLess(prompt.index("下方 —"), prompt.index("左侧 —"))
        self.assertEqual(gaps((200, 100), (50, 0), (100, 100), 0), {"left": .25, "right": .25})
        self.assertEqual(gaps((200, 100), (0, 0), (100, 100), 0), {"right": .5})
        self.assertEqual(gaps((200, 100), (50, -50), (100, 200), 90), {})
        self.assertEqual(len(gaps((200, 100), (0, 0), (200, 100), 15)), 4)
        single = prompt_text(*args, -8.5, "人像摄影", True, "", single=True)
        self.assertNotIn("image 2", single)
        self.assertIn("counterclockwise", single)

    def test_prompt_and_package(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "测试.png"
            Image.new("RGB", (100, 100), "green").save(path)
            text = prompt_text((200, 200), (20, 30), (100, 100), 0, "人像摄影", False, "保留海浪")
            for percent in ("10.00%", "40.00%", "15.00%", "35.00%"):
                self.assertIn(percent, text)
            self.assertIn("保留海浪", text)
            data = dict(source_size=(100, 100), canvas=(200, 200), origin=(20, 30), scaled=(100, 100),
                        angle=0, watermark=None, prompt=text)
            first = export_materials(path, path.parent, data)
            second = export_materials(path, path.parent, data)
            self.assertNotEqual(first, second)
            self.assertEqual({file.name for file in first.iterdir()}, {ORIGINAL, REFERENCE, "扩图提示词.txt", "构图参数.json"})
            data["single"] = True
            single = export_materials(path, path.parent, data)
            self.assertFalse((single / ORIGINAL).exists())
            self.assertTrue((single / REFERENCE).exists())
            with Image.open(first / ORIGINAL) as original, Image.open(path) as source:
                self.assertEqual(original.tobytes(), source.tobytes())

    def test_watermark_repair_stays_local(self):
        from export_wallpaper import RUNTIME
        from expand_repair import repair
        site = str(RUNTIME / "venv/Lib/site-packages")
        sys.path.append(site)
        self.addCleanup(sys.path.remove, site)
        photo = Image.new("RGB", (400, 400), (100, 140, 170))
        for side, x in (("left", 40), ("right", 320)):
            source = photo.copy()
            source.paste("white", (x, 380, x+6, 386))
            repair(source, side, (140, 120, 200, 172), True)
            self.assertEqual(source.tobytes(), photo.tobytes())
