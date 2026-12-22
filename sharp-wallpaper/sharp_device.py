"""通过 DirectML 加速 SHARP 的分块图像编码，其余阶段仍使用 CPU。"""

from io import BytesIO
import sys
import warnings

from export_wallpaper import RUNTIME, report


class PatchDevice:
    """多个编码层共享同一张计算图，权重作为输入，避免复制整套模型到显存。"""

    def __init__(self, device, progress):
        self.device = device
        self.progress = progress
        self.session = None
        self.batch = 7
        self.backend = "CPU"

    def fallback(self, error):
        self.session = None
        if self.device == "dml":
            raise RuntimeError("无法使用 DirectML 加速图像编码，请改用自动或 CPU。") from error
        self.backend = "CPU"
        report("STAGE", "显卡加速不可用，已切换到 CPU")
        report("ENCODER", self.backend)

    def setup(self, model, cleanup):
        if self.device == "cpu":
            report("ENCODER", self.backend)
            return
        try:
            import torch
            directml = RUNTIME / "directml"
            library = str(directml if directml.is_dir() else RUNTIME / "inpaint")
            if library not in sys.path:
                sys.path.insert(0, library)
            import onnxruntime as ort

            if "DmlExecutionProvider" not in ort.get_available_providers():
                raise RuntimeError("缺少 DirectML 运行库。")
            self.progress.update(12, "正在准备显卡编码")
            encoder = model.monodepth_model.monodepth_predictor.encoder.patch_encoder
            blocks = encoder.blocks
            shape = (self.batch, *encoder.pos_embed.shape[1:])
            stream = BytesIO()
            # 包一层 Sequential，避免导出时把可选的布尔参数误当成张量。
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                torch.onnx.export(torch.nn.Sequential(blocks[0]).eval(), (torch.zeros(shape),), stream,
                                  input_names=["tokens"], output_names=["result"], opset_version=18,
                                  export_params=False, do_constant_folding=False, dynamo=False)
            options = ort.SessionOptions()
            options.enable_mem_pattern = False
            options.intra_op_num_threads = 2
            options.log_severity_level = 4
            session = ort.InferenceSession(stream.getvalue(), options, providers=["DmlExecutionProvider"])
            session.disable_fallback()
            if "DmlExecutionProvider" not in session.get_providers():
                raise RuntimeError("显卡未能启动。")
            names = {item.name for item in session.get_inputs()} - {"tokens"}
            for block in blocks:
                if {"0."+key for key in block.state_dict()} != names:
                    raise ValueError("编码层不兼容。")
            self.session = session
            self.backend = "DirectML + CPU"
            cleanup.callback(self.release)
            # 保留模块本身及进度钩子。退出推理作用域后恢复，避免持有上一张图的显存。
            for block in blocks:
                original = block.forward
                cleanup.callback(delattr, block, "forward")
                block.forward = lambda tokens, b=block, cpu=original: self.forward(tokens, b, cpu)
            report("ENCODER", self.backend)
        except Exception as exc:
            self.fallback(exc)

    def release(self):
        self.session = None

    def forward(self, tokens, block, cpu):
        if self.session is not None:
            try:
                import numpy as np
                import torch

                params = {"0." + key: param.detach().numpy() for key, param in block.state_dict().items()}
                output = torch.empty_like(tokens)
                for start in range(0, len(tokens), self.batch):
                    chunk = tokens[start:start+self.batch].contiguous()
                    if len(chunk) != self.batch:
                        raise ValueError("输入批次与编码图不匹配。")
                    params["tokens"] = chunk.numpy()
                    result = self.session.run(None, params)[0]
                    if result.shape != tuple(chunk.shape) or not np.isfinite(result).all():
                        raise ValueError("无效编码结果。")
                    output[start:start+self.batch].copy_(torch.from_numpy(result))
                return output
            except Exception as exc:
                self.fallback(exc)
        return cpu(tokens)
