"""只在推理子进程中使用的离线 LaMa 补全。"""

import os
from pathlib import Path
import sys

from export_wallpaper import RUNTIME
from qt_model_worker import LAMA, verified


def directml_graph(path):
    """对固定哈希的 OpenCV LaMa 模型做等价的单帧变换，不改动磁盘上的权重。"""
    import onnx
    from onnx import helper

    model = onnx.load(path, load_external_data=False)
    graph = model.graph
    for item in graph.input:
        item.type.tensor_type.shape.dim[0].dim_value = 1
    # DirectML 的矩阵乘法不接受这里的五维张量。只去掉大小固定为 1 的批次轴。
    graph.initializer.append(helper.make_tensor("batch_axis", onnx.TensorProto.INT64, [1], [0]))
    nodes = []
    for node in graph.node:
        if node.op_type == "MatMul" and node.name.endswith(("MatMul_2", "MatMul_3", "MatMul_4", "MatMul_5")):
            before, after = node.name + "_input4", node.name + "_output4"
            nodes.append(helper.make_node("Squeeze", [node.input[1], "batch_axis"], [before]))
            original = node.output[0]
            node.input[1], node.output[0] = before, after
            nodes.append(node)
            nodes.append(helper.make_node("Unsqueeze", [after, "batch_axis"], [original]))
        else:
            nodes.append(node)
    del graph.node[:]
    graph.node.extend(nodes)
    return model.SerializeToString()


class Inpaint:
    def __init__(self, path, device="auto", notify=lambda text: None):
        if not verified(Path(path), LAMA):
            raise ValueError("请在模型管理中检查 LaMa 补全模型。")
        if device not in ("auto", "dml", "cpu"):
            raise ValueError("不支持的补全设备。")
        if str(RUNTIME / "inpaint") not in sys.path:
            sys.path.insert(0, str(RUNTIME / "inpaint"))
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise RuntimeError("缺少 ONNX Runtime，请安装补图运行库。") from exc
        self.path, self.notify, self.device = path, notify, device
        self.ort = ort
        self.session = None
        self.backend = "CPU"
        if device != "cpu" and "DmlExecutionProvider" in ort.get_available_providers():
            try:
                self.session = self._session(True)
                if "DmlExecutionProvider" not in self.session.get_providers():
                    raise RuntimeError("DirectML 初始化失败。")
                self.backend = "DirectML"
            except Exception as exc:
                self._fallback(exc)
        elif device == "dml":
            raise RuntimeError("当前环境无法使用 DirectML，请选择自动或 CPU。")
        else:
            self.session = self._session(False)

    def _session(self, gpu):
        options = self.ort.SessionOptions()
        options.intra_op_num_threads = min(6, os.cpu_count() or 1)
        options.log_severity_level = 4
        options.enable_mem_pattern = not gpu
        model = directml_graph(self.path) if gpu else str(self.path)
        provider = "DmlExecutionProvider" if gpu else "CPUExecutionProvider"
        session = self.ort.InferenceSession(model, options, providers=[provider])
        session.disable_fallback()
        return session

    def _fallback(self, exc):
        if self.device != "auto":
            raise RuntimeError("DirectML 推理失败，请改用自动或 CPU。") from exc
        self.notify("显卡不可用，正在切换到 CPU")
        self.session = None
        self.session = self._session(False)
        self.backend = "CPU"

    def __call__(self, image, mask):
        """RGB 和掩码均为 512 方形。白色掩码表示待补全区。"""
        import numpy as np
        from PIL import Image

        if image.size != (512, 512) or mask.size != image.size:
            raise ValueError("补全输入尺寸不匹配。")
        data = np.asarray(image.convert("RGB"), np.float32) / 255
        holes = np.asarray(mask.convert("L")) > 127
        inputs = {"image": data.transpose(2, 0, 1)[None], "mask": holes.astype(np.float32)[None, None]}

        def run():
            result = self.session.run(None, inputs)[0][0].transpose(1, 2, 0)
            if result.shape != data.shape or not np.isfinite(result).all():
                raise RuntimeError("补图模型返回了无效数据。")
            return Image.fromarray(result.clip(0, 255).round().astype(np.uint8))

        try:
            return run()
        except Exception as exc:
            if self.backend == "CPU":
                raise
            self._fallback(exc)
            return run()
