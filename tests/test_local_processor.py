import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import numpy as np
from PIL import Image

from local_processor import Options, Source, date_in_name, discover, load_image, process, repair_image


class LocalProcessorTests(unittest.TestCase):
    def make_image(self, path, color='white'):
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (160, 100), color).save(path)
        return path

    def test_dates_validate_and_do_not_invent_missing_dates(self):
        self.assertEqual(date_in_name('昵称_2026-11-18_123_01.jpg'), '2026-11-18')
        self.assertEqual(date_in_name('昵称_20261118_123.jpg'), '2026-11-18')
        self.assertIsNone(date_in_name('2026-02-30.jpg'))
        self.assertIsNone(date_in_name('123456789012345.jpg'))
        with self.assertRaises(ValueError):
            Options(width=float('nan')).validate()

    def test_repair_changes_mask_only_and_preserves_alpha(self):
        image = Image.new('RGBA', (160, 100), (80, 120, 170, 200))
        options = Options(automatic=False, width=20, height=10, right=2, bottom=2)
        x0, y0, x1, y1 = options.box(image.size)
        for x in range(x0, x1):
            for y in range(y0, y1):
                image.putpixel((x, y), (255, 255, 255, 200))
        result = repair_image(image, options)
        before, after = np.asarray(image), np.asarray(result)
        outside = np.ones((100, 160), dtype=bool)
        outside[y0:y1, x0:x1] = False
        np.testing.assert_array_equal(before[outside], after[outside])
        np.testing.assert_array_equal(before[:, :, 3], after[:, :, 3])
        self.assertLess(after[y0:y1, x0:x1, :3].mean(), 200)
        self.assertEqual(result.size, image.size)

    @staticmethod
    def marked(sides):
        image = Image.new("RGB", (1600, 1600), (40, 80, 120))
        for left in sides:
            for x in range(left + 135, left + 415, 11):
                image.paste("white", (x, 1534, x + 5, 1560))
        return image

    def test_automatic_mask_and_fallback(self):
        from local_processor import repair_details, watermark
        for left in (0, 1120):
            photo = self.marked([left])
            with patch.object(watermark, "local_model", return_value=None):
                repaired, method, box = repair_details(photo, Options())
            self.assertEqual(method, "OpenCV Telea")
            self.assertLessEqual(box[0], left + 135)
            self.assertEqual(repaired.getpixel((left + 135, 1540)), (40, 80, 120))
            self.assertEqual(repaired.getpixel((left + 10, 1510)), photo.getpixel((left + 10, 1510)))
            with patch.object(watermark, "local_model", return_value=Path("test.onnx")), \
                    patch.object(watermark, "model_patch", side_effect=RuntimeError):
                self.assertIn("Telea", repair_details(photo, Options())[1])

    def test_batch_reports_used_method_and_keeps_pixels_outside_mask(self):
        from local_processor import watermark
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = self.marked([1120])
            path = root / "marked.png"
            original.save(path)
            logs = []
            with patch.object(watermark, "local_model", return_value=Path("test.onnx")), \
                    patch.object(watermark, "model_patch", return_value=Image.new("RGB", (480, 208), "red")):
                record = process([path], root / "out", notify=logs.append)["records"][0]
            self.assertEqual(record["repair_method"], "LaMa")
            self.assertTrue(any("LaMa" in line for line in logs))
            with Image.open(root / "out" / record["output"]) as repaired:
                self.assertEqual(repaired.getpixel((1255, 1540)), (255, 0, 0))
                self.assertEqual(repaired.getpixel((1255, 1524)), original.getpixel((1255, 1524)))

    def test_ambiguous_or_missing_preserves_original_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index, sides in enumerate(([], [0, 1120])):
                path = root / f"sample{index}.png"
                self.marked(sides).save(path)
                record = process([path], root / "out", Options())["records"][0]
                self.assertIsNone(record["repair_box"])
                self.assertIn("保留原图", record["repair_method"])
                self.assertEqual((root / "out" / record["output"]).read_bytes(), path.read_bytes())

    def test_folder_repeat_no_overwrite_and_unknown_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.make_image(root / 'in' / '昵称_2026-11-18_123_01.jpg')
            unknown = self.make_image(root / 'in' / 'unknown.png')
            original = source.read_bytes()
            output = root / 'in' / 'results'
            options = Options(repair=False, make_zip=True)
            first = process([root / 'in'], output, options)
            second = process([root / 'in'], output, options)
            self.assertEqual((first['saved'], first['failed']), (2, 0))
            self.assertEqual((second['skipped'], second['total']), (2, 2))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(len(list((output / '2026' / '2026-11-18').glob('*.jpg'))), 1)
            self.assertEqual(len(list((output / '日期未知').glob('*.png'))), 1)
            self.assertTrue(unknown.exists())
            with zipfile.ZipFile(output / first['package']) as archive:
                self.assertEqual(len(archive.namelist()), 3)
                self.assertTrue(any(name.startswith('2026/2026-11-18/') for name in archive.namelist()))

    def test_zip_no_extraction_collision_and_corrupt_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = self.make_image(root / 'test.png')
            package = root / '账号_2026-11-18_01.zip'
            with zipfile.ZipFile(package, 'w') as archive:
                archive.writestr('../../outside.png', image.read_bytes())
                archive.writestr('other/outside.png', image.read_bytes())
                archive.writestr('bad.jpg', b'not an image')
            report = process([package], root / 'out', Options(repair=False))
            self.assertEqual((report['saved'], report['skipped'], report['failed']), (1, 1, 1))
            self.assertEqual(report['records'][0]['date_source'], 'ZIP 文件名日期')
            self.assertFalse((root / 'outside.png').exists())
            self.assertTrue(all(record.get('date') == '2026-11-18' for record in report['records'][:2]))

    def test_same_name_different_contents_and_repair_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = self.make_image(root / 'a' / '2026-11-18.jpg', 'blue')
            second = self.make_image(root / 'b' / first.name, 'red')
            report = process([first, second], root / 'out', Options(automatic=False))
            self.assertEqual(report['saved'], 2)
            self.assertEqual(len(list((root / 'out').rglob('*.png'))), 2)
            with Image.open(root / 'out' / report['records'][0]['output']) as image:
                self.assertEqual(image.size, (160, 100))

    def test_exif_and_animated_image_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exif = Image.Exif()
            exif[306] = '2024:02:29 12:00:00'
            photo = root / 'photo.jpg'
            Image.new('RGB', (20, 30)).save(photo, exif=exif)
            self.assertEqual(load_image(Source(photo))[2:], ('2024-02-29', 'EXIF 拍摄日期'))
            animated = root / 'animated.webp'
            Image.new('RGB', (20, 30), 'red').save(animated, save_all=True,
                append_images=[Image.new('RGB', (20, 30), 'blue')], duration=100, loop=0)
            with self.assertRaisesRegex(ValueError, '动图'):
                load_image(Source(animated))

    def test_stop_keeps_partial_results_and_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_image(root / 'in' / 'a.png')
            self.make_image(root / 'in' / 'b.png')
            stopped = []
            report = process([root / 'in'], root / 'out', Options(repair=False, make_zip=True),
                             should_stop=lambda: bool(stopped), notify=lambda _: stopped.append(True))
            self.assertEqual(report['saved'], 1)
            self.assertTrue(report['stopped'])
            self.assertIsNone(report['package'])
            reports = list((root / 'out').glob('处理清单*.json'))
            self.assertTrue(json.loads(reports[0].read_text(encoding='utf-8'))['stopped'])
            self.assertFalse(list((root / 'out').rglob('*.part')))

    def test_source_inside_output_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.make_image(root / 'image.png')
            with self.assertRaises(ValueError):
                discover([source], root)


if __name__ == '__main__':
    unittest.main()
