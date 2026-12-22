"""保留原照片的画布扩展。本地生成画布后恢复原图区域。"""

import argparse
import math
from pathlib import Path
import sys
import tempfile

from PIL import Image, ImageOps

from export_wallpaper import ExportProgress, publish, report, wallpaper_title


def layout(size, ratio, position=50, minimum=0):
    w, h = size
    x, y = ratio
    if min(x, y, w, h) < 1 or max(x, y) > 100000 or not 0 <= position <= 100 or minimum < 0:
        raise ValueError("请检查画布比例和原图位置。")
    divisor = math.gcd(x, y)
    x, y = x // divisor, y // divisor
    units = max(math.ceil(w / x), math.ceil(h / y), math.ceil(minimum / max(x, y)))
    width, height = x * units, y * units
    if width * height > 89_000_000:
        raise ValueError("目标画布超过 8900 万像素，请减小扩图范围。")
    dx, dy = width - w, height - h
    left = round(dx * position / 100) if dx >= dy else dx // 2
    top = round(dy * position / 100) if dy > dx else dy // 2
    return (width, height), (left, top)


def save_expanded(photo, folder, ratio, position, minimum, device, prompt="", seed=None):
    progress = ExportProgress()
    progress.update(0, "正在读取完整原图")
    with Image.open(photo) as src:
        if src.format not in {"PNG", "JPEG"}:
            raise ValueError("请选择 PNG 或 JPG 照片。")
        profile = src.info.get("icc_profile") if src.mode in ("RGB", "RGBA") else None
        source = ImageOps.exif_transpose(src)
        source = source.convert("RGBA" if "A" in source.getbands() or "transparency" in source.info else "RGB")
    size, offset = layout(source.size, ratio, position, minimum)
    if size == source.size:
        raise ValueError("原图已符合目标比例与尺寸，无需扩图。")
    folder.mkdir(exist_ok=True, parents=True)
    progress.update(3, "正在准备本地补全模型")
    from sdxl_setup import installed
    from sdxl_expand import generate

    if device not in ("cuda", "cpu") or not installed(device):
        raise ValueError("请先在模型管理页安装对应设备的 SDXL 组件。")
    expanded = generate(source, size, offset, device, prompt, seed, progress)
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
    parser.add_argument("--minimum", type=int, default=0)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    try:
        report("RESULT", save_expanded(args.photo, args.folder, args.ratio, args.position, args.minimum, args.device,
                                        args.prompt, args.seed))
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
