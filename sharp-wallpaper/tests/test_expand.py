"""扩图的几何、原图保护和推理回退，无需网络或模型。"""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from outpaint import frame, layout, place, visible


class ExpandTest(unittest.TestCase):
    def test_single_bright_column_is_not_duplicated(self):
        from export_wallpaper import RUNTIME
        from sdxl_expand import composite
        site = str(RUNTIME / "venv/Lib/site-packages")
        sys.path.append(site)
        self.addCleanup(sys.path.remove, site)
        photo = Image.new("RGB", (100, 100), "gray")
        photo.paste("white", (99, 0, 100, 100))
        generated = Image.new("RGB", (200, 100), "gray")
        result = composite(photo, generated, generated.size, (0, 0))
        self.assertEqual(result.getpixel((99, 50)), (255, 255, 255))
        self.assertEqual(result.getpixel((100, 50)), (128, 128, 128))

    def test_background_guide_preserves_center_and_single_side(self):
        from export_wallpaper import RUNTIME
        from sdxl_expand import background_guide, prepare
        site = str(RUNTIME / "venv/Lib/site-packages")
        sys.path.append(site)
        self.addCleanup(sys.path.remove, site)
        photo = Image.new("RGB", (500, 500), (45, 105, 205))
        rgb, mask = prepare(photo, (1000, 1000), (250, 250))
        guide, strength = background_guide(rgb, mask)
        self.assertLess(strength, 1)
        self.assertEqual(guide.getpixel((0, 0)), (45, 105, 205))
        self.assertEqual(guide.getpixel((512, 512)), (45, 105, 205))
        rgb, mask = prepare(photo, (1000, 500), (500, 0))
        self.assertEqual(background_guide(rgb, mask)[1], 1)

    def test_free_frame_crop_and_large_photo(self):
        photo = Image.new("RGB", (400, 300))
        photo.putpixel((50, 100), (1, 2, 3))
        canvas, origin, scaled = frame(photo.size, (4, 3), 0, 100, (-50, -100))
        part, offset = place(photo, canvas, origin, scaled)
        self.assertEqual(offset, (0, 0))
        self.assertEqual(part.size, (350, 200))
        self.assertEqual(part.getpixel((0, 0)), (1, 2, 3))
        with self.assertRaises(ValueError):
            visible(canvas, (400, 0), scaled)
        canvas, origin, scaled = frame((7000, 8750), (16, 9), 0, 100)
        self.assertLessEqual(canvas[0]*canvas[1], 89_000_000)
        self.assertEqual(canvas[0]*9, canvas[1]*16)
        self.assertEqual(visible(canvas, origin, scaled)[1], scaled)

    def test_color_reaches_outer_corners_and_repair_is_local(self):
        from export_wallpaper import RUNTIME
        from sdxl_expand import match_color
        from expand_repair import repair
        site = str(RUNTIME / "venv/Lib/site-packages")
        sys.path.append(site)
        self.addCleanup(sys.path.remove, site)
        photo = Image.new("RGB", (400, 400), (100, 140, 170))
        generated = Image.new("RGB", (1400, 1400), (115, 145, 162))
        result = match_color(photo, generated, generated.size, (500, 500))
        self.assertEqual(result.getpixel((0, 0)), (100, 140, 170))
        self.assertEqual(result.getpixel((1399, 1399)), (100, 140, 170))
        self.assertEqual(result.getpixel((700, 700)), (115, 145, 162))
        for side, x in (("left", 40), ("right", 320)):
            source = photo.copy()
            source.paste("white", (x, 380, x+6, 386))
            repair(source, side, (140, 120, 200, 172), True)
            self.assertEqual(source.tobytes(), photo.tobytes())

    def test_portrait_and_position(self):
        self.assertEqual(layout((1080, 1920), (16, 9)), ((3424, 1926), (1172, 3)))
        self.assertEqual(layout((800, 1000), (1920, 1080), 0, 2560), ((2560, 1440), (0, 220)))
        self.assertEqual(layout((800, 1000), (16, 9), 100, 2560)[1], (1760, 220))
        self.assertEqual(layout((1000, 800), (9, 16), 100, 2560), ((1440, 2560), (220, 1760)))
        self.assertEqual(layout((3840, 2160), (16, 9), 50, 2560)[0], (3840, 2160))

    def test_limits(self):
        for ratio in [(0, 9), (-1, 2), (1, 9999)]:
            with self.assertRaises(ValueError):
                layout((800, 1000), ratio)

    def test_sdxl_mask_and_original_are_independent_of_generation(self):
        from export_wallpaper import RUNTIME
        from sdxl_expand import prepare, composite
        site = str(RUNTIME / "venv/Lib/site-packages")
        sys.path.append(site)
        self.addCleanup(sys.path.remove, site)
        src = Image.new("RGBA", (137, 232), (80, 55, 19, 125))
        for ratio, pos in [((16, 9), 0), ((16, 9), 50), ((16, 9), 100), ((9, 16), 36)]:
            size, offset = layout(src.size, ratio, pos, 512)
            rgb, mask = prepare(src, size, offset)
            self.assertEqual(mask.size, rgb.size)
            self.assertEqual(mask.getextrema(), (0, 255))
            self.assertEqual((rgb.width % 64, rgb.height % 64), (0, 0))
            generated = Image.new("RGB", rgb.size, (120, 80, 45))
            output = composite(src, generated, size, offset)
            x, y = offset
            self.assertEqual(output.size, size)
            self.assertEqual(output.crop((x, y, x+src.width, y+src.height)).tobytes(), src.tobytes())
            if x:
                self.assertEqual(output.getpixel((x-1, y))[:3], src.getpixel((0, 0))[:3])

    def test_sdxl_bright_seam_stays_outside_original(self):
        from export_wallpaper import RUNTIME
        from sdxl_expand import composite
        site = str(RUNTIME / "venv/Lib/site-packages")
        sys.path.append(site)
        self.addCleanup(sys.path.remove, site)
        src = Image.frombytes("RGB", (32, 48), bytes(range(256))*18)
        generated = Image.new("RGB", (160, 176), "white")
        generated.paste("black", (64, 64, 96, 112))
        result = composite(src, generated, generated.size, (64, 64))
        self.assertEqual(result.crop((64, 64, 96, 112)).tobytes(), src.tobytes())
        # 模拟生成画面沿原片边缘突然变亮。检查四边紧邻像素和远处的生成内容。
        for i in range(src.width):
            self.assertEqual(result.getpixel((64+i, 63)), src.getpixel((i, 0)))
            self.assertEqual(result.getpixel((64+i, 112)), src.getpixel((i, 47)))
        for i in range(src.height):
            self.assertEqual(result.getpixel((63, 64+i)), src.getpixel((0, i)))
            self.assertEqual(result.getpixel((96, 64+i)), src.getpixel((31, i)))
        self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))

    def test_local_installer_resumes_and_rejects_wrong_hash(self):
        import hashlib
        import io
        import tempfile
        from sdxl_setup import receive
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        part = folder / "a.part"
        part.write_bytes(b"abc")
        response = io.BytesIO(b"def")
        response.status = 206
        response.headers = {"Content-Range": "bytes 3-5/6"}
        with patch("sdxl_setup.urlopen", return_value=response) as fetch:
            receive("https://example.org/x", part, 6, hashlib.sha256(b"abcdef").hexdigest(), Mock())
            self.assertEqual(fetch.call_args.args[0].get_header("Range"), "bytes=3-5")
        self.assertEqual(part.read_bytes(), b"abcdef")
        with self.assertRaisesRegex(ValueError, "校验"):
            receive("https://example.org/x", part, 6, "0"*64, Mock())
        self.assertFalse(part.exists())

    def test_sdxl_scan_and_offline_import_reuse_components(self):
        import hashlib
        import tempfile
        from zipfile import ZipFile
        from sdxl_setup import install, installed, snapshot

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "sdxl"
        local = base / "备份"
        local.mkdir()
        weight = local / "model_index.json"
        weight.write_bytes(b"model")
        wheel = local / "demo-1.0-py3-none-any.whl"
        with ZipFile(wheel, "w") as archive:
            archive.writestr("demo-1.0.dist-info/RECORD", "")
            archive.writestr("demo/__init__.py", "")
        model_url = "https://huggingface.co/org/model/resolve/rev/model_index.json"
        wheel_url = "https://files.pythonhosted.org/packages/" + wheel.name
        files = {"model": [(model_url, 5, hashlib.sha256(b"model").hexdigest())],
                 "lib": [(wheel_url, wheel.stat().st_size, hashlib.sha256(wheel.read_bytes()).hexdigest())],
                 "cuda": [("https://download.pytorch.org/whl/cu128/test-0-py3-none-any.whl", 10, "0"*64)]}
        part = root / "cuda/test-0-py3-none-any.whl.part"
        part.parent.mkdir(parents=True)
        part.write_bytes(b"abc")
        with patch("sdxl_setup.FILES", files), patch("sdxl_setup.urlopen") as fetch:
            inventory = snapshot(root, local)
            self.assertEqual([inventory[key]["local"] for key in ("model", "lib")], [1, 1])
            self.assertEqual(inventory["cuda"]["remaining"], 7)
            self.assertEqual(inventory["cuda"]["partial"], 1)
            install("cuda", root, folder=local, offline=True)
            fetch.assert_not_called()
            self.assertTrue(installed("cpu", root))
            self.assertFalse(installed("cuda", root))
            self.assertTrue(weight.is_file())
            self.assertTrue(wheel.is_file())
            self.assertEqual(snapshot(root)["model"]["ready"], 1)

    def test_sdxl_source_preserves_artifact_path(self):
        from sdxl_setup import FILES, source_url
        url = FILES["model"][0][0]
        self.assertEqual(source_url("model", url, "https://mirror.example/snapshots/"),
                         url.replace("https://huggingface.co", "https://mirror.example/snapshots"))
        cuda = FILES["cuda"][0][0]
        self.assertEqual(source_url("cuda", cuda, "https://mirror.example/cu128"),
                         "https://mirror.example/cu128/" + cuda.rsplit("/", 1)[1])
        for base in ("http://mirror.example", "https://user@mirror.example", "https://mirror.example?q=1"):
            with self.assertRaises(ValueError):
                source_url("model", url, base)
