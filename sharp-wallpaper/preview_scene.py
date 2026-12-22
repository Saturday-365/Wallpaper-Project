"""按数据格式读取工作台生成的项目，兼容早期没有画布上限的场景。"""

import base64
from dataclasses import dataclass
import json
import math
from pathlib import Path, PurePosixPath
import re
import zipfile


@dataclass
class Scene:
    title: str
    camera: dict
    strength: int
    points: bytes
    original: bytes = b""
    smoothing: int = 0
    detail: int = 0
    framing: int = 50


def read_original(source, size):
    # 静态图片是可选资源，缺失或损坏时仍可查看三维场景。
    if size > 256 * 1024 * 1024:
        return b""
    try:
        with source() as stream:
            return stream.read(size)
    except (OSError, RuntimeError, zipfile.BadZipFile):
        return b""


def read_scene(manifest, stream, fallback, cancelled):
    raw = manifest.read(65537)
    if len(raw) > 65536:
        raise ValueError("项目描述过大。")
    project = json.loads(raw)
    if not isinstance(project, dict) or project.get("type") != "web":
        raise ValueError("请选择工作台导出的网页壁纸。")
    # 只解析生成器写入的相机和 Base64 数据，不执行所选作品中的脚本。
    header = re.fullmatch(rb"loadSharpScene\((\{[^\n]+\}),(\d{1,10}),\[\s*", stream.readline(8192))
    if not header:
        raise ValueError("无法识别此空间壁纸的场景格式。")
    camera = json.loads(header[1])
    for key in ("width", "height", "fx", "fy", "cx", "cy", "nearDepth"):
        v = camera.get(key)
        if type(v) not in (float, int) or not math.isfinite(v) or (key not in ("cx", "cy") and v <= 0):
            raise ValueError("场景相机参数无效。")
    pixels = camera.get("maxPixels", 1920 * 1080)
    if not all(type(v) is int and 0 < v <= 2**31 - 1 for v in (camera["width"], camera["height"], pixels)):
        raise ValueError("场景尺寸无效。")
    camera["maxPixels"] = min(pixels, camera["width"] * camera["height"])
    length = int(header[2])
    if length <= 0 or length % 40 or length > 256 * 1024 * 1024:
        raise ValueError("场景数据大小不受支持。")
    data = bytearray()
    while not cancelled():
        line = stream.readline(2 * 1024 * 1024).strip()
        if line == b"]);":
            break
        chunk = line.removesuffix(b",")
        if len(chunk) <= 2 or not chunk.startswith(b'"') or not chunk.endswith(b'"'):
            raise ValueError("场景数据缺失或格式错误。")
        data.extend(base64.b64decode(chunk[1:-1], validate=True))
        if len(data) > length:
            raise ValueError("场景数据长度错误。")
    else:
        raise InterruptedError
    if len(data) != length:
        raise ValueError("场景数据不完整。")
    if camera.pop("backgroundPoints", 0):
        # 旧补全点把 Z 方差写为负数，原生点的 X 方差符号曾被借作离群标记。
        points = bytearray()
        for offset in range(0, length, 40):
            if not data[offset + 35] & 0x80:
                data[offset + 15] &= 0x7F
                points.extend(data[offset:offset + 40])
        if not points:
            raise ValueError("旧场景缺少原生高斯点。")
        data = points
        camera.pop("floatingPoints", None)
    properties = project.get("general", {}).get("properties", {})

    def slider(key, default):
        item = properties.get(key)
        try:
            return max(0, min(100, int(item["value"])))
        except (TypeError, KeyError, ValueError, OverflowError):
            return default

    # 旧作品初次预览保持原有覆盖范围，也可在工作台临时试调。
    return Scene(str(project.get("title") or fallback), camera, slider("parallax", 50),
                 bytes(data), smoothing=slider("smoothing", 0), detail=slider("detail", 0),
                 framing=slider("framing", 50))


def load_scene(path, cancelled=lambda: False):
    path = Path(path)
    if path.is_file() and path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            # 直接读归档条目，兼容有一层作品目录或项目文件平铺的 ZIP。
            projects = [p for p in archive.namelist() if PurePosixPath(p).name == "project.json"]
            if len(projects) != 1:
                raise ValueError("ZIP 中应包含一个壁纸项目。")
            scene = str(PurePosixPath(projects[0]).with_name("scene.js"))
            if scene not in archive.namelist():
                raise ValueError("ZIP 中缺少 scene.js。")
            with archive.open(projects[0]) as manifest, archive.open(scene) as stream:
                result = read_scene(manifest, stream, path.stem, cancelled)
            original = str(PurePosixPath(scene).with_name("original.png"))
            if original in archive.namelist() and not cancelled():
                result.original = read_original(lambda: archive.open(original), archive.getinfo(original).file_size)
            return result
    folder = path if path.is_dir() else path.parent
    if not path.is_dir() and path.name.lower() not in ("project.json", "index.html"):
        raise ValueError("请选择项目文件夹、project.json、index.html 或导出的 ZIP。")
    with (folder / "project.json").open("rb") as manifest, (folder / "scene.js").open("rb") as stream:
        result = read_scene(manifest, stream, folder.name, cancelled)
    original = folder / "original.png"
    if original.is_file() and not cancelled():
        result.original = read_original(lambda: original.open("rb"), original.stat().st_size)
    return result
