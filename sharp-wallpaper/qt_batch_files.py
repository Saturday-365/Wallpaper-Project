"""批量导入及预览。仅在工作线程读取文件，主线程接收缩略图。"""

from pathlib import Path
import os

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage


def discover(paths):
    for path in paths:
        p = Path(path)
        if p.is_dir():
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted((n for n in dirs if not (Path(root) / n).is_junction()), key=str.casefold)
                for name in sorted(files, key=str.casefold):
                    if Path(name).suffix.lower() in (".jpg", ".jpeg", ".png"):
                        yield Path(root) / name
        elif p.suffix.lower() in (".jpg", ".jpeg", ".png"):
            yield p


class Scan(QRunnable):
    def __init__(self, owner, paths):
        super().__init__()
        self.owner, self.paths = owner, paths

    def run(self):
        seen, found = set(), []
        try:
            for path in discover(self.paths):
                if self.owner.closing:
                    return
                try:
                    resolved = str(path.resolve())
                except (RuntimeError, OSError):
                    resolved = str(path.absolute())
                key = resolved.casefold()
                if key not in seen:
                    found.append(resolved)
                    seen.add(key)
        finally:
            self.owner.scanned.emit(found)


class Thumbnail(QRunnable):
    def __init__(self, owner, task, large):
        super().__init__()
        self.owner, self.task, self.large = owner, task, large

    def run(self):
        if self.owner.closing or (self.large and self.owner.selected is not self.task):
            return
        try:
            with Image.open(self.task.path) as im:
                if im.format not in ("PNG", "JPEG"):
                    raise ValueError("仅支持 JPG、PNG")
                w, h = im.size
                if im.getexif().get(274) in (5, 6, 7, 8):
                    w, h = h, w
                side = 640 if self.large else 96
                im.draft("RGB", (side, side))
                im.thumbnail((side, side), Image.Resampling.LANCZOS)
                small = ImageOps.exif_transpose(im).convert("RGBA")
                image = QImage(small.tobytes(), *small.size, small.width*4, QImage.Format.Format_RGBA8888).copy()
                info = f"{w} × {h}　{Path(self.task.path).stat().st_size/1048576:.2f} MiB"
        except (OSError, ValueError, Image.DecompressionBombError, SyntaxError) as exc:
            image, info = QImage(), "读取失败：" + str(exc)
        self.owner.loaded.emit(self.task, image, info, self.large)


class FileLoader(QObject):
    scanned = Signal(list)
    loaded = Signal(object, QImage, str, bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.selected = None
        self.closing = False
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)

    def scan(self, paths):
        self.pool.start(Scan(self, paths), 1)

    def load(self, task, large=False):
        if large:
            self.selected = task
        self.pool.start(Thumbnail(self, task, large), 2 if large else 0)

    def shutdown(self):
        self.closing = True
        self.pool.clear()
        self.pool.waitForDone()
