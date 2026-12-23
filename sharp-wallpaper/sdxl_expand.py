"""本地 SDXL 扩图。仅在扩图子进程中载入独立的生成式推理依赖。"""

import math
import os
import secrets
import sys

from PIL import Image

from export_wallpaper import USER_DATA, report


ROOT = USER_DATA / "sdxl" / "v1"
DEFAULT_PROMPT = ("realistic photograph, continuous detailed background, matching the existing surroundings, "
                  "consistent perspective, natural light and shadows, seamless photographic composition")
NEGATIVE = ("extra people, duplicate person, extra face, extra hands, repeated objects, borders, collage, "
            "frame, split image, text, watermark, illustration, artifacts, low quality")


def model_rect(photo_size, size, offset, canvas):
    dim = tuple(max(1, round(length * target / full)) for length, target, full in zip(photo_size, canvas, size))
    xy = tuple(min(target-length, round(pos * target / full))
               for target, length, pos, full in zip(canvas, dim, offset, size))
    return dim, xy


def model_layout(photo_size, size, offset):
    scale = min(math.sqrt(1048576 / math.prod(size)), 1536 / max(size))
    canvas = tuple(max(256, round(length * scale / 64) * 64) for length in size)
    dim, xy = model_rect(photo_size, size, offset, canvas)
    if min(dim) < 48 or min(photo_size) < 2:
        raise ValueError("画布内的照片太少，请放大照片或将它移回画布。")
    return canvas, dim, xy


def prepare(photo, size, offset):
    # 只在一次推理所需的低分辨率上做遮罩，两侧同时生成，共用整张照片的上下文。
    canvas, dim, xy = model_layout(photo.size, size, offset)
    rgb = Image.new("RGB", canvas, (127, 127, 127))
    rgb.paste(photo.convert("RGB").resize(dim, Image.Resampling.LANCZOS), xy)
    mask = Image.new("L", canvas, 255)
    left, top = xy
    right, bottom = left + dim[0], top + dim[1]
    mask.paste(0, (left + (5 if left else 0), top + (5 if top else 0),
                   right - (5 if right < canvas[0] else 0), bottom - (5 if bottom < canvas[1] else 0)))
    return rgb, mask


def background_guide(rgb, mask):
    """四边均有留白时，用边缘颜色引导起始画面，降低生成画框的概率。"""
    import numpy as np
    from PIL import ImageFilter, ImageOps

    left, top, right, bottom = ImageOps.invert(mask).getbbox()
    margins = left, top, rgb.width-right, rgb.height-bottom
    if min(margins) < 12:
        return rgb, 1.
    patch = rgb.crop((left, top, right, bottom))
    padded = np.pad(np.asarray(patch), ((top, margins[3]), (left, margins[2]), (0, 0)), mode="edge")
    # 远处仅保留大致的冷暖和明暗，避免把边缘像素拉成贯穿画面的条带。
    base = Image.fromarray(padded)
    dy, dx = np.ogrid[:rgb.height, :rgb.width]
    distance = np.hypot(dx - dx.clip(left, right-1), dy - dy.clip(top, bottom-1))
    blend = Image.fromarray((distance * 2).clip(0, 255).astype(np.uint8))
    guide = Image.composite(base.filter(ImageFilter.GaussianBlur(100)),
                            base.filter(ImageFilter.GaussianBlur(14)), blend)
    guide.paste(patch, (left, top))
    return guide, .9


def match_color(photo, generated, size, offset):
    """在模型分辨率估计各边的低频色差，校正延伸到画布尽头。"""
    import numpy as np
    from scipy.ndimage import gaussian_filter, gaussian_filter1d

    (w, h), (x, y) = model_rect(photo.size, size, offset, generated.size)
    if min(w, h) < 48:
        return generated
    pixels = np.asarray(generated, dtype=np.float32).copy()
    reference = photo.resize((w, h), Image.Resampling.LANCZOS).convert("RGB")
    original = np.asarray(reference, dtype=np.float32)
    difference = original - pixels[y:y+h, x:x+w]
    difference = gaussian_filter(difference, (3, 3, 0))
    correction = np.zeros_like(pixels)

    def side(strip, inside, outside, target):
        if not target.size:
            return
        # 略过遮罩重绘带，降低内容错位、极端明暗差的影响。
        depth = min(88, strip.shape[0]//2)
        samples = strip[12:depth, 10:-10]
        median = np.median(samples, axis=0)
        deviation = np.abs(samples - median).mean(axis=(0, 2))
        confidence = np.clip(1 - deviation / 22, 0, 1)
        confidence *= np.clip((52 - np.abs(median).max(axis=1)) / 30, 0, 1)
        base = np.median(median, axis=0)
        local = (.65*median + .35*base) * confidence[:, None]
        curve = gaussian_filter1d(local, 22, axis=0).clip(-24, 24)
        curve = np.pad(curve, ((10, 10), (0, 0)), mode="edge")
        # 已知区受去噪约束，可能很准而外侧仍偏色。只比较近处材质连续的段落。
        if len(outside) >= 32:
            inner = inside[2:18]
            outer = outside[5:21]
            near = np.median(outer, axis=0)
            residual = np.median(inner, axis=0) - near - curve
            drift = np.abs(np.median(outside[21:48], axis=0) - near).max(axis=1)
            spread = np.maximum(inner.std(axis=0), outer.std(axis=0)).mean(axis=1)
            trust = np.clip((32 - np.abs(residual).max(axis=1))/16, 0, 1)
            trust *= np.clip((28 - drift)/20, 0, 1) * np.clip((24 - spread)/16, 0, 1)
            smooth = gaussian_filter1d(residual * trust[:, None], 24, axis=0)
            curve += .85 * smooth.clip(-16, 16)
        target += curve

    side(difference, original, pixels[:y, x:x+w][::-1], correction[:y, x:x+w])
    side(difference[::-1], original[::-1], pixels[y+h:, x:x+w], correction[y+h:, x:x+w])
    across = difference.transpose(1, 0, 2)
    horizontal = original.transpose(1, 0, 2)
    left = pixels[y:y+h, :x].transpose(1, 0, 2)
    right = pixels[y:y+h, x+w:].transpose(1, 0, 2)
    side(across, horizontal, left[::-1], correction[y:y+h, :x].transpose(1, 0, 2))
    side(across[::-1], horizontal[::-1], right, correction[y:y+h, x+w:].transpose(1, 0, 2))
    # 角落按到两条边的距离插值，避免生成区出现新的分界线。
    for row, dy in ((y, -1), (y+h-1, 1)):
        rows = np.arange(row+dy, -1 if dy < 0 else generated.height, dy)
        for col, dx in ((x, -1), (x+w-1, 1)):
            cols = np.arange(col+dx, -1 if dx < 0 else generated.width, dx)
            if not len(rows) or not len(cols):
                continue
            a = np.abs(rows-row)[:, None]
            b = np.abs(cols-col)[None, :]
            ratio = (a/(a+b))[..., None]
            correction[np.ix_(rows, cols)] = (ratio * correction[row+dy, col]
                                              + (1-ratio) * correction[row, col+dx])
    pixels += correction
    return Image.fromarray(pixels.round().clip(0, 255).astype(np.uint8))


def trim_reflected_lines(image, photo, offset):
    """原片边缘若有单像素亮线或暗线，阻止镜像接缝将它加倍。"""
    import numpy as np
    from scipy.ndimage import gaussian_filter1d

    x, y = offset
    w, h = photo.size
    if min(w, h) < 4:
        return

    def check(box, target, axis, reverse):
        # 只读取原片边缘三列或三行，兼顾大图内存占用。
        patch = photo.crop(box)
        strip = np.asarray(patch.convert("RGB"), dtype=np.float32)
        values = np.moveaxis(strip, axis, 0).mean(axis=2)
        edge, near, inner = values[::-1] if reverse else values
        jump = edge-near
        if abs(np.median(jump)) < 10 or np.mean(np.abs(jump) > 4*np.abs(near-inner)+3) < .7:
            return
        middle = (1, 0, 2, h) if axis == 1 else (0, 1, w, 2)
        image.paste(patch.crop(middle), target)
        # 异常边线也会使前面的曝光匹配偏亮。用靠内一行作基准，消除外侧的残余光晕。
        start = target[0] if axis == 1 else target[1]
        limit = image.width if axis == 1 else image.height
        depth = min(192, limit-start if reverse else start+1, min(w, h)//6)
        if depth < 32:
            return
        low = start if reverse else start-depth+1
        area = (low, y, low+depth, y+h) if axis == 1 else (x, low, x+w, low+depth)
        pixels = np.array(image.crop(area), dtype=np.float32)
        rows = np.moveaxis(pixels, axis, 0)[..., :3]
        if not reverse:
            rows = rows[::-1]
        sample = rows[depth//5:depth//2]
        bias = rows[0] - np.median(sample, axis=0)
        trust = np.clip(1 - sample.std(axis=0).mean(axis=1)/15, 0, 1)
        trust *= np.clip((42 - np.abs(bias).max(axis=1))/20, 0, 1)
        correction = gaussian_filter1d(bias * trust[:, None], 12, axis=0)
        ramp = np.linspace(0, 1, depth)
        weight = np.minimum(1, ramp*5) * np.minimum(1, (1-ramp)*1.8)
        rows += correction.clip(-20, 20) * weight[:, None, None]
        image.paste(Image.fromarray(pixels.round().clip(0, 255).astype(np.uint8)), area)

    if x:
        check((0, 0, 3, h), (x-1, y), 1, False)
    if x+w < image.width:
        check((w-3, 0, w, h), (x+w, y), 1, True)
    if y:
        check((0, 0, w, 3), (x, y-1), 0, False)
    if y+h < image.height:
        check((0, h-3, w, h), (x, y+h), 0, True)


def composite(photo, generated, size, offset):
    import numpy as np
    from scipy.ndimage import gaussian_filter1d

    image = generated.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    # 在新增区域做多尺度颜色匹配。沿周长滤波使四条边在角落也能连续衔接。
    original = photo.convert("RGB")
    x, y = offset
    w, h = original.size
    if min(w, h) < 2:
        raise ValueError("原片尺寸过小。")

    def perimeter(src):
        return np.concatenate([
            np.asarray(src.crop((0, 0, w-1, 1)))[0],
            np.asarray(src.crop((w-1, 0, w, h-1)))[:, 0],
            np.asarray(src.crop((1, h-1, w, h)))[0, ::-1],
            np.asarray(src.crop((0, 1, 1, h)))[::-1, 0],
        ]).astype(np.float32)

    # 用对数亮度传递曝光差。暗衣服遇到明亮生成区时，直接做减法会形成纯黑条带。
    def tone(values):
        return np.log(values + 4.)

    error = tone(perimeter(original)) - tone(perimeter(image.crop((x, y, x+w, y+h))))
    band = min(384, max(16, min(w, h)//4))
    feather = min(w-1, h-1, 48, max(4, min(w, h)//48))

    def reflected(coords, limit):
        indices = np.where(coords < 0, -coords-1, np.where(coords >= limit, 2*limit-1-coords, coords))
        return indices.clip(0, limit-1)

    levels = []
    for sigma in (2, 12, 48):
        low = gaussian_filter1d(error, sigma, axis=0, mode="wrap")
        levels.append((error-low, sigma))
        error = low
    levels.append((error, band/2.5))
    # 分块只处理四周，控制高分辨率画布的中间内存。
    for left, top, right, bottom in [(x-band, y-band, x+w+band, y), (x-band, y+h, x+w+band, y+h+band),
                                     (x-band, y, x, y+h), (x+w, y, x+w+band, y+h)]:
        left, right = max(left, 0), min(right, size[0])
        if right <= left:
            continue
        for row in range(max(top, 0), min(bottom, size[1]), 64):
            stop = min(row+64, bottom, size[1])
            box = (left, row, right, stop)
            dy, dx = np.ogrid[row-y:stop-y, left-x:right-x]
            u, v = dx.clip(0, w-1), dy.clip(0, h-1)
            distance = np.hypot(dx-u, dy-v).astype(np.float32) - 1
            index = np.where(v == 0, u, np.where(u == w-1, w-1+v,
                             np.where(v == h-1, 2*(w-1)+h-1-u, -v)))
            pixels = tone(np.asarray(image.crop(box), dtype=np.float32))
            for values, radius in levels:
                weight = np.exp(-distance/radius) * np.clip(2-2*distance/band, 0, 1)
                pixels += values[index] * weight[..., None]
            pixels = (np.exp(pixels) - 4.).clip(0, 255)
            # 解码器有时在遮罩边界产生亮线。只在外侧窄带延续原片纹理，四角同时反射两轴。
            if distance.min() < feather:
                i, j = reflected(dx, w), reflected(dy, h)
                patch = original.crop((int(i.min()), int(j.min()), int(i.max()+1), int(j.max()+1)))
                edge = np.asarray(patch)[j-j.min(), i-i.min()]
                t = np.minimum(distance / feather, 1.)
                pixels = edge + (pixels-edge) * (t*t*(3.-2.*t))[..., None]
            image.paste(Image.fromarray(pixels.round().astype(np.uint8)), box)
    if photo.mode == "RGBA":
        image = image.convert("RGBA")
    trim_reflected_lines(image, photo, offset)
    image.paste(photo, offset)
    return image


def generate(photo, size, offset, device, prompt, seed, progress, root=ROOT, steps=28, profile=None):
    cuda = device == "cuda"
    # 关闭联网查询和遥测。照片、提示词、种子仅传给本机模型。
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      DO_NOT_TRACK="1", HF_HOME=str(root / "cache"))
    sys.path.insert(0, str(root / "lib"))
    if cuda:
        sys.path.insert(0, str(root / "cuda"))
    import torch
    from diffusers import StableDiffusionXLInpaintPipeline

    if cuda and not torch.cuda.is_available():
        raise RuntimeError("CUDA 不可用。请检查 NVIDIA 驱动和扩图库，或手动选择 CPU。")
    if not cuda:
        torch.set_num_threads(min(8, os.cpu_count() or 1))
    progress.update(5, "正在载入 SDXL 扩图模型")
    working = photo
    if profile:
        from io import BytesIO
        from PIL import ImageCms
        try:
            source_profile = ImageCms.ImageCmsProfile(BytesIO(profile))
            srgb = ImageCms.createProfile("sRGB")
            working = ImageCms.profileToProfile(photo.convert("RGB"), source_profile, srgb)
        except (OSError, ImageCms.PyCMSError):
            report("STAGE", "原片色彩配置无法转换，使用原始 RGB 值")
            profile = None
    rgb, mask = prepare(working, size, offset)
    rgb, strength = background_guide(rgb, mask)
    pipe = StableDiffusionXLInpaintPipeline.from_pretrained(
        str(root / "model"), variant="fp16", torch_dtype=torch.float16 if cuda else torch.float32,
        local_files_only=True, use_safetensors=True, add_watermarker=False)
    pipe.set_progress_bar_config(disable=True)
    if cuda:
        # 12 GB 显存下分次载入编码器、去噪网络和解码器。
        pipe.enable_model_cpu_offload()
        pipe.enable_vae_tiling()
    seed = secrets.randbelow(2**31) if seed is None else seed
    report("DEVICE", f"SDXL · {device.upper()} · 种子 {seed}")

    noise = None

    def update(pipe, step, timestep, values):
        # 每一步将已知区域拉回同一噪声等级，限制重绘模型自行改变室内光线和人物颜色。
        nonlocal noise
        z = values["latents"]
        if noise is None:
            noise = torch.randn(z.shape, generator=torch.Generator().manual_seed(seed), dtype=z.dtype).to(z.device)
        sigma = pipe.scheduler.sigmas[pipe.scheduler.step_index].to(z)
        known = values["masked_image_latents"][:1] + noise*sigma
        values["latents"] = torch.lerp(known, z, values["mask"][:1])
        total = pipe.num_timesteps
        progress.update(10 + 76*(step+1)//total, f"SDXL · 生成画面 {step+1}/{total}")
        return values

    progress.update(9, "正在编码原片和扩图范围")
    description = (prompt.strip() + ", " if prompt.strip() else "") + DEFAULT_PROMPT
    result = pipe(prompt=description, negative_prompt=NEGATIVE, image=rgb, mask_image=mask,
                  width=rgb.width, height=rgb.height, strength=strength, guidance_scale=4.5,
                  num_inference_steps=steps, generator=torch.Generator(device="cpu").manual_seed(seed),
                  callback_on_step_end=update,
                  callback_on_step_end_tensor_inputs=["latents", "mask", "masked_image_latents"]).images[0]
    progress.update(87, "正在匹配扩展区域的亮度和色调")
    result = match_color(working, result, size, offset)
    if profile:
        result = ImageCms.profileToProfile(result, srgb, source_profile)
    progress.update(89, "正在融合边缘并恢复原始像素")
    return composite(photo, result, size, offset)
