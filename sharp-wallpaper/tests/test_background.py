"""合成分层图验证，使用推理环境的数值依赖，不读取私人样片或权重。"""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_wallpaper import RUNTIME
sys.path.append(str(RUNTIME / "venv/Lib/site-packages"))
import numpy as np
from background import build_layers, GRID, POINT


class BackgroundTest(unittest.TestCase):
    def setUp(self):
        self.camera = dict(width=GRID, height=GRID, fx=GRID, fy=GRID, cx=0, cy=0, nearDepth=1.)
        self.photo = Image.new("RGB", (GRID, GRID), (175, 175, 175))
        y, x = np.indices((GRID, GRID))
        self.points = np.zeros(GRID**2, dtype=POINT)
        self.points["xyz"][:, 0] = (x.ravel()+.5) / GRID
        self.points["xyz"][:, 1] = (y.ravel()+.5) / GRID
        self.points["xyz"][:, 2] = 1.
        self.points["rgba"][:] = (175, 175, 175, 255)
        self.points["cov"][:, (0, 3, 5)] = 1e-6

    def test_no_edges_no_inference(self):
        inference = Mock()
        data = self.points.tobytes()
        self.assertEqual(build_layers(data, self.camera, self.photo, inference), (data, 0, 0))
        inference.assert_not_called()

    def test_geometry_is_limited_to_hidden_band(self):
        def paint(image, mask):
            self.assertEqual(mask.getpixel((50, 100)), 0)
            self.assertEqual(mask.getpixel((340, 100)), 255)
            return Image.new("RGB", mask.size, (175, 175, 175))

        far = self.points["xyz"][:, 0] < .5
        self.points["xyz"][far] *= 4
        self.photo.paste((20, 20, 20), (384, 0, GRID, GRID))
        data, count, bad = build_layers(self.points.tobytes(), self.camera, self.photo, paint)
        points = np.frombuffer(data, POINT)
        layer = points[points["cov"][:, 5] < 0]
        self.assertEqual(bad, 0)
        self.assertEqual(count, len(layer))
        self.assertGreater(count, 1000)
        self.assertLess(count, 50000)
        x = layer["xyz"][:, 0] / layer["xyz"][:, 2]
        self.assertGreater(x.min(), .49)
        self.assertLess(x.max(), .58)
        self.assertTrue(np.all(layer["xyz"][:, 2] > 3.5))
        self.assertTrue(np.all(layer["rgba"][:, :3] == 175))
        self.assertTrue(np.all(layer["rgba"][:, 3] > 0))
        self.assertEqual(len(points), len(self.points) + count)
