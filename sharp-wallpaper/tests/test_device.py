"""验证设备选择、自动回退和指明显卡时的错误提示。"""

from contextlib import ExitStack
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sharp_device import PatchDevice


class DeviceTest(unittest.TestCase):
    @patch("sharp_device.report")
    def test_cpu_does_not_need_an_encoder_or_gpu(self, report):
        device = PatchDevice("cpu", Mock())
        with ExitStack() as hooks:
            device.setup(None, hooks)
            report.assert_called_once_with("ENCODER", "CPU")
            self.assertIsNone(device.session)

    @patch("sharp_device.report")
    def test_auto_recomputes_whole_block_on_cpu_after_failure(self, report):
        device = PatchDevice("auto", Mock())
        device.session = Mock()
        device.backend = "DirectML + CPU"
        cpu, tokens = Mock(), object()
        # 缺失模型参数会触发与显卡运行错误相同的恢复分支。
        self.assertIs(device.forward(tokens, None, cpu), cpu.return_value)
        cpu.assert_called_once_with(tokens)
        self.assertIsNone(device.session)
        self.assertEqual(device.backend, "CPU")
        report.assert_called_with("ENCODER", "CPU")

    def test_explicit_gpu_reports_error(self):
        device = PatchDevice("dml", Mock())
        with self.assertRaisesRegex(RuntimeError, "DirectML"):
            device.fallback(RuntimeError("device unavailable"))
