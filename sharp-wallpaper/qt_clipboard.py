"""在 Windows 剪贴板中立即提交 Unicode 文本或 PNG 和标准位图。"""

import ctypes
from ctypes import wintypes
from io import BytesIO
import time

from PIL import Image
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication


def unicode_text(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n")
    return (lines.replace("\n", "\r\n") + "\0").encode("utf-16-le")


def bitmap(path):
    # CF_DIB 使用无文件头的 24 位 BMP，避免应用把透明通道解释成黑色。
    with Image.open(path) as photo, BytesIO() as stream:
        photo.convert("RGB").save(stream, format="BMP")
        return stream.getvalue()[14:]


def publish_windows(hwnd, formats):
    user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
    kernel.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user.OpenClipboard.argtypes = [wintypes.HWND]
    user.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user.SetClipboardData.restype = wintypes.HANDLE
    handles = {}
    try:
        # 所有数据准备好后再打开剪贴板，成功移交的内存由系统释放。
        for kind, data in formats:
            handle = kernel.GlobalAlloc(2, len(data))
            if not handle:
                raise ctypes.WinError()
            handles[kind] = handle
            pointer = kernel.GlobalLock(handle)
            if not pointer:
                raise ctypes.WinError()
            try:
                ctypes.memmove(pointer, data, len(data))
            finally:
                kernel.GlobalUnlock(handle)
        for attempt in range(10):
            if user.OpenClipboard(hwnd):
                break
            time.sleep(.015)
        else:
            raise OSError("剪贴板正在被占用。")
        try:
            if not user.EmptyClipboard():
                raise ctypes.WinError()
            for kind, handle in list(handles.items()):
                if user.SetClipboardData(kind, handle):
                    del handles[kind]
            if len(handles) == len(formats):
                raise ctypes.WinError()
        finally:
            user.CloseClipboard()
    finally:
        for handle in handles.values():
            kernel.GlobalFree(handle)


def copy_text(window, text):
    if QApplication.platformName() == "windows":
        publish_windows(int(window.winId()), [(13, unicode_text(text))])
    else:
        QApplication.clipboard().setText(text)


def copy_png(window, path):
    png = path.read_bytes()
    if QApplication.platformName() == "windows":
        kind = ctypes.windll.user32.RegisterClipboardFormatW("PNG")
        formats = [(kind, png)] if kind else []
        formats.append((8, bitmap(path)))
        publish_windows(int(window.winId()), formats)
    else:
        image = QImage.fromData(png)
        if image.isNull():
            raise OSError("无法读取图片。")
        mime = QMimeData()
        mime.setData("image/png", png)
        mime.setImageData(image)
        QApplication.clipboard().setMimeData(mime)
