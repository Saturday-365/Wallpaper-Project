"""用高频条纹检查大图缩小、居中显示以及预览缓存。"""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qt_wallpaper_preview import PhotoCanvas


class StaticPreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.canvas = PhotoCanvas()
        self.addCleanup(self.canvas.close)

    def test_stripes_are_averaged_at_preview_size(self):
        # 每四列一半黑、一半白，直接取中心两列会得到全白。
        image = QImage(1536, 768, QImage.Format.Format_RGB32)
        image.fill(QColor("black"))
        with QPainter(image) as painter:
            for x in range(1, image.width(), 4):
                painter.fillRect(x, 0, 2, image.height(), QColor("white"))
        self.canvas.set_image(image)
        self.canvas.resize(96, 48)
        with patch.object(self.canvas, "devicePixelRatioF", return_value=1.0):
            photo = self.canvas._scaled_photo()
            self.assertEqual(photo.size(), self.canvas.size())
            for x in range(photo.width()):
                self.assertAlmostEqual(photo.pixelColor(x, 10).red(), 128, delta=1)

    def test_cache_tracks_physical_size_and_photo(self):
        image = QImage(800, 400, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        self.canvas.set_image(image)
        self.canvas.resize(160, 80)
        with patch.object(self.canvas, "devicePixelRatioF", return_value=1.25):
            first = self.canvas._scaled_photo()
            self.assertEqual(first.width(), 200)
            self.assertEqual(first.cacheKey(), self.canvas._scaled_photo().cacheKey())
            self.canvas.resize(144, 72)
            self.assertEqual(self.canvas._scaled_photo().width(), 180)
        with patch.object(self.canvas, "devicePixelRatioF", return_value=2.0):
            self.assertEqual(self.canvas._scaled_photo().width(), 288)
            new = image.copy()
            new.fill(QColor("blue"))
            self.canvas.set_image(new)
            self.assertEqual(self.canvas._scaled_photo().pixelColor(0, 0), QColor("blue"))
            self.canvas.set_image(QImage())
            self.assertTrue(self.canvas._preview.isNull())

    def test_cover_is_centered_for_landscape_and_portrait(self):
        self.canvas.resize(80, 80)
        for width, height in [(1200, 400), (400, 1200), (60, 20)]:
            with self.subTest(width=width, height=height):
                image = QImage(width, height, QImage.Format.Format_RGB32)
                image.fill(QColor("red"))
                side = min(width, height)
                with QPainter(image) as painter:
                    painter.fillRect((width-side)//2, (height-side)//2, side, side, QColor("green"))
                self.canvas.set_image(image)
                rendered = self.canvas.grab().toImage()
                for x, y in [(0.1, 0.1), (0.5, 0.5), (0.9, 0.9)]:
                    color = rendered.pixelColor(int(rendered.width()*x), int(rendered.height()*y))
                    self.assertEqual(color, QColor("green"))
