"""Qt 工作台的模型校验与下载子进程。下载中断后保留可续传的前缀。"""

from dataclasses import dataclass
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


@dataclass(frozen=True)
class Model:
    url: str
    size: int
    digest: str
    cache: Path
    local: str
    variable: str


LAMA = Model(
    "https://huggingface.co/opencv/inpainting_lama/resolve/"
    "aee6d22f0a13e5e35af1c9a1c3afd62841fc6f3f/inpainting_lama_2025jan.onnx",
    92591623, "7df918ac3921d3daf0aae1d219776cf0dc4e4935f035af81841b40adcf74fdf2",
    USER_DATA / "models" / "inpainting_lama_2025jan.onnx", "lama.onnx", "SHARP_LAMA_MODEL",
)


def sharp_model():
    return Model(URL, SIZE, DIGEST, CACHED, "sharp.pt", "SHARP_WALLPAPER_MODEL")


def verified(path, model=None):
    model = model or sharp_model()
    if not path.is_file() or path.stat().st_size != model.size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == model.digest


def receive(part, model):
    start = part.stat().st_size if part.exists() else 0
    if start > model.size:
        part.unlink()
        start = 0
    if start == model.size:
        return
    request = Request(model.url, headers={"Range": f"bytes={start}-"} if start else {})
    with urlopen(request, timeout=60) as response:
        if response.status == 206:
            if response.headers.get("Content-Range") != f"bytes {start}-{model.size-1}/{model.size}":
                raise ValueError("服务器返回的续传范围异常。")
        elif response.status == 200:
            start = 0
        else:
            raise ValueError(f"服务器返回 HTTP {response.status}。")
        length = response.headers.get("Content-Length")
        if length is not None and int(length) != model.size - start:
            raise ValueError("服务器返回的模型大小与预期不符。")
        total = start
        last_update = 0
        with part.open("ab" if start else "wb") as output:
            while chunk := response.read(256 * 1024):
                total += len(chunk)
                if total > model.size:
                    raise ValueError("下载内容超过预期大小。")
                output.write(chunk)
                now = time.monotonic()
                if now - last_update >= 0.2 or total == model.size:
                    report("BYTES", total)
                    last_update = now
        if total != model.size:
            raise IOError("连接提前结束，可继续下载。")


def download(target, model=None):
    import msvcrt
    model = model or sharp_model()

    target.parent.mkdir(parents=True, exist_ok=True)
    # 多个工作台实例使用同一把下载锁。进程关闭时由 Windows 释放锁。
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
        if verified(target, model):
            return
        part = Path(str(target) + ".part")
        receive(part, model)
        report("STAGE", "正在校验 SHA-256…")
        if not verified(part, model):
            part.unlink()
            raise ValueError("模型 SHA-256 校验失败，请重新下载。")
        part.replace(target)


def check(model):
    override = os.environ.get(model.variable)
    paths = ([Path(override)] if override else []) + [RUNTIME / model.local, model.cache]
    invalid = False
    for path in dict.fromkeys(paths):
        if verified(path, model):
            report("READY", path.resolve())
            return
        invalid |= path.exists()
    part = Path(str(model.cache) + ".part")
    if part.exists():
        report("BYTES", min(part.stat().st_size, model.size))
        report("STAGE", "已有下载进度，可继续下载。")
    else:
        report("STAGE", "已有模型未通过校验，可重新下载。" if invalid else "尚未安装模型。")


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        model = LAMA if args[1:] == ["lama"] else sharp_model()
        if len(args) == 2 and model is LAMA:
            args.pop()
        if args == ["check"]:
            check(model)
        elif args == ["download"]:
            download(model.cache, model)
            report("READY", model.cache)
        else:
            raise ValueError("需要 check 或 download 参数。")
    except Exception as exc:
        print(str(exc), file=sys.stderr, flush=True)
        sys.exit(1)
