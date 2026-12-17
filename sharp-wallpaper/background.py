"""在导出阶段估计遮挡范围，补绘离线播放所需的背景高斯层。"""

import base64
import json

import numpy as np
from PIL import Image
from scipy import ndimage as nd

from inpaint import Inpaint
from preview_scene import read_scene


GRID = 768
POINT = np.dtype([("xyz", "<f4", (3,)), ("cov", "<f4", (6,)), ("rgba", "u1", (4,))])


def project(points, camera):
    xyz = points["xyz"]
    depth = xyz[:, 2]
    x = (xyz[:, 0] / depth * camera["fx"] + camera["cx"]) * (GRID / camera["width"])
    y = (xyz[:, 1] / depth * camera["fy"] + camera["cy"]) * (GRID / camera["height"])
    inv = camera["nearDepth"] / depth
    valid = (x >= 0) & (y >= 0) & (x < GRID) & (y < GRID) & (inv < 4)
    index = y[valid].astype(int) * GRID + x[valid].astype(int)
    alpha = (points["rgba"][valid, 3].astype(np.float32) / 255) ** 2

    def splat(values):
        total = np.bincount(index, weights=values, minlength=GRID**2)
        return nd.gaussian_filter(total.reshape(GRID, GRID).astype(np.float32), 1.2)

    weight = splat(alpha)
    depth = splat(alpha * inv[valid]) / np.maximum(weight, .001)
    return nd.median_filter(depth, 3), weight, inv, valid, index


def separation(depth, weight):
    # 只统计跨越窄边缘的深度跳变，避免把连续斜面划成许多条带。
    low = nd.minimum_filter(depth, 9)
    high = nd.maximum_filter(depth, 9)
    jump = high - low
    edges = (jump > np.maximum(.105, high * .21)) & (nd.minimum_filter(weight, 9) > .06)
    if edges.sum() < 100:
        return []
    # 选择能解释最多断层的位置，再从未覆盖的断层中选择次要深度层。
    layers = []
    for _ in range(3):
        a, b = low[edges], high[edges]
        if len(a) < 100:
            break
        candidates = np.linspace(.05, min(3.9, float(b.max())), 80)
        score = np.array([np.minimum(t - a, b - t).clip(min=0).sum() for t in candidates])
        cut = float(candidates[score.argmax()])
        matching = edges & (low < cut) & (high > cut)
        if matching.sum() < 100:
            break
        layers.append((cut, matching))
        edges &= ~nd.maximum_filter(matching, 15)
    return layers


def background_points(camera, mask, inv_bg, inv_fg, rgb, opacity):
    y, x = np.nonzero(mask)
    points = np.zeros(len(x), dtype=POINT)
    z = camera["nearDepth"] / inv_bg[mask]
    points["xyz"][:, 0] = ((x+.5)*camera["width"]/GRID - camera["cx"]) * z / camera["fx"]
    points["xyz"][:, 1] = ((y+.5)*camera["height"]/GRID - camera["cy"]) * z / camera["fy"]
    points["xyz"][:, 2] = z
    points["cov"][:, 0] = (.85 * z * camera["width"] / (camera["fx"] * GRID)) ** 2
    points["cov"][:, 3] = (.85 * z * camera["height"] / (camera["fy"] * GRID)) ** 2
    # 合成片是朝向相机的薄片，用不可能为负的轴向方差标记，并记录遮挡它的前景逆深度。
    points["cov"][:, 5] = -inv_fg[mask]
    points["rgba"][:, :3] = rgb[mask]
    points["rgba"][:, 3] = np.rint(opacity[mask] * 245).astype(np.uint8)
    return points


def build_layers(data, camera, photo, predict):
    points = np.frombuffer(data, POINT)
    depth, weight, inv, valid, index = project(points, camera)
    focal = max(.026 * camera["fx"] / camera["width"], .018 * camera["fy"] / camera["height"])
    image = photo.resize((GRID, GRID), Image.Resampling.LANCZOS).convert("RGB")
    rgb = np.asarray(image)
    nearby = nd.gaussian_filter(rgb.astype(np.float32), (1.5, 1.5, 0))
    contrast = np.max(nd.maximum_filter(nearby, (9, 9, 1)) -
                      nd.minimum_filter(nearby, (9, 9, 1)), axis=2)
    patches, order = [], []
    covered = np.zeros_like(depth, bool)
    suspect = np.zeros(len(index), bool)
    for cut, edge in separation(depth, weight):
        front = nd.maximum_filter(depth, 5) > cut
        front = nd.minimum_filter(front, 5)
        # 外扩掩码排除发丝颜色。用最近的可靠远景给新增点赋深度。
        holes = nd.maximum_filter(front, 13)
        distance, nearest = nd.distance_transform_edt(holes, return_indices=True)
        far = nd.gaussian_filter(depth, 1.4)[tuple(nearest)]
        close = nd.maximum_filter(depth, 11)
        spread = close - far
        reach = np.clip(spread * GRID * focal * 1.5 + 10, 10, 70)
        amount = np.minimum(np.clip((reach-distance)/4, 0, 1), np.clip(distance/4, 0, 1))
        band = (front | nd.maximum_filter(front, 7)) & (amount > 0) & ~covered
        band &= (spread > .09) & (far > .03) & (weight[tuple(nearest)] > .05)
        band &= nd.distance_transform_edt(~edge) <= reach
        if band.sum() < 50 or holes.mean() > .985:
            continue
        # 只让补图模型看见前景之外的内容，补出的颜色只写到可露出的边带。
        tile = image.resize((512, 512), Image.Resampling.LANCZOS)
        mask = Image.fromarray(holes.astype(np.uint8)*255).resize(tile.size, Image.Resampling.NEAREST)
        filled = predict(tile, mask).resize(image.size, Image.Resampling.BICUBIC)
        # 约束模型在纯色背景上猜出的深色轮廓。窗格等高反差区域保留模型的结构延伸。
        anchor = nd.gaussian_filter(nearby[tuple(nearest)], (2, 2, 0))
        confidence = np.clip((40 - contrast[tuple(nearest)]) / 32, 0, 1)
        confidence *= np.clip((26 - distance) / 18, 0, 1)
        confidence = nd.gaussian_filter(confidence, 2)[:, :, None]
        generated = np.asarray(filled, dtype=np.float32)
        colors = np.rint(generated + confidence * (anchor-generated)).clip(0, 255).astype(np.uint8)
        # 栏杆、窗格等细线后面可能有多个深度。低置信区域只少量加入补色，避免整条替换。
        inconsistency = np.max(np.abs(generated-anchor), axis=2)
        risk = np.maximum(contrast[tuple(nearest)] / 85, inconsistency / 62)
        agreement = np.clip(1.25 - risk, .04, 1.)
        depth_support = np.clip((spread - .16) / .40, .04, 1.)
        amount *= nd.gaussian_filter(agreement * depth_support, 2)
        band &= amount > .025
        if band.sum() < 50:
            continue
        patches.append(background_points(camera, band, far, close, colors, amount))
        # 绘制优先级略高于原模型中不稳定的远景，实际移动始终按远景深度投影。
        order.append((far + .42 * spread)[band])
        covered |= band
        outside = ~front & nd.maximum_filter(edge, 27)
        mismatch = np.max(np.abs(points["rgba"][valid, :3].astype(np.int16) - rgb.reshape(-1, 3)[index]), axis=1)
        reliable = nd.maximum_filter(amount, 15) > .25
        suspect |= (outside & reliable).ravel()[index] & (inv[valid] > cut) & (mismatch > 45)
    if not patches:
        return data, 0, 0
    # 保持原高斯之间的绘制顺序。标记飘在背景上的离群点，中心视角仍照常绘制。
    originals = points.copy()
    bad = np.flatnonzero(valid)[suspect]
    originals["cov"][bad, 0] *= -1
    merged = np.concatenate([originals, *patches])
    sort_key = np.concatenate([inv, *order])
    result = merged[np.argsort(sort_key, kind="stable")]
    return result.tobytes(), len(result)-len(points), len(bad)


def add_background(project, model, device, progress):
    scene_file = project / "scene.js"
    with (project / "project.json").open("rb") as manifest, scene_file.open("rb") as stream:
        scene = read_scene(manifest, stream, project.name, lambda: False)
    engine = None

    def paint(image, mask):
        nonlocal engine
        if engine is None:
            engine = Inpaint(model, device, lambda text: progress.update(95, text))
        progress.update(95, f"{engine.backend} · 正在补全前景遮住的背景")
        return engine(image, mask)

    with Image.open(project / "original.png") as photo:
        data, extra, marked = build_layers(scene.points, scene.camera, photo, paint)
    if extra:
        scene.camera.update(backgroundPoints=extra, floatingPoints=marked)
        header = json.dumps(scene.camera, separators=(",", ":"))
        with scene_file.open("wb") as stream:
            stream.write(f"loadSharpScene({header},{len(data)},[\n".encode("ascii"))
            chunk = 40 * 16384
            for start in range(0, len(data), chunk):
                if start:
                    stream.write(b",\n")
                stream.write(b'"' + base64.b64encode(data[start:start+chunk]) + b'"')
            stream.write(b"\n]);\n")
    return extra, engine.backend if engine else None
