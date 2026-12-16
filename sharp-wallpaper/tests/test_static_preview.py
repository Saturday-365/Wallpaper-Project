"""用高频条纹检查大图缩小、居中显示以及预览缓存。"""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qt_design import CANVAS
from qt_wallpaper_preview import PhotoCanvas, PreviewArea


class StaticPreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.canvas = PhotoCanvas()
        self.area = PreviewArea()
        self.addCleanup(self.area.close)
        self.area.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)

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

    def show_area(self):
        area = self.area
        area.stack.addWidget(self.canvas)
        area.resize(240, 240)
        area.show()
        return area

    def test_entire_photo_visible_for_landscape_and_portrait(self):
        area = self.show_area()
        for width, height in [(1200, 400), (400, 1200), (60, 20)]:
            with self.subTest(width=width, height=height):
                image = QImage(width, height, QImage.Format.Format_RGB32)
                image.fill(QColor("red"))
                side = min(width, height)
                with QPainter(image) as painter:
                    painter.fillRect((width-side)//2, (height-side)//2, side, side, QColor("green"))
                self.canvas.set_image(image)
                area.set_source_size(image.size())
                self.assertEqual(self.canvas.size(), QSize(240, 80) if width > height else QSize(80, 240))
                self.assertEqual(area.viewport.geometry().center(), area.rect().center())
                rendered = area.grab().toImage()
                for fraction, expected in [(0.1, "red"), (0.5, "green"), (0.9, "red")]:
                    x, y = (fraction, 0.5) if width > height else (0.5, fraction)
                    color = rendered.pixelColor(int(rendered.width()*x), int(rendered.height()*y))
                    self.assertEqual(color, QColor(expected))

    def test_resize_preserves_ratio_and_rounded_corners(self):
        area = self.show_area()
        photo = QImage(1600, 900, QImage.Format.Format_RGB32)
        photo.fill(QColor("red"))
        self.canvas.set_image(photo)
        area.set_source_size(photo.size())
        for width, height, expected in [(320, 240, (320, 180)), (400, 180, (320, 180)),
                                        (320, 180, (320, 180)), (702, 510, (702, 395))]:
            with self.subTest(width=width, height=height):
                area.resize(width, height)
                rendered = area.grab().toImage()
                viewport = area.viewport.geometry()
                self.assertEqual(viewport.size(), QSize(*expected))
                self.assertEqual(rendered.pixelColor(0, 0), area.palette().window().color())
                self.assertIs(area.childAt(viewport.center()), self.canvas)
                if viewport != area.rect():
                    self.assertEqual(rendered.pixelColor(10, 10), QColor(CANVAS))
                    corner = viewport.topLeft() * rendered.devicePixelRatio()
                    self.assertNotEqual(rendered.pixelColor(corner), QColor("red"))
        area.set_source_size(QSize())
        self.assertEqual(area.viewport.geometry(), area.rect())

    def test_screen_framing_moves_only_the_overflow_and_reuses_thumbnail(self):
        self.canvas.resize(100, 100)
        for width, height in [(1200, 400), (400, 1200)]:
            with self.subTest(width=width, height=height):
                photo = QImage(width, height, QImage.Format.Format_RGB32)
                with QPainter(photo) as painter:
                    for i, color in enumerate(("red", "green", "blue")):
                        x, y = (400*i, 0) if width > height else (0, 400*i)
                        painter.fillRect(x, y, 400, 400, QColor(color))
                self.canvas.set_image(photo)
                keys = set()
                for value, color in [(0, "red"), (50, "green"), (100, "blue")]:
                    self.canvas.framing = value
                    frame = self.canvas.grab().toImage()
                    keys.add(self.canvas._scaled_photo().cacheKey())
                    for x, y in [(5, 5), (frame.width()-6, frame.height()-6)]:
                        self.assertEqual(frame.pixelColor(x, y), QColor(color))
                self.assertEqual(len(keys), 1)
