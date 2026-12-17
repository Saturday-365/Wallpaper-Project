"""从本地照片生成可供 Wallpaper Engine 使用的项目或 ZIP。"""

import argparse
import base64
from contextlib import ExitStack
from datetime import datetime, timedelta
import json
import logging
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

APP_DIR = Path(__file__).resolve().parent
PORTABLE = (APP_DIR / "runtime").is_dir()
RUNTIME = APP_DIR / "runtime" if PORTABLE else APP_DIR.parent / "output" / "sharp-runtime"
USER_DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "SharpWallpaper"


def report(kind, text):
    print(f"{kind}\t{text}", flush=True)


class ExportProgress:
    def __init__(self):
        self.started = time.monotonic()
        self.percent = -1
        self.stage = ""

    def update(self, percent, stage=None):
        if percent < self.percent or (percent == self.percent and stage is None):
            return
        if stage:
            self.stage = stage
            report("STAGE", stage)
        self.percent = percent
        elapsed = time.monotonic() - self.started
        timing = ""
        # 百分比按各阶段工作量加权，用本次运行速度估算本地完成时刻。
        if 0 < percent < 100 and elapsed >= 1:
            remaining = max(1, round(elapsed * (100 - percent) / percent))
            finish = datetime.now() + timedelta(seconds=remaining)
            timing = f"　预计 {finish:%H:%M:%S} 完成"
        elif percent < 100:
            timing = "　正在估算完成时间"
        report("PROGRESS", f"{percent}\t{percent}%　{self.stage}{timing}")


def track_inference(model, progress, hooks):
    # 按实际完成的编码层更新；SHARP 模型结构变化时仍可使用阶段进度。
    name = "monodepth_model.monodepth_predictor.encoder.patch_encoder.blocks"
    modules = dict(model.named_modules())
    blocks = modules.get(name, ())
    for index, block in enumerate(blocks, 1):
        percent = 16 + 44 * index // len(blocks)
        hook = block.register_forward_hook(lambda *_args, p=percent: progress.update(p))
        hooks.callback(hook.remove)
    for name, percent, stage in (
        ("monodepth_model.monodepth_predictor.encoder", 65, "正在合成深度图"),
        ("monodepth_model", 77, "正在重建三维场景"),
        ("feature_model", 89, "正在生成三维高斯点"),
    ):
        if name in modules:
            hook = modules[name].register_forward_hook(lambda *_args, p=percent, s=stage: progress.update(p, s))
            hooks.callback(hook.remove)


def write_texture(image, path):
    # 离线网页通过内嵌 JPEG 读取纹理，避免 file:// 跨文件访问限制。
    from io import BytesIO
    from PIL import Image
    # 不复制整幅高像素原片，单独生成长边至多 4096 的纹理。
    scale = min(1., 4096 / max(image.size))
    size = tuple(max(1, round(n * scale)) for n in image.size)
    texture = image if size == image.size else image.resize(size, Image.Resampling.LANCZOS)
    with BytesIO() as stream:
        texture.save(stream, "JPEG", quality=96, subsampling=0)
        path.write_bytes(b'window.sharpTexture="data:image/jpeg;base64,' +
                         base64.b64encode(stream.getbuffer()) + b'";\n')


def reconstruct(photo, ply, preview, crop=None, progress=None, device="cpu"):
    if progress is None:
        progress = ExportProgress()
    source = RUNTIME / "source" / "ml-sharp-main" / "src"
    weights = Path(os.environ.get("SHARP_WALLPAPER_MODEL") or RUNTIME / "sharp.pt")
    if not (source / "sharp").is_dir() or not weights.is_file():
        raise ValueError(f"请检查本机 SHARP 源码和模型目录：{RUNTIME}")
    sys.path.insert(0, str(source))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ.setdefault("MPLCONFIGDIR", str(USER_DATA / "cache" / "matplotlib"))
    import torch
    from PIL import Image, ImageOps
    from sharp.cli.predict import predict_image
    from sharp.models import PredictorParams, create_predictor
    from sharp.utils.gaussians import save_ply
    from sharp.utils.io import load_rgb

    with Image.open(photo) as original:
        if original.format not in {"JPEG", "PNG"}:
            raise ValueError("文件内容不是 JPG 或 PNG 图像。")
        # 对调色板、透明通道和镜像方向先做标准化，同时保留焦距元数据。
        if original.mode != "RGB" or original.getexif().get(274, 1) not in {1, 3, 6, 8}:
            upright = ImageOps.exif_transpose(original)
            pixels = upright.convert("RGBA")
            rgb = Image.new("RGB", pixels.size, "white")
            rgb.paste(pixels, mask=pixels.getchannel("A"))
            photo = ply.with_name("input.png")
            rgb.save(photo, exif=upright.getexif().tobytes())
    image, profile, focal = load_rgb(photo)
    if crop is not None:
        # 裁切坐标以转正后的原图为准；焦距以原始像素计，裁切不改变它。
        x, y, width, height = crop
        if min(x, y) < 0 or min(width, height) < 1 or x + width > image.shape[1] or y + height > image.shape[0]:
            raise ValueError("裁切区域超出照片范围，请重新选择照片和区域。")
        image = image[y:y + height, x:x + width].copy()
    cover = Image.fromarray(image)
    # 保存与重建完全相同的转正、裁切像素，缩略封面只用于作品列表。
    cover.save(preview.with_name("original.png"), icc_profile=profile)
    write_texture(cover, preview.with_name("texture.js"))
    cover.thumbnail((640, 640), Image.Resampling.LANCZOS)
    cover.convert("RGB").save(preview, quality=89)
    torch.set_num_threads(min(6, os.cpu_count() or 1))
    with torch.inference_mode():
        progress.update(6, "正在加载 SHARP 模型")
        # 映射参数可降低 CPU 推理的峰值内存。
        params = torch.load(weights, map_location="cpu", weights_only=True, mmap=True)
        model = create_predictor(PredictorParams())
        model.load_state_dict(params, assign=True)
        del params
        model.eval()
        with ExitStack() as hooks:
            from sharp_device import PatchDevice
            accelerator = PatchDevice(device, progress)
            accelerator.setup(model, hooks)
            progress.update(16, f"{accelerator.backend} · 正在估计照片深度")
            track_inference(model, progress, hooks)
            gaussians = predict_image(model, image, focal, torch.device("cpu"))
        del model
        progress.update(91, "正在保存三维场景")
        save_ply(gaussians, focal, image.shape[:2], ply)


def publish(artifact, destination, title, suffix):
    # Windows 同卷 rename 不覆盖已有目标，并发导出也能安全重试。
    number = 1
    while True:
        extra = "" if number == 1 else f" ({number})"
        # 为扩展名和重名编号预留空间；Windows 按 UTF-16 单元限制文件名长度。
        budget = 2 * (255 - len(extra + suffix))
        name = title.encode("utf-16-le")[:budget].decode("utf-16-le", "ignore") + extra
        target = destination / (name + suffix)
        if not target.exists():
            try:
                artifact.rename(target)
                return target
            except FileExistsError:
                pass
        number += 1


def wallpaper_title(photo, name=None, suffix=""):
    title = (photo.stem.rstrip(" .") or "空间壁纸") if name is None else name
    if not title.strip():
        raise ValueError("请填写壁纸名称。")
    if suffix.strip():
        title += "-" + suffix.strip()
    if title.endswith((" ", ".")) or PureWindowsPath(title).is_reserved():
        raise ValueError("请输入有效的壁纸名称，避开 Windows 保留名和末尾的空格或句点。")
    if any(c in '<>:"/\\|?*' or ord(c) < 32 for c in title):
        raise ValueError('壁纸名称不能含路径、控制字符或 <>:"/\\|?*。')
    if len(title.encode("utf-16-le")) // 2 > 251:
        raise ValueError("壁纸名称过长，请缩短后再导出。")
    return title


def export(photo, destination, mode, crop=None, quality="1080p", name=None, background=None, device="cpu"):
    if not photo.is_file() or photo.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
        raise ValueError("请选择一张 JPG 或 PNG 照片。")
    title = wallpaper_title(photo, name)
    node = str(RUNTIME / "python" / "node.exe") if PORTABLE else shutil.which("node")
    if PORTABLE and not Path(node).is_file():
        raise ValueError("便携包缺少 node.exe，请将整个 ZIP 解压后再运行。")
    if not node:
        raise ValueError("找不到 Node.js，请安装后重新打开生成器。")
    destination.mkdir(parents=True, exist_ok=True)
    # 只在项目完整生成后交付成品，失败时清除本次临时数据。
    with tempfile.TemporaryDirectory(dir=destination, prefix=".sharp-") as temp:
        work = Path(temp)
        project = work / "project"
        project.mkdir()
        ply = work / "scene.ply"
        progress = ExportProgress()
        progress.update(0, "正在读取照片和推理环境")
        reconstruct(photo, ply, project / "preview.jpg", crop, progress, device)
        progress.update(94, "正在生成网页壁纸")
        built = subprocess.run([node, str(APP_DIR / "build.mjs"), str(ply), str(project), quality],
                               capture_output=True, encoding="utf-8", errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if built.returncode:
            raise RuntimeError(built.stderr.strip() or "网页壁纸打包失败。")
        if background:
            from background import add_background
            from qt_model_worker import LAMA
            local = RUNTIME / LAMA.local
            model = Path(os.environ.get(LAMA.variable) or (local if local.is_file() else LAMA.cache))
            progress.update(94, "正在分析前后景遮挡")
            count, backend = add_background(project, model, background, progress)
            report("BACKGROUND", f"{backend} · 补全 {count:,} 个背景点" if count else "未检测到需要补全的遮挡")
        config = project / "project.json"
        manifest = json.loads(config.read_text(encoding="utf-8"))
        manifest.update(title=title, preview="preview.jpg")
        # 单独从 PLY 构建的样片没有照片，仅在照片导出流程添加双模式属性。
        properties = manifest["general"]["properties"]
        properties["displaymode"] = {
            "type": "combo", "text": "显示模式", "value": "parallax", "order": 0,
            "options": [{"label": "视差动画", "value": "parallax"}, {"label": "静态原图", "value": "static"}],
        }
        properties["detail"] = {"type": "slider", "text": "原图纹理", "value": 80, "min": 0, "max": 100}
        animated = "displaymode.value === 'parallax'"
        properties["renderer"] = {
            "type": "combo", "text": "播放方式", "value": "light", "order": 5, "condition": animated,
            "options": [{"label": "轻量视差 · 省电", "value": "light"},
                        {"label": "分层视差 · 三维遮挡", "value": "layers"}],
        }
        properties["fps"] = {
            "type": "combo", "text": "帧率上限", "value": "30", "order": 6, "condition": animated,
            "options": [{"label": f"{fps} 帧/秒", "value": str(fps)} for fps in (15, 24, 30, 60)],
        }
        properties["detail"]["condition"] = animated + " && renderer.value === 'layers'"
        page = project / "index.html"
        html = page.read_text("utf-8").replace('<!-- PHOTO_TEXTURE -->', '<script src="texture.js"></script>')
        page.write_text(html, "utf-8")
        for order, key in enumerate(("parallax", "smoothing", "detail"), 1):
            properties[key]["order"] = order
            properties[key].setdefault("condition", animated)
        config.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        artifact, suffix = project, ""
        if mode == "zip":
            progress.update(96, "正在压缩壁纸项目")
            artifact, suffix = work / "wallpaper.zip", ".zip"
            files = list(project.iterdir())
            total = sum(file.stat().st_size for file in files)
            written = 0
            with zipfile.ZipFile(artifact, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
                for file in files:
                    archive.write(file, f"{title}/{file.name}")
                    written += file.stat().st_size
                    if total:
                        progress.update(96 + 3 * written // total)
        progress.update(99, "正在写入导出位置")
        target = publish(artifact, destination, title, suffix)
    progress.update(100, "已导出")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("mode", choices=("folder", "zip"))
    parser.add_argument("--crop", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    parser.add_argument("--name", help="作品名称，默认使用照片文件名（不含扩展名）")
    parser.add_argument("--background", choices=("auto", "cpu", "dml"), help="补全遮挡背景并选择补全设备")
    parser.add_argument("--device", choices=("auto", "cpu", "dml"), default="auto", help="选择 SHARP 编码设备")
    parser.add_argument("--quality", choices=("720p", "1080p", "1440p", "4k", "original"), default="1080p")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    try:
        result = export(args.photo.resolve(), args.destination.resolve(), args.mode, args.crop, args.quality, args.name,
                        args.background, args.device)
        report("RESULT", result)
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
