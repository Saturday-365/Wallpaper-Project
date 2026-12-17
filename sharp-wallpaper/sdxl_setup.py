"""只下载固定版本的权重及 Windows x64 运行库，校验后才启用。"""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import sys
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile

from export_wallpaper import report
from sdxl_expand import ROOT

FILES = json.loads(Path(__file__).with_name("sdxl_files.json").read_bytes())


def groups(device):
    return ("model", "lib", "cuda") if device == "cuda" else ("model", "lib")


def relative(url):
    return url.split("/resolve/", 1)[1].split("/", 1)[1]


def installed(device, root=ROOT):
    try:
        return all((root / key / ".ready").is_file() for key in groups(device)) and all(
            (root / "model" / relative(url)).stat().st_size == size for url, size, _ in FILES["model"])
    except OSError:
        return False


def block(url, start, end, size):
    for attempt in range(6):
        mirror = url
        if attempt % 2:
            mirror = url.replace("download-r2.pytorch.org/", "download.pytorch.org/")
        try:
            request = Request(mirror, headers={"Range": f"bytes={start}-{end-1}"})
            with urlopen(request, timeout=60) as response:
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end-1}/{size}":
                    raise OSError("下载服务器返回的文件范围异常。")
                data = response.read(end-start)
                if len(data) != end-start:
                    raise OSError("下载中断")
                return data
        except (OSError, HTTPException) as exc:
            if attempt == 5:
                raise OSError(f"下载中断，已保存进度，可继续下载。{exc}") from exc
            time.sleep(attempt+1)


def receive(url, part, size, digest, notify):
    # 始终按顺序写入已收齐的块。暂停后只需从当前文件末尾继续，内存最多保留四个块。
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        raise ValueError(f"临时文件大小异常，请检查 {part}")
    if size > 16 * 1024**2 or offset:
        chunk = (2 if "pytorch.org/" in url else 8) * 1024**2
        with ThreadPoolExecutor(max_workers=4) as pool, part.open("ab") as output:
            pending = deque()
            for pos in range(offset, size, chunk):
                pending.append(pool.submit(block, url, pos, min(size, pos+chunk), size))
                if len(pending) == 4:
                    output.write(pending.popleft().result())
                    notify(output.tell())
            while pending:
                output.write(pending.popleft().result())
                notify(output.tell())
    else:
        with urlopen(url, timeout=90) as response, part.open("wb") as output:
            if response.status != 200:
                raise OSError("下载服务器异常。")
            while offset < size:
                data = response.read(min(1024**2, size-offset))
                if not data:
                    raise OSError("下载中断，可继续下载。")
                output.write(data)
                offset += len(data)
                notify(offset)
    with part.open("rb") as f:
        valid = hashlib.file_digest(f, "sha256").hexdigest() == digest
    if not valid:
        part.rename(part.with_suffix(f".bad-{time.time_ns()}"))
        raise ValueError("文件校验未通过，已隔离损坏的下载。请重新下载。")


def install(device, root=ROOT):
    import msvcrt

    if sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise RuntimeError("生成式扩图运行库需要 64 位 Python 3.12。")
    root.mkdir(exist_ok=True, parents=True)
    with (root / "install.lock").open("a+b") as guard:
        try:
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("已有另一个工作台正在安装 SDXL。") from exc
        todo = [key for key in groups(device) if not (root / key / ".ready").exists()]
        if not installed("cpu", root) and "model" not in todo:
            todo.insert(0, "model")
        total = sum(size for key in todo for _, size, _ in FILES[key])
        done = 0
        last = 0

        def show(count):
            nonlocal last
            if time.monotonic()-last < .25:
                return
            last = time.monotonic()
            percent = int(96 * (done+count) / total)
            report("PROGRESS", f"{percent}\t下载本地扩图组件　{(done+count)/1e9:.2f} / {total/1e9:.2f} GB")

        for key in todo:
            dest = root / key
            dest.mkdir(exist_ok=True)
            for url, size, digest in FILES[key]:
                filename = relative(url) if key == "model" else url.rsplit("/", 1)[1]
                target = dest / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                if key == "model" and target.is_file():
                    with target.open("rb") as f:
                        if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                            done += size
                            continue
                part = target.with_suffix(target.suffix + ".part")
                receive(url, part, size, digest, show)
                if key == "model":
                    part.replace(target)
                else:
                    # 固定清单只包含可直接导入的 wheel，无需在用户电脑运行安装脚本。
                    report("STAGE", f"正在解压 {filename.split('-')[0]}…")
                    with ZipFile(part) as archive:
                        for member in archive.infolist():
                            if not member.filename.startswith(("torch/include/", "torch/share/")):
                                archive.extract(member, dest)
                    part.unlink()
                done += size
            (dest / ".ready").write_text("1", encoding="ascii")
        if not installed(device, root):
            raise RuntimeError("模型安装不完整，请重试。")
        report("PROGRESS", "100\t本地生成式扩图已就绪")


if __name__ == "__main__":
    try:
        install(sys.argv[1])
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
