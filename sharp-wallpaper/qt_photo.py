"""照片预览的读取、版本检查及跨页复用。"""

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QThread
from PySide6.QtGui import QImage, QPixmap

from expand_repair import corner, detect


def stamp(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ino


def decode_preview(path, corners):
    # 预览与后端使用同一套 EXIF 方向约定。只将缩略图送往 Qt 画布。
    with Image.open(path) as src:
        if src.format not in {"JPEG", "PNG"}:
            raise ValueError("请选择 JPG 或 PNG 照片。")
        upright = ImageOps.exif_transpose(src)
        width, height = upright.size
        if min(width, height) >= 128:
            for side in ("left", "right"):
                patch = upright.crop(corner(upright, side))
                corners[side] = patch.resize((480, 208), Image.Resampling.LANCZOS).convert("RGB")
        upright.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        rgba = upright.convert("RGBA")
        rgb = Image.new("RGB", rgba.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        image = QImage(rgb.tobytes(), rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
        return image.copy(), width, height


@dataclass(frozen=True)
class Photo:
    path: Path
    version: tuple
    pixmap: QPixmap
    size: tuple
    corners: dict
    candidates: dict

    def matches(self, other):
        return other is not None and self.path == other.path and self.version == other.version

    def current(self):
        try:
            return stamp(self.path) == self.version
        except OSError:
            return False


def decode(path):
    version = stamp(path)
    corners = {}
    image, width, height = decode_preview(path, corners)
    # 检测只处理两个 480 × 208 的角落副本，在读取线程预先完成。
    candidates = {side: (box, False) for side, patch in corners.items() if (box := detect(patch))}
    return version, image, (width, height), corners, candidates


def make_photo(path, decoded):
    # 包括线程已经完成但主线程尚未取走结果的时间。
    version, image, size, corners, candidates = decoded
    if stamp(path) != version:
        raise ValueError("载入期间照片已更改，请重新选择。")
    return Photo(path, version, QPixmap.fromImage(image), size, corners, candidates)


def load_photo(path):
    path = Path(path).resolve()
    return make_photo(path, decode(path))


class PhotoReader(QThread):
    """后台只操作 PIL 与独立的 QImage，QPixmap 在主线程创建。"""

    def __init__(self, page, path):
        super().__init__(page)
        self.path = Path(path)
        self.error = None

    def run(self):
        try:
            self.path = self.path.resolve()
            self.decoded = decode(self.path)
        except Exception as exc:
            self.error = str(exc) or "无法读取照片"

    def result(self):
        if self.error:
            raise ValueError(self.error)
        return make_photo(self.path, self.decoded)
