"""Qt 工作台的模型校验与下载子进程。下载中断后保留可续传的前缀。"""

import hashlib
import os
from pathlib import Path
import sys
import time
from urllib.request import Request, urlopen

from export_wallpaper import RUNTIME, USER_DATA, report


NAME = "sharp_2572gikvuh.pt"
URL = "https://ml-site.cdn-apple.com/models/sharp/" + NAME
SIZE = 2809738232
DIGEST = "94211a75198c47f61fca7d739ba08a215418d8d398d48fddf023baccc24f073d"
CACHED = USER_DATA / "models" / NAME


def verified(path):
    if not path.is_file() or path.stat().st_size != SIZE:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == DIGEST


def receive(part):
    start = part.stat().st_size if part.exists() else 0
    if start > SIZE:
        part.unlink()
        start = 0
    if start == SIZE:
        return
    request = Request(URL, headers={"Range": f"bytes={start}-"} if start else {})
    with urlopen(request, timeout=60) as response:
        if response.status == 206:
            if response.headers.get("Content-Range") != f"bytes {start}-{SIZE-1}/{SIZE}":
                raise ValueError("服务器返回的续传范围异常。")
        elif response.status == 200:
            start = 0
        else:
            raise ValueError(f"服务器返回 HTTP {response.status}。")
        length = response.headers.get("Content-Length")
        if length is not None and int(length) != SIZE - start:
            raise ValueError("服务器返回的模型大小与预期不符。")
        total = start
        last_update = 0
        with part.open("ab" if start else "wb") as output:
            while chunk := response.read(256 * 1024):
                total += len(chunk)
                if total > SIZE:
                    raise ValueError("下载内容超过预期大小。")
                output.write(chunk)
                now = time.monotonic()
                if now - last_update >= 0.2 or total == SIZE:
                    report("BYTES", total)
                    last_update = now
        if total != SIZE:
            raise IOError("连接提前结束，可继续下载。")


def download(target):
    import msvcrt

    target.parent.mkdir(parents=True, exist_ok=True)
    # 与原版共用 .lock 和 .part。进程关闭时由 Windows 释放文件锁。
    try:
        guard = Path(str(target) + ".lock").open("a+b")
    except PermissionError as exc:
        raise OSError("模型目录不可写，或另一个程序正在下载。") from exc
    with guard:
        guard.seek(0)
        try:
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise OSError("另一个工作台正在下载模型，请稍后再试。") from exc
        if verified(target):
            return
        part = Path(str(target) + ".part")
        receive(part)
        report("STAGE", "正在校验 SHA-256…")
        if not verified(part):
            part.unlink()
            raise ValueError("模型 SHA-256 校验失败，请重新下载。")
        part.replace(target)


def check():
    override = os.environ.get("SHARP_WALLPAPER_MODEL")
    paths = ([Path(override)] if override else []) + [RUNTIME / "sharp.pt", CACHED]
    invalid = False
    for path in dict.fromkeys(paths):
        if verified(path):
            report("READY", path.resolve())
            return
        invalid |= path.exists()
    part = Path(str(CACHED) + ".part")
    if part.exists():
        report("BYTES", min(part.stat().st_size, SIZE))
        report("STAGE", "已有下载进度，可继续下载。")
    else:
        report("STAGE", "已有模型未通过校验，可重新下载。" if invalid else "尚未安装模型。")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["check"]:
            check()
        elif sys.argv[1:] == ["download"]:
            download(CACHED)
            report("READY", CACHED)
        else:
            raise ValueError("需要 check 或 download 参数。")
    except Exception as exc:
        print(str(exc), file=sys.stderr, flush=True)
        sys.exit(1)
