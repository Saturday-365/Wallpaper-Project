"""用前后两个高斯验证侧移时原图纹理的可见性。"""

from pathlib import Path
import struct
import sys
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from preview_scene import Scene
from qt_wallpaper_preview import SceneCanvas


def overlap_scene():
    camera = dict(width=256, height=128, fx=480, fy=480, cx=128, cy=64,
                  nearDepth=1., maxPixels=256 * 128)

    def point(y, z, sigma):
        return struct.pack("<9f4B", 0., y, z, sigma**2, 0., 0., sigma**2, 0., 1e-8,
                           120, 120, 120, 255)

    # 近点位于原图上半部。侧移后近点移动约 13 像素，远处背景只移动约 3 像素。
    points = point(0., 4., 1.) + point(-.05, 1., .005)
    return Scene("遮挡测试", camera, 100, points, smoothing=60, detail=80)


class TextureDepthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        canvas = SceneCanvas()
        self.addCleanup(canvas.close)
        canvas.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        canvas.resize(256, 128)
        canvas.show()
        self.app.processEvents()
        if not canvas.isValid() or canvas.context().format().version() < (3, 3):
            self.skipTest("需要 OpenGL 3.3")
        self.assertTrue(canvas.ready, canvas.program.log())
        self.canvas = canvas
        self.texture = QImage(256, 128, QImage.Format.Format_RGB32)
        self.texture.fill(QColor(160, 160, 160))

    def test_light_motion_reuses_depth_and_keeps_luminance(self):
        canvas = self.canvas
        canvas.set_scene(overlap_scene(), self.texture)
        canvas.lightweight = True
        canvas.detail = 0
        center = canvas.grabFramebuffer()
        depth = canvas.reference.texture()
        for x in (-1., -.01, .01, 1., 0.):
            canvas.mouse = (x, x/2)
            image = canvas.grabFramebuffer()
            self.assertEqual(canvas.reference.texture(), depth)
            self.assertEqual(image, center)
            self.assertAlmostEqual(image.pixelColor(image.rect().center()).red(), 160, delta=1)
        self.assertEqual(canvas.gl.glGetError(), 0)
        canvas.lightweight = False
        self.assertNotEqual(canvas.grabFramebuffer(), center)

    def test_occluded_background_does_not_receive_foreground_texture(self):
        canvas = self.canvas
        canvas.set_scene(overlap_scene(), self.texture)
        canvas.mouse = (1., 0.)

        def sample():
            image = canvas.grabFramebuffer()
            self.assertEqual(canvas.gl.glGetError(), 0)
            # 上方采样点对应原图中近点的位置，镜像位置是无遮挡的对照。
            return tuple(image.pixelColor(round(image.width()*125/256), round(image.height()*y/128)).red()
                         for y in (39, 88))

        shifted = sample()
        self.assertIsNotNone(canvas.reference)
        canvas.mouse = (0., 0.)
        self.assertGreater(sample()[0], shifted[0] + 10)
        canvas.mouse = (1., 0.)
        canvas.detail = 0
        baseline = sample()
        self.assertIsNone(canvas.reference)
        self.assertAlmostEqual(shifted[0], baseline[0], delta=2)
        self.assertGreater(shifted[1], baseline[1] + 10)
        canvas.detail = 80
        self.assertEqual(sample(), shifted)
        canvas.set_scene(overlap_scene())
        canvas.mouse = (1., 0.)
        self.assertEqual(sample(), baseline)
        self.assertIsNone(canvas.reference)

    def test_generated_layer_only_fills_the_exposed_side(self):
        canvas = self.canvas
        dpr = canvas.devicePixelRatioF()
        canvas.resize(round(256 / dpr), round(128 / dpr))
        scene = overlap_scene()
        self.texture.fill(QColor(120, 120, 120))
        # 亮色补片在近点正后方，平移时应只在它露出的位置出现。
        patch = struct.pack("<9f4B", 0., -.2, 4., .001, 0., 0., .001, 0., -1., 245, 245, 245, 255)
        scene.points = scene.points[:40] + patch + scene.points[40:]
        canvas.set_scene(scene, self.texture)
        center = canvas.grabFramebuffer()
        self.assertAlmostEqual(center.pixelColor(128, 39).red(), 120, delta=3)
        canvas.mouse = (1., 0.)
        moved = canvas.grabFramebuffer()
        self.assertGreater(moved.pixelColor(125, 39).red(), 190)
        self.assertLess(moved.pixelColor(115, 39).red(), 130)
        canvas.detail = 0
        self.assertLess(canvas.grabFramebuffer().pixelColor(125, 39).red(), 130)
        canvas.detail = 80
        canvas.mouse = (0., 0.)
        self.assertEqual(canvas.grabFramebuffer(), center)
        self.assertEqual(canvas.gl.glGetError(), 0)

    def test_moving_translucent_outliers_over_flat_background(self):
        # 用深浅两种悬浮点验证对称性。实体轮廓、同深度细节和中心视角不应被淡化。
        canvas = self.canvas
        dpr = canvas.devicePixelRatioF()
        canvas.resize(round(256 / dpr), round(128 / dpr))

        def sample(color, opacity, background=4., x=1.):
            scene = overlap_scene()
            scene.points = b"".join(
                struct.pack("<9f4B", 0., 0., z, sigma**2, 0., 0., sigma**2, 0., 1e-8,
                            value, value, value, alpha)
                for z, sigma, value, alpha in [(background, 2., 160, 255), (1., .006, color, opacity)])
            canvas.set_scene(scene, self.texture)
            canvas.mouse = (x, 0.)
            readings = []
            for canvas.smoothing in (0, 60, 0):
                frame = canvas.grabFramebuffer()
                readings.append(frame.pixelColor(round(128 - x * 13), 64).red())
            self.assertEqual(readings[0], readings[-1])
            self.assertEqual(canvas.gl.glGetError(), 0)
            return readings[:2]

        for color in (10, 250):
            old, new = sample(color, 95)
            self.assertLess(abs(new - 160), abs(old - 160) * .5)
            for kwargs in [dict(opacity=255), dict(opacity=95, background=1.), dict(opacity=95, x=0.)]:
                a, b = sample(color, **kwargs)
                self.assertAlmostEqual(a, b, delta=2)

    def test_mixed_depth_fades_gradually_and_returns_to_center(self):
        canvas = self.canvas

        def sweep(background_z):
            # 两张同色表面，改变背后那层的距离来隔离深度变化的影响。
            scene = overlap_scene()
            scene.points = b"".join(
                struct.pack("<9f4B", 0., 0., z, 1., 0., 0., 1., 0., 1e-8,
                            120, 120, 120, alpha)
                for z, alpha in [(background_z, 255), (1., 240)])
            scene.detail = 100
            canvas.set_scene(scene, self.texture)
            values = []
            for i in [*range(17), *range(15, -1, -1)]:
                canvas.mouse = (i / 16, 0.)
                frame = canvas.grabFramebuffer()
                values.append(frame.pixelColor(frame.width()//2, frame.height()//2).red())
            self.assertEqual(canvas.gl.glGetError(), 0)
            self.assertEqual(values, values[::-1])
            return values[:17]

        flat = sweep(1.)
        moderate = sweep(2.)
        mixed = sweep(4.)
        # 即使颜色反差不大，拉开视差后也要分离前后层，并避免在回中时突然跳变。
        self.assertAlmostEqual(flat[0], moderate[0], delta=1)
        self.assertLessEqual(moderate[-1], 133)
        self.assertLessEqual(mixed[-1], moderate[-1])
        self.assertLessEqual(max(abs(a - b) for a, b in zip(moderate, moderate[1:])), 5)
        self.assertAlmostEqual(flat[0], mixed[0], delta=1)
        self.assertLessEqual(max(flat) - min(flat), 10)
        self.assertLess(mixed[-1], flat[-1] - 10)
        for a, b in zip(mixed, mixed[1:]):
            self.assertLessEqual(abs(a - b), 5)
            self.assertLessEqual(b, a + 1)

        # 高反差原片与灰色高斯重叠。中等深度差也应收回错位的亮边，平面保留纹理。
        dpr = canvas.devicePixelRatioF()
        canvas.resize(round(256 / dpr), round(128 / dpr))
        self.texture.fill(QColor(210, 210, 210))
        flat, mixed = sweep(1.), sweep(2.)
        self.assertAlmostEqual(mixed[0], flat[0], delta=1)
        self.assertGreater(flat[-1], 160)
        self.assertLess(mixed[-1], 138)

    def test_framing_translates_scene_and_texture_without_moving_depth_map(self):
        canvas = self.canvas
        canvas.resize(128, 128)
        self.texture.fill(QColor(120, 120, 120))
        # 在原片左侧放一条亮带。偏移取景时，纹理应随几何一起平移。
        for x in range(56, 76):
            for y in range(128):
                self.texture.setPixelColor(x, y, QColor(240, 240, 240))
        canvas.set_scene(overlap_scene(), self.texture)
        canvas.framing = 50
        centered = canvas.grabFramebuffer()
        ref_id = canvas.reference.texture()
        canvas.framing = 0
        left = canvas.grabFramebuffer()
        canvas.framing = 100
        right = canvas.grabFramebuffer()
        self.assertGreater(left.pixelColor(left.rect().center()).red(),
                           right.pixelColor(right.rect().center()).red() + 40)
        self.assertEqual(canvas.reference.texture(), ref_id)
        canvas.framing = 50
        self.assertEqual(canvas.grabFramebuffer(), centered)

    def test_minified_photo_uses_uploaded_texture_size(self):
        canvas = self.canvas
        scene = overlap_scene()
        scene.detail = 100
        # 纹理是场景宽高的四倍。每两个像素一黑一白，缩小时应混合为灰色。
        photo = QImage(1024, 512, QImage.Format.Format_RGB32)
        photo.fill(Qt.GlobalColor.black)
        with QPainter(photo) as painter:
            for x in range(0, photo.width(), 2):
                painter.fillRect(x, 0, 1, photo.height(), Qt.GlobalColor.white)
        gray = QImage(photo.size(), photo.format())
        gray.fill(QColor(128, 128, 128))
        for width, height in [(256, 128), (128, 128), (128, 64)]:
            canvas.resize(width, height)
            # 用同一场景绘制灰色对照，扣除高斯透明度和背景对像素的影响。
            canvas.set_scene(scene, gray)
            expected = canvas.grabFramebuffer()
            canvas.set_scene(scene, photo)
            image = canvas.grabFramebuffer()
            self.assertEqual(canvas.gl.glGetError(), 0)
            self.assertIsNotNone(canvas.reference)
            y = image.height()//2
            for x in range(image.width()//2 - 16, image.width()//2 + 16):
                self.assertAlmostEqual(image.pixelColor(x, y).red(), expected.pixelColor(x, y).red(), delta=2)

    def test_luminance_band_preserves_color_and_limits_contrast(self):
        # 不同幅度的条纹共用相同底色。中心区域只覆盖深度稳定的远景。
        canvas = self.canvas
        # 让实际像素接近 1:1，避免高分屏上画布上限触发第二次滤波。
        dpr = canvas.devicePixelRatioF()
        canvas.resize(int(256 / dpr), int(128 / dpr))
        scene = overlap_scene()
        scene.detail = 100

        def stripe(amplitude):
            with QPainter(self.texture) as painter:
                for x in range(self.texture.width()):
                    step = amplitude if x % 2 else -amplitude
                    painter.fillRect(x, 0, 1, self.texture.height(), QColor(150+step, 130+step, 110+step))
            canvas.set_scene(scene, self.texture)
            frame = canvas.grabFramebuffer()
            self.assertEqual(canvas.gl.glGetError(), 0)
            row = [frame.pixelColor(x, frame.height()//2)
                   for x in range(frame.width()//2-18, frame.width()//2+18)]
            for pixel in row:
                self.assertAlmostEqual(pixel.red() - pixel.green(), 20, delta=1)
                self.assertAlmostEqual(pixel.green() - pixel.blue(), 20, delta=1)
            return max(p.green() for p in row) - min(p.green() for p in row)

        self.assertLessEqual(stripe(0), 1)
        self.assertLess(stripe(3), 6)
        self.assertGreater(stripe(16), 32)
        self.assertLessEqual(stripe(70), 141)
