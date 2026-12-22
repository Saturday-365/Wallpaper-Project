"""保留原照片的画布扩展。本地生成画布后恢复原图区域。"""

import argparse
import math
import os
from pathlib import Path
import sys
import tempfile

from PIL import Image, ImageOps

from export_wallpaper import ExportProgress, RUNTIME, publish, report, wallpaper_title
from inpaint import Inpaint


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


def steps(width, height, margin):
    # 同一条边分段向外延伸。每一步保留足够的真实上下文。
    while margin > 0:
        depth = max(1, min(width // 2, height * 2 // 5))
        count = math.ceil(margin / depth)
        chunk = math.ceil(margin / count)
        yield chunk
        width += chunk
        margin -= chunk


def extend_right(image, length, predict, advance):
    import numpy as np
    from scipy.ndimage import gaussian_filter1d

    height = image.height
    for depth in steps(image.width, height, length):
        advance()
        context = min(image.width, max(height - depth, depth * 2))
        start = image.width - context
        patch = image.crop((start, 0, image.width, height))
        if depth < 4:
            # 只需补齐整数比例的几列像素时直接延续边缘，避免模型缩放损失。
            strip = patch.crop((context-1, 0, context, height)).resize((depth, height))
        else:
            border = min(511, round(512 * context / (context + depth)))
            tile = Image.new("RGB", (512, 512))
            tile.paste(patch.resize((border, 512), Image.Resampling.LANCZOS))
            mask = Image.new("L", tile.size)
            mask.paste(255, (border, 0, 512, 512))
            generated = predict(tile, mask)
            strip = generated.crop((border, 0, 512, 512)).resize((depth, height), Image.Resampling.LANCZOS)
            # 在新增侧消除色阶跳变，沿边缘向外快速衰减，绝不改写原图。
            band = min(depth, max(8, min(384, height // 6)))
            edge = np.asarray(patch.crop((context-1, 0, context, height)), dtype=np.float32)
            pixels = np.asarray(strip.crop((0, 0, band, height)), dtype=np.float32)
            error = edge - pixels[:, :1]
            # 细节只沿接缝延续几像素。低频亮度变化在更宽的范围内平滑过渡。
            distance = np.arange(band, dtype=np.float32)[None, :, None]
            for radius in (2, 12, 48):
                smooth = gaussian_filter1d(error, radius, axis=0)
                pixels += (error - smooth) * np.exp(-distance / min(radius, band / 5))
                error = smooth
            pixels += error * np.exp(-distance * (5 / band))
            strip.paste(Image.fromarray(pixels.clip(0, 255).round().astype(np.uint8)))
        expanded = Image.new("RGB", (image.width + depth, height))
        expanded.paste(image)
        expanded.paste(strip, (image.width, 0))
        image = expanded
    return image


def outpaint(photo, ratio, position, minimum, predict, on_step=lambda i, n: None):
    size, (left, top) = layout(photo.size, ratio, position, minimum)
    right = size[0] - photo.width - left
    bottom = size[1] - photo.height - top
    width, height = photo.size
    total = 0
    for a, b in ((left, right), (top, bottom)):
        total += len(list(steps(width, height, a))) + len(list(steps(width + a, height, b)))
        width, height = height, width + a + b
    index = 0

    def advance():
        nonlocal index
        index += 1
        on_step(index, total)

    image = photo.convert("RGB")
    for a, b in ((left, right), (top, bottom)):
        if a:
            image = ImageOps.mirror(extend_right(ImageOps.mirror(image), a, predict, advance))
        image = extend_right(image, b, predict, advance)
        image = image.transpose(Image.Transpose.TRANSPOSE)
    # 最终覆盖保证原图不经过降采样、羽化或模型重绘。
    if photo.mode == "RGBA":
        image = image.convert("RGBA")
    image.paste(photo, (left, top))
    return image


def save_expanded(photo, folder, ratio, position, minimum, device, engine="lama", prompt="", seed=None):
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
    if engine == "sdxl":
        from sdxl_setup import installed
        from sdxl_expand import generate
        if device not in ("cuda", "cpu") or not installed(device):
            raise ValueError("请先在模型管理页安装对应设备的 SDXL 组件。")
        expanded = generate(source, size, offset, device, prompt, seed, progress)
    else:
        model = Path(os.environ.get("SHARP_LAMA_MODEL") or RUNTIME / "lama.onnx")
        predict = Inpaint(model, device, lambda text: report("STAGE", text))

        def update(i, n):
            progress.update(10 + 80 * (i - 1) // n, f"{predict.backend} · 正在补全画面 {i}/{n}")

        expanded = outpaint(source, ratio, position, minimum, predict, update)
        report("DEVICE", predict.backend)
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
    parser.add_argument("--device", choices=("auto", "dml", "cpu", "cuda"), default="auto")
    parser.add_argument("--engine", choices=("lama", "sdxl"), default="lama")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    try:
        report("RESULT", save_expanded(args.photo, args.folder, args.ratio, args.position, args.minimum, args.device,
                                        args.engine, args.prompt, args.seed))
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
