"""在统一尺度定位底角白色水印，在原始像素上局部修补。"""

from functools import lru_cache

from PIL import Image, ImageChops, ImageFilter


def corner(photo, side):
    if side not in ("left", "right"):
        raise ValueError("请选择左下角或右下角。")
    width, height = photo.size
    unit = min(width, height) / 1600
    if min(width, height) < 128:
        raise ValueError("照片太小，无法清理水印。")
    x = 0 if side == "left" else width - round(480 * unit)
    return x, height - round(208 * unit), width if x else round(480 * unit), height


def strokes(patch):
    red, green, blue = patch.convert("RGB").split()
    white = ImageChops.darker(red, ImageChops.darker(green, blue))
    shade = patch.convert("L").filter(ImageFilter.MinFilter(7))
    contrast = ImageChops.subtract(white, shade)
    return ImageChops.multiply(white.point(lambda v: 255 if v > 200 else 0),
                               contrast.point(lambda v: 255 if v > 11 else 0))


def detect(patch):
    # 统计连续文字行，排除散落高光和整片浅色背景。
    mask = strokes(patch)
    rows = mask.resize((1, 208), Image.Resampling.BOX)
    counts = list(rows.tobytes())
    peak = max(counts[132:190])
    if peak < 26:
        return None
    active = [i for i in range(128, 194) if counts[i] >= max(10, peak * .35)]
    if not 14 <= len(active) <= 56:
        return None
    top, bottom = active[0], active[-1] + 1
    line = mask.crop((0, top, 480, bottom))
    density = line.resize((48, 1), Image.Resampling.BOX)
    columns = [i for i, n in enumerate(density.tobytes()) if n >= max(20, peak * .5)]
    # 白衣或反光可能与文字同高，只取最长的连续文字组。
    groups = [[]]
    for index in columns:
        if groups[-1] and index - groups[-1][-1] > 4:
            groups.append([])
        groups[-1].append(index)
    columns = max(groups, key=len)
    if len(columns) < 12 or columns[-1] - columns[0] > 40:
        return None
    # 部分旧图的用户名上方还有一行平台标识。
    upper = [i for i in range(20, 128) if counts[i] >= 9]
    if len(upper) >= 30 and sum(counts[115:135]) < 110 and peak < 60:
        top = upper[0]
    return max(0, columns[0]*10-14), max(0, top-14), min(480, columns[-1]*10+24), min(208, bottom+14)


def repair_mask(patch, box, solid=False):
    region = Image.new("L", patch.size)
    region.paste(255, box)
    if solid:
        return region
    # 包住抗锯齿边缘和暗色投影。
    ink = ImageChops.multiply(strokes(patch), region)
    return ImageChops.multiply(ink.filter(ImageFilter.MaxFilter(11)), region)


def candidates_for(photo):
    if min(photo.size) < 128:
        return []
    found = []
    for side in ("left", "right"):
        patch = photo.crop(corner(photo, side)).resize((480, 208), Image.Resampling.LANCZOS)
        box = detect(patch)
        if box:
            found.append((side, box))
    return found


def locate(photo):
    """仅有一个明确候选时才自动修补。"""
    if min(photo.size) < 128:
        return None, "图片太小"
    found = candidates_for(photo)
    if len(found) == 1:
        return found[0], ""
    return None, "两侧均有候选" if found else "未检出水印"


@lru_cache(maxsize=4)
def verified_model(path, stamp):
    from qt_model_worker import lama_model, verified
    return verified(path, lama_model())


def local_model():
    from qt_model_worker import candidates, lama_model

    for path in candidates(lama_model()):
        try:
            info = path.stat()
            if verified_model(path, (info.st_mtime_ns, info.st_size, info.st_ino)):
                return path
        except OSError:
            continue
    return None


@lru_cache(maxsize=1)
def session_for(model, stamp):
    # 批量任务复用同一推理会话，模型替换后重新加载。
    import sys
    from export_wallpaper import RUNTIME
    runtime = RUNTIME / "directml"
    if not runtime.is_dir():
        runtime = RUNTIME / "inpaint"
    try:
        import onnxruntime as ort
    except ModuleNotFoundError:
        # 归档器自带 CPU 版，工作台使用独立运行库。
        sys.path.insert(0, str(runtime))
        try:
            import onnxruntime as ort
        finally:
            sys.path.pop(0)
    options = ort.SessionOptions()
    options.log_severity_level = 3
    options.intra_op_num_threads = 4
    return ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])


def model_patch(photo, bounds, mask, model):
    import numpy as np
    session = session_for(model, model.stat().st_mtime_ns)
    x, y, right, bottom = bounds
    width, height = right - x, bottom - y
    edge = max(width, height)
    if edge > min(photo.size):
        raise ValueError("选区比例不适合方形推理")
    left = max(0, min(x, photo.width - edge))
    top = max(0, min(bottom - edge, photo.height - edge))
    square = photo.crop((left, top, left + edge, top + edge)).convert("RGB").resize((512, 512))
    holes = Image.new("L", (edge, edge))
    holes.paste(mask, (x - left, y - top))
    holes = holes.resize((512, 512), Image.Resampling.NEAREST)
    if not holes.getbbox():
        raise ValueError("遮罩过小")
    inputs = {"image": np.asarray(square, np.float32).transpose(2, 0, 1)[None] / 255,
              "mask": np.asarray(holes, np.float32)[None, None] / 255}
    output = session.run(None, inputs)[0][0].transpose(1, 2, 0)
    result = Image.fromarray(output.clip(0, 255).round().astype(np.uint8))
    result = result.resize((edge, edge), Image.Resampling.LANCZOS)
    return result.crop((x - left, y - top, right - left, bottom - top))


def apply_mask(photo, bounds, mask, model):
    import numpy as np

    if not mask.getbbox() or mask.getextrema()[0] == 255:
        raise ValueError("请检查水印选区并留出参考背景。")
    method = "OpenCV Telea"
    restored = None
    if model:
        try:
            restored = model_patch(photo, bounds, mask, model)
            method = "LaMa"
        except Exception as exc:
            method += f"（LaMa 失败：{type(exc).__name__}）"
    patch = photo.crop(bounds)
    if restored is None:
        import cv2
        rgb, holes = np.asarray(patch.convert("RGB")), np.asarray(mask)
        filled = cv2.inpaint(rgb, holes, 3, cv2.INPAINT_TELEA)
        # 限制 Telea 在纯色或低对比背景上的取整偏色。
        known = rgb[holes == 0]
        restored = Image.fromarray(filled.clip(known.min(axis=0), known.max(axis=0)))
    if photo.mode == "RGBA":
        restored.putalpha(patch.getchannel("A"))
    photo.paste(restored, bounds, mask)
    return method


def repair(photo, side, box, solid=False, model=None):
    if not (0 <= box[0] < box[2] <= 480 and 0 <= box[1] < box[3] <= 208):
        raise ValueError("水印选区越界。")
    bounds = corner(photo, side)
    patch = photo.crop(bounds)
    small = patch.resize((480, 208), Image.Resampling.LANCZOS)
    normalized = repair_mask(small, box, solid)
    mask = normalized.resize(patch.size, Image.Resampling.NEAREST)
    if not mask.getbbox():
        raise ValueError("选区中没有识别到文字，请调整选区或使用整框修补。")
    return apply_mask(photo, bounds, mask, model)


def render_photo(source, preview, side, box, solid):
    from PIL import ImageOps

    with Image.open(source) as src:
        profile = src.info.get("icc_profile") if src.mode in ("RGB", "RGBA") else None
        upright = ImageOps.exif_transpose(src)
        alpha = "A" in upright.getbands() or "transparency" in upright.info
        photo = upright.convert("RGBA" if alpha else "RGB")
    del upright
    method = repair(photo, side, box, solid, local_model())
    photo.save(preview, "PNG", icc_profile=profile, compress_level=2)
    return method


def run_job(data):
    import shutil
    import tempfile
    from pathlib import Path
    from export_wallpaper import publish, wallpaper_title

    source, preview = Path(data["source"]), Path(data["preview"])
    method = data.get("method")
    if not method or not preview.is_file():
        method = render_photo(source, preview, data["side"], data["box"], data["solid"])
    result = {"method": method}
    if data.get("folder"):
        destination = Path(data["folder"])
        title = wallpaper_title(source, suffix=data["suffix"])
        destination.mkdir(parents=True, exist_ok=True)
        # 在目标磁盘写完再改名，避免中断生成半张图或覆盖已有同名照片。
        with tempfile.TemporaryDirectory(dir=destination, prefix=".repair-") as tmp:
            staged = Path(tmp) / "photo.png"
            shutil.copyfile(preview, staged)
            result["output"] = str(publish(staged, destination, title, ".png"))
    return result


if __name__ == "__main__":
    import json
    import sys

    try:
        print(json.dumps(run_job(json.load(sys.stdin)), ensure_ascii=False))
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
