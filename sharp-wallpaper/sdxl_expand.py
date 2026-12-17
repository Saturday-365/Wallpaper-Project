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


def prepare(photo, size, offset):
    # 只在一次推理所需的低分辨率上做遮罩，两侧同时生成，共用整张照片的上下文。
    scale = min(math.sqrt(1048576 / math.prod(size)), 1536 / max(size))
    canvas = tuple(max(256, round(length * scale / 64) * 64) for length in size)
    dim = tuple(max(1, round(length * target / full)) for length, target, full in zip(photo.size, canvas, size))
    xy = tuple(min(target-length, round(pos * target / full))
               for target, length, pos, full in zip(canvas, dim, offset, size))
    if min(dim) < 48:
        raise ValueError("原图在目标画布中占比太小，请先缩小扩图范围。")
    rgb = Image.new("RGB", canvas, (127, 127, 127))
    rgb.paste(photo.convert("RGB").resize(dim, Image.Resampling.LANCZOS), xy)
    mask = Image.new("L", canvas, 255)
    left, top = xy
    right, bottom = left + dim[0], top + dim[1]
    mask.paste(0, (left + (5 if left else 0), top + (5 if top else 0),
                   right - (5 if right < canvas[0] else 0), bottom - (5 if bottom < canvas[1] else 0)))
    return rgb, mask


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
    image.paste(photo, offset)
    return image


def generate(photo, size, offset, device, prompt, seed, progress, root=ROOT, steps=28):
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
    rgb, mask = prepare(photo, size, offset)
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
        progress.update(10 + 76*(step+1)//steps, f"SDXL · 生成画面 {step+1}/{steps}")
        return values

    progress.update(9, "正在编码原片和扩图范围")
    description = (prompt.strip() + ", " if prompt.strip() else "") + DEFAULT_PROMPT
    result = pipe(prompt=description, negative_prompt=NEGATIVE, image=rgb, mask_image=mask,
                  width=rgb.width, height=rgb.height, strength=1., guidance_scale=4.5,
                  num_inference_steps=steps, generator=torch.Generator(device="cpu").manual_seed(seed),
                  callback_on_step_end=update,
                  callback_on_step_end_tensor_inputs=["latents", "mask", "masked_image_latents"]).images[0]
    progress.update(89, "正在融合边缘并恢复原始像素")
    return composite(photo, result, size, offset)
