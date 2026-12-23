"""在统一尺度定位底角白色水印，在原始像素上局部修补。"""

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


def local_model():
    from export_wallpaper import RUNTIME, USER_DATA

    for path in (RUNTIME / "lama.onnx", USER_DATA / "models/inpainting_lama_2025jan.onnx"):
        if path.is_file():
            return path
    return None


def model_patch(photo, bounds, mask, model):
    import sys
    import numpy as np
    from export_wallpaper import RUNTIME

    runtime = RUNTIME / "directml"
    if not runtime.is_dir():
        runtime = RUNTIME / "inpaint"
    sys.path.insert(0, str(runtime))
    try:
        import onnxruntime as ort
    finally:
        sys.path.pop(0)
    options = ort.SessionOptions()
    options.log_severity_level = 3
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
    x, y, right, bottom = bounds
    edge = right-x
    height = round(512 * (bottom-y) / edge)
    square = photo.crop((x, bottom-edge, right, bottom)).convert("RGB").resize((512, 512))
    # LaMa 要求二值遮罩，插值产生的灰边会在输出中留下黑色字影。
    holes = Image.new("L", (512, 512))
    holes.paste(mask.resize((512, height), Image.Resampling.NEAREST), (0, 512-height))
    inputs = {"image": np.asarray(square, np.float32).transpose(2, 0, 1)[None] / 255,
              "mask": np.asarray(holes, np.float32)[None, None] / 255}
    output = session.run(None, inputs)[0][0].transpose(1, 2, 0)
    result = Image.fromarray(output.clip(0, 255).round().astype(np.uint8))
    return result.crop((0, 512-height, 512, 512)).resize((edge, bottom-y), Image.Resampling.LANCZOS)


def repair(photo, side, box, solid=False, model=None):
    import numpy as np

    if not (0 <= box[0] < box[2] <= 480 and 0 <= box[1] < box[3] <= 208):
        raise ValueError("水印选区越界。")
    bounds = corner(photo, side)
    patch = photo.crop(bounds)
    small = patch.resize((480, 208), Image.Resampling.LANCZOS)
    normalized = repair_mask(small, box, solid)
    mask = normalized.resize(patch.size, Image.Resampling.NEAREST)
    if not mask.getbbox():
        raise ValueError("选区中没有识别到文字，请调整选区或使用整框修补。")
    missing = np.asarray(mask) > 0
    if missing.all():
        raise ValueError("请缩小水印选区，留出参考背景。")
    restored = None
    if model:
        from export_wallpaper import report
        try:
            report("STAGE", "正在使用本机 LaMa 修补水印")
            restored = model_patch(photo, bounds, normalized, model)
        except Exception as exc:
            report("STAGE", f"LaMa 无法使用，改用局部插值（{type(exc).__name__}）")
    if restored is None:
        restored = interpolate(patch, missing)
    if photo.mode == "RGBA":
        restored.putalpha(patch.getchannel("A"))
    photo.paste(restored, bounds, mask)


def interpolate(patch, missing):
    import numpy as np
    from scipy.ndimage import gaussian_filter, uniform_filter

    # 多尺度归一化卷积，从完整背景向笔画中心填充，避免白字参与采样。
    rgb = np.asarray(patch.convert("RGB"), dtype=np.float32)
    valid = (~missing).astype(np.float32)
    radius = 2
    while missing.any():
        weight = uniform_filter(valid, 2*radius+1)
        fill = missing & (weight > .1)
        if not fill.any():
            raise ValueError("请缩小水印选区，留出参考背景。")
        for channel in rgb.transpose(2, 0, 1):
            blurred = uniform_filter(channel * valid, 2*radius+1)
            channel[fill] = blurred[fill] / weight[fill]
        missing[fill] = False
        valid[fill] = 1
        radius = min(radius*2, 32)
    # 借用上方邻近材质的细节，限制反差以避免复制轮廓。
    shift = max(1, round(patch.height * .34))
    detail = rgb - gaussian_filter(rgb, (1.6, 1.6, 0))
    delta = np.abs(rgb[shift:] - rgb[:-shift]).mean(axis=2)
    strength = np.clip(1 - delta / 60, 0, 1)
    rgb[shift:] += detail[:-shift].clip(-20, 20) * strength[..., None]
    return Image.fromarray(rgb.round().clip(0, 255).astype("uint8"))
