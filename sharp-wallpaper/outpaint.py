"""GPT 扩图素材。Qt 只预览缩略图，独立进程从原片导出两张 PNG。"""

import json
import math
from pathlib import Path
import sys
import tempfile

from PIL import Image, ImageOps

from export_wallpaper import publish, report, wallpaper_title


FILL = "#41557A"
ORIGINAL = "02_高清原图.png"
REFERENCE = "01_构图参考图.png"
PRESETS = {
    "忠实延展": ("沿用原有场景，不增加人物、道具或文字。", "Extend the existing scene without adding people, props or text."),
    "人像摄影": ("保持人物五官、姿态、衣着、肤质与发丝，延续背景虚化。", "Preserve identity, pose, clothing, skin and hair. Match the background bokeh."),
    "风景摄影": ("延续地平线、地形、建筑的透视和远近层次。", "Continue the horizon, terrain, architectural perspective and atmospheric depth."),
    "桌面壁纸": ("在新增区域留出低对比度的简洁空间，方便放置桌面图标。", "Keep added areas uncluttered with quiet, low-contrast space for desktop icons."),
    "自由创作": ("可在新增区域根据补充要求创作环境。", "Create surroundings in the new areas following the additional directions."),
    "自定义": ("", ""),
}


def frame(source, ratio, long_edge, zoom, origin=None):
    """缩放以完整放入画布的原片为基准，坐标为旋转前左上角。"""
    x, y = ratio
    if min(x, y) < 1 or max(x, y) > 100000:
        raise ValueError("请输入正整数宽高比，例如 32:9")
    divisor = math.gcd(x, y)
    x, y = x // divisor, y // divisor
    if long_edge:
        units = round(long_edge / max(x, y))
    else:
        units = max(math.ceil(source[0]/x), math.ceil(source[1]/y))
        units = min(units, math.isqrt(89_000_000 // (x*y)))
    canvas = (x*units, y*units)
    if min(canvas) < 1 or max(canvas) > 100000 or math.prod(canvas) > 89_000_000:
        raise ValueError("画布尺寸超出限制，请调整比例。")
    if not 10 <= zoom <= 500:
        raise ValueError("缩放范围为 10% 到 500%。")
    scale = min(1., canvas[0]/source[0], canvas[1]/source[1]) * zoom / 100
    scaled = tuple(max(1, round(s*scale)) for s in source)
    if origin is None:
        origin = tuple(round((c-s)/2) for c, s in zip(canvas, scaled))
    return canvas, tuple(origin), scaled


DIRECTIONS = {"top": ("上方", "Top"), "bottom": ("下方", "Bottom"),
              "left": ("左侧", "Left"), "right": ("右侧", "Right")}


def gaps(canvas, origin, scaled, angle):
    """按画布方向计算留白。斜边以画布角点在照片法线方向的投影判断。"""
    width, height = canvas
    w, h = scaled
    cx, cy = origin[0]+w/2, origin[1]+h/2
    # 将整圈旋转约化到 ±45°，保证上下左右与屏幕方向对应。
    turns = round(angle / 90)
    if turns % 2:
        w, h = h, w
    a = math.radians(angle - turns*90)
    cos, sin = math.cos(a), math.sin(a)
    corners = [(x-cx, y-cy) for x in (0, width) for y in (0, height)]
    horizontal = [x*cos + y*sin for x, y in corners]
    vertical = [y*cos - x*sin for x, y in corners]
    distances = {"top": -min(vertical)-h/2, "bottom": max(vertical)-h/2,
                 "left": -min(horizontal)-w/2, "right": max(horizontal)-w/2}
    return {key: distance / (height if key in ("top", "bottom") else width)
            for key, distance in distances.items() if distance > .5}


def prompt_text(canvas, origin, scaled, angle, preset, english, notes, directions=None, single=False):
    width, height = canvas
    x, y = origin
    w, h = scaled
    divisor = math.gcd(width, height)
    ratio = f"{width//divisor}:{height//divisor}"
    center = f"({(x+w/2)/width:.2%}, {(y+h/2)/height:.2%})"
    dimensions = f"{w/width:.2%} × {h/height:.2%}"
    margins = gaps(canvas, origin, scaled, angle)
    directions = directions or {}
    if english:
        base = "Edit the attached composition guide directly." if single else (
            "Edit image 1 (the composition guide) directly. Use image 2 only for photographic detail.")
        lines = [base + f" Keep the entire {ratio} canvas. Target {width} × {height} px or the highest supported resolution at that ratio.",
                 f"Lock the visible photograph in place. Center from top left: {center}. Width × height before rotation: {dimensions} of the canvas. Do not zoom, recenter or crop."]
    else:
        base = "请直接编辑上传的构图参考图。" if single else (
            "请直接编辑图一（构图参考图）。图二仅供参考原片细节，构图以图一为准。")
        lines = [base + f"保留完整的 {ratio} 画布，目标 {width} × {height} 像素，使用该比例下支持的最高分辨率。",
                 f"锁定画布内已有照片。中心距左边、上边分别为 {center}，旋转前宽高占比为 {dimensions}。禁止放大主体、自动居中或重新裁切。"]
    if angle:
        direction = ("顺时针", "clockwise") if angle > 0 else ("逆时针", "counterclockwise")
        lines.append(f"Keep the existing {abs(angle):.1f}° {direction[1]} rotation. Do not straighten or rotate again."
                     if english else f"保持现有的{direction[0]}旋转 {abs(angle):.1f}°，不要扶正或再次旋转。")
    if margins:
        if len(margins) == 4:
            lines.append("Extend all four sides and corners. First ensure new content above AND below the photo. A horizontal-only expansion is incomplete."
                         if english else "必须向上、下、左、右四个方向扩图，连通四角。优先保证顶部和底部都有新增内容，不能只补左右。")
        lines.append(f"Fill only the blue-gray ({FILL}) placeholders outside the photo, following its exact outline."
                     if english else f"沿照片的实际轮廓，只填充外侧蓝灰色（{FILL}）占位区域。")
        for key, fraction in margins.items():
            label = DIRECTIONS[key][int(english)]
            if angle % 90:
                region = "follow the slanted edge and fill the visible gap" if english else "沿斜边补齐可见留白"
            else:
                vertical = key in ("top", "bottom")
                dimension = ("画高", "height") if vertical else ("画宽", "width")
                region = f"{fraction:.2%} of canvas {dimension[1]}" if english else f"补足{dimension[0]}的 {fraction:.2%}"
            detail = directions.get(key, "").strip()
            if not detail and preset == "人像摄影":
                if key == "top":
                    detail = ("Continue any cropped hair and surrounding background above the head." if english
                              else "如发顶被截断，自然延伸头发和上方背景，保持发型与头部比例。")
                elif key == "bottom":
                    detail = ("Continue visible clothing, arms and background below the original edge, preserving the pose."
                              if english else "沿下沿已有的衣物、手臂和背景向下延伸，保持姿态和手指数量。")
            lines.append(f"{label} — {region}  {detail}".rstrip())
        if len(margins) == 4:
            lines.append("Check that both the original top and bottom edges have new content beyond them and the subject is still the same size."
                         if english else "输出前核对原来的上下边缘以外都出现新内容，主体在画面中的大小与构图参考图一致。")
    else:
        lines.append("The canvas is already filled. Preserve the current framing." if english else "画布已铺满，请保留当前取景。")
    lines.append("Match lighting, perspective, depth of field, grain and color. Return one finished photograph without seams, text, frames or watermarks."
                 if english else "延续原片的透视、光照、色调、景深、颗粒感和细节密度。消除接缝和占位色，只输出完整照片，避免文字、边框和水印。")
    lines.extend([PRESETS[preset][int(english)], notes.strip()])
    return "\n\n".join(line for line in lines if line)


def reference_size(canvas, zoom):
    # 参考图跟随缩放，同时限制超大图的像素总量。
    factor = min(zoom/100, math.sqrt(89_000_000/math.prod(canvas)), 100000/max(canvas))
    width, height = (max(1, round(n*factor)) for n in canvas)
    if width*height > 89_000_000:
        height = 89_000_000 // width
    return width, height


def reference(photo, canvas, origin, scaled, angle, zoom=100):
    output = reference_size(canvas, zoom)
    # 同步缩放整个坐标系，保持画面中照片的相对位置和占比。
    factor = min(a/b for a, b in zip(output, canvas))
    origin = tuple((p-c/2)*factor + n/2 for p, c, n in zip(origin, canvas, output))
    scaled = tuple(n*factor for n in scaled)
    # Pillow 需要从画布反查原片坐标，和 Qt 围绕照片中心的正向旋转互逆。
    w, h = scaled
    cx, cy = origin[0]+w/2, origin[1]+h/2
    rad = math.radians(angle)
    cos, sin = round(math.cos(rad), 14), round(math.sin(rad), 14)
    sx, sy = photo.width/w, photo.height/h
    transform = (sx*cos, sx*sin, photo.width/2 - sx*(cx*cos + cy*sin),
                 -sy*sin, sy*cos, photo.height/2 + sy*(cx*sin - cy*cos))
    rgb = photo.convert("RGB")
    if photo.mode == "RGBA":
        rgb.paste("white", (0, 0, *photo.size), ImageOps.invert(photo.getchannel("A")))
    if not angle:
        result = Image.new("RGB", output, FILL)
        left, top = (round(n) for n in origin)
        if w <= output[0] and h <= output[1]:
            size = max(1, round(w)), max(1, round(h))
            result.paste(rgb.resize(size, Image.Resampling.LANCZOS), (left, top))
            return result
    return rgb.transform(output, Image.Transform.AFFINE, transform, Image.Resampling.BICUBIC, fillcolor=FILL)


def export_materials(path, folder, data):
    with Image.open(data.get("clean_path") or path) as src:
        profile = src.info.get("icc_profile") if src.mode in ("RGB", "RGBA") else None
        upright = ImageOps.exif_transpose(src)
        alpha = "A" in upright.getbands() or "transparency" in upright.info
        photo = upright.convert("RGBA" if alpha else "RGB")
    del upright
    if tuple(data["source_size"]) != photo.size:
        raise ValueError("原片尺寸已改变，请重新载入。")
    if data["watermark"] and not data.get("clean_path"):
        from expand_repair import local_model, repair
        side, box, solid = data["watermark"]
        report("STAGE", "正在清理原片水印…")
        data["repair_method"] = repair(photo, side, tuple(box), solid, local_model())
        report("REPAIR", data["repair_method"])
    action = data.get("action", "export")
    if action in ("preview", "original"):
        target = folder / ("preview.png" if action == "preview" else ORIGINAL)
        photo.save(target, icc_profile=profile, compress_level=2)
        return target
    report("STAGE", "正在制作构图参考图…")
    zoom = data.get("zoom", 100)
    guide = reference(photo, tuple(data["canvas"]), tuple(data["origin"]), tuple(data["scaled"]), data["angle"], zoom)
    if action == "reference":
        target = folder / REFERENCE
        guide.save(target, icc_profile=profile, compress_level=2)
        return target
    data.pop("clean_path", None)
    data.pop("action", None)
    data["reference_size"] = guide.size
    folder.mkdir(exist_ok=True, parents=True)
    title = wallpaper_title(path, suffix="GPT扩图")
    with tempfile.TemporaryDirectory(dir=folder, prefix=".materials-") as temp:
        # 先完整写入临时子目录，同名导出自动编号。
        package = Path(temp) / "materials"
        package.mkdir()
        if not data.get("single"):
            photo.save(package / ORIGINAL, icc_profile=profile, compress_level=2)
        guide.save(package / REFERENCE, icc_profile=profile, compress_level=2)
        (package / "扩图提示词.txt").write_text(data["prompt"], encoding="utf-8")
        (package / "构图参数.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return publish(package, folder, title, "")


if __name__ == "__main__":
    try:
        params = json.load(sys.stdin)
        report("RESULT", export_materials(Path(sys.argv[1]), Path(sys.argv[2]), params))
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        sys.exit(1)
