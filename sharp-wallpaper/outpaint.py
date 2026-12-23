"""保留原照片的画布扩展。本地生成画布后恢复原图区域。"""

import argparse
import math
from pathlib import Path
import sys
import tempfile

from PIL import Image, ImageOps

from export_wallpaper import ExportProgress, publish, report, wallpaper_title


def layout(size, ratio, position=50, minimum=0, adapt=False):
    w, h = size
    x, y = ratio
    if min(x, y, w, h) < 1 or max(x, y) > 100000 or not 0 <= position <= 100 or minimum < 0:
        raise ValueError("请检查画布比例和原图位置。")
    divisor = math.gcd(x, y)
    x, y = x // divisor, y // divisor
    units = max(math.ceil(w / x), math.ceil(h / y), math.ceil(minimum / max(x, y)))
    if adapt:
        units = min(units, math.isqrt(89_000_000 // (x*y)))
        if not units or max(x, y)*units < minimum:
            raise ValueError("画布比例超出尺寸限制。")
    width, height = x * units, y * units
    if width * height > 89_000_000:
        raise ValueError("目标画布超过 8900 万像素，请减小扩图范围。")
    dx, dy = width - w, height - h
    left = round(dx * position / 100) if dx >= dy else dx // 2
    top = round(dy * position / 100) if dy > dx else dy // 2
    return (width, height), (left, top)


def frame(source, ratio, minimum, zoom, origin=None):
    """预览和导出共用整数像素坐标，负坐标表示裁切。"""
    canvas, _ = layout(source, ratio, minimum=minimum, adapt=True)
    if not 10 <= zoom <= 500:
        raise ValueError("缩放范围为 10% 到 500%。")
    scale = min(1., canvas[0]/source[0], canvas[1]/source[1]) * zoom / 100
    scaled = tuple(max(1, round(s*scale)) for s in source)
    if origin is None:
        origin = tuple(round((c-s)/2) for c, s in zip(canvas, scaled))
    return canvas, tuple(origin), scaled


def visible(canvas, origin, scaled):
    start = tuple(max(0, p) for p in origin)
    end = tuple(min(c, p+s) for c, p, s in zip(canvas, origin, scaled))
    if any(b <= a for a, b in zip(start, end)):
        raise ValueError("请将照片移回画布内。")
    return start, tuple(b-a for a, b in zip(start, end))


def place(source, canvas, origin, scaled):
    start, size = visible(canvas, origin, scaled)
    # 只采样画布可见部分，避免放大时分配整张超大中间图。
    first = tuple(a-p for a, p in zip(start, origin))
    last = tuple(a+b for a, b in zip(first, size))
    if source.size == scaled:
        return (source if size == scaled else source.crop(first+last)), start
    sx, sy = source.width/scaled[0], source.height/scaled[1]
    box = (first[0]*sx, first[1]*sy, min(source.width, last[0]*sx), min(source.height, last[1]*sy))
    return source.resize(size, Image.Resampling.LANCZOS, box=box), start


def save_expanded(photo, folder, ratio, position, minimum, device, prompt="", seed=None,
                  zoom=100, origin=None, watermark=None, solid=False):
    progress = ExportProgress()
    progress.update(0, "正在读取完整原图")
    with Image.open(photo) as src:
        if src.format not in {"PNG", "JPEG"}:
            raise ValueError("请选择 PNG 或 JPG 照片。")
        profile = src.info.get("icc_profile") if src.mode in ("RGB", "RGBA") else None
        source = ImageOps.exif_transpose(src)
        source = source.convert("RGBA" if "A" in source.getbands() or "transparency" in source.info else "RGB")
    if origin is None and zoom == 100 and position != 50:
        _, origin = layout(source.size, ratio, position, minimum)
    size, origin, scaled = frame(source.size, ratio, minimum, zoom, origin)
    if watermark:
        from expand_repair import local_model, repair
        progress.update(2, "正在清理原片水印")
        repair(source, watermark[0], tuple(map(int, watermark[1:])), solid, local_model())
    source, offset = place(source, size, origin, scaled)
    folder.mkdir(exist_ok=True, parents=True)
    if source.size == size:
        report("DEVICE", "本地裁切")
        expanded = source
    else:
        progress.update(3, "正在准备本地补全模型")
        from sdxl_setup import installed
        from sdxl_expand import generate
        if device not in ("cuda", "cpu") or not installed(device):
            raise ValueError("请先在模型管理页安装对应设备的 SDXL 组件。")
        expanded = generate(source, size, offset, device, prompt, seed, progress, profile=profile)
    progress.update(92, "正在保存无损 PNG")
    with tempfile.TemporaryDirectory(dir=folder, prefix=".expand-") as temp:
        output = Path(temp) / "expanded.png"
        expanded.save(output, icc_profile=profile, compress_level=3)
        title = wallpaper_title(photo, suffix="扩图")
        result = publish(output, folder, title, ".png")
    progress.update(100, "已完成扩图")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ratio", nargs=2, type=int, default=(16, 9))
    parser.add_argument("--position", type=int, default=50)
    parser.add_argument("--origin", nargs=2, type=int)
    parser.add_argument("--zoom", type=int, default=100)
    parser.add_argument("--watermark", nargs=5, metavar=("SIDE", "X1", "Y1", "X2", "Y2"))
    parser.add_argument("--solid", action="store_true")
    parser.add_argument("--minimum", type=int, default=0)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    try:
        report("RESULT", save_expanded(args.photo, args.folder, args.ratio, args.position, args.minimum, args.device,
                                        args.prompt, args.seed, args.zoom, args.origin, args.watermark, args.solid))
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
