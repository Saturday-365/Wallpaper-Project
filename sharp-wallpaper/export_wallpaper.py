"""从本地照片生成可供 Wallpaper Engine 使用的项目或 ZIP。"""

import argparse
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

APP_DIR = Path(__file__).resolve().parent
PORTABLE = (APP_DIR / "runtime").is_dir()
RUNTIME = APP_DIR / "runtime" if PORTABLE else APP_DIR.parent / "output" / "sharp-runtime"
USER_DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "SharpWallpaper"


def report(kind, text):
    print(f"{kind}\t{text}", flush=True)


def reconstruct(photo, ply, preview, crop=None):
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
    image, _, focal = load_rgb(photo)
    if crop is not None:
        # 裁切坐标以转正后的原图为准；焦距以原始像素计，裁切不改变它。
        x, y, width, height = crop
        if min(x, y) < 0 or min(width, height) < 1 or x + width > image.shape[1] or y + height > image.shape[0]:
            raise ValueError("裁切区域超出照片范围，请重新选择照片和区域。")
        image = image[y:y + height, x:x + width].copy()
    cover = Image.fromarray(image)
    cover.thumbnail((640, 640), Image.Resampling.LANCZOS)
    cover.convert("RGB").save(preview, quality=89)
    torch.set_num_threads(min(6, os.cpu_count() or 1))
    with torch.inference_mode():
        report("STAGE", "正在加载本地 SHARP 模型…")
        # 映射参数可降低 CPU 推理的峰值内存。
        params = torch.load(weights, map_location="cpu", weights_only=True, mmap=True)
        model = create_predictor(PredictorParams())
        model.load_state_dict(params, assign=True)
        del params
        model.eval()
        report("STAGE", "正在从照片重建三维场景，请稍候…")
        gaussians = predict_image(model, image, focal, torch.device("cpu"))
        del model
        report("STAGE", "正在保存三维场景…")
        save_ply(gaussians, focal, image.shape[:2], ply)


def publish(artifact, destination, title, suffix):
    # Windows 同卷 rename 不覆盖已有目标，并发导出也能安全重试。
    number = 1
    while True:
        name = title if number == 1 else f"{title} ({number})"
        target = destination / (name + suffix)
        if not target.exists():
            try:
                artifact.rename(target)
                return target
            except FileExistsError:
                pass
        number += 1


def export(photo, destination, mode, crop=None, quality="1080p"):
    if not photo.is_file() or photo.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
        raise ValueError("请选择一张 JPG 或 PNG 照片。")
    node = str(RUNTIME / "python" / "node.exe") if PORTABLE else shutil.which("node")
    if PORTABLE and not Path(node).is_file():
        raise ValueError("便携包缺少 node.exe，请将整个 ZIP 解压后再运行。")
    if not node:
        raise ValueError("找不到 Node.js，请安装后重新打开生成器。")
    destination.mkdir(parents=True, exist_ok=True)
    title = photo.stem.rstrip(" .") or "空间壁纸"
    # 只在项目完整生成后交付成品，失败时清除本次临时数据。
    with tempfile.TemporaryDirectory(dir=destination, prefix=".sharp-") as temp:
        work = Path(temp)
        project = work / "project"
        project.mkdir()
        ply = work / "scene.ply"
        report("STAGE", "正在读取照片…")
        reconstruct(photo, ply, project / "preview.jpg", crop)
        report("STAGE", "正在生成 Wallpaper Engine 网页壁纸…")
        built = subprocess.run([node, str(APP_DIR / "build.mjs"), str(ply), str(project), quality],
                               capture_output=True, encoding="utf-8", errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if built.returncode:
            raise RuntimeError(built.stderr.strip() or "网页壁纸打包失败。")
        config = project / "project.json"
        manifest = json.loads(config.read_text(encoding="utf-8"))
        manifest.update(title=title, preview="preview.jpg")
        config.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        if mode == "folder":
            return publish(project, destination, title, "")
        report("STAGE", "正在压缩壁纸项目…")
        package = work / "wallpaper.zip"
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
            for file in project.iterdir():
                archive.write(file, f"{title}/{file.name}")
        return publish(package, destination, title, ".zip")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("mode", choices=("folder", "zip"))
    parser.add_argument("--crop", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    parser.add_argument("--quality", choices=("720p", "1080p", "1440p", "4k", "original"), default="1080p")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    try:
        result = export(args.photo.resolve(), args.destination.resolve(), args.mode, args.crop, args.quality)
        report("RESULT", result)
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
