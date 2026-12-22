"""只下载固定版本的权重及 Windows x64 运行库，校验后才启用。"""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import shutil
import sys
import time
from urllib.request import Request, urlopen
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from export_wallpaper import report
from sdxl_expand import ROOT

FILES = json.loads(Path(__file__).with_name("sdxl_files.json").read_bytes())
DEFAULT_SOURCES = {
    "model": "https://huggingface.co",
    "lib": "https://files.pythonhosted.org",
    "cuda": "https://download-r2.pytorch.org/whl/cu128",
}


def groups(device):
    return ("model", "lib", "cuda") if device == "cuda" else ("model", "lib")


def relative(url):
    return url.split("/resolve/", 1)[1].split("/", 1)[1]


def source_url(key, url, base):
    if not base:
        return url
    parsed = urlsplit(base)
    # 读取 port 会拒绝非数字端口和越界值。
    port = parsed.port
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or any(c.isspace() for c in base)
            or "\\" in base or port == 0):
        raise ValueError("下载源须为 HTTPS 基础地址，不能含账号、查询参数或片段。")
    path = url.rsplit("/", 1)[1] if key == "cuda" else urlsplit(url).path.lstrip("/")
    return f"{base.rstrip('/')}/{path}"


def artifact_path(root, key, url):
    filename = relative(url) if key == "model" else url.rsplit("/", 1)[1]
    return root / key / filename


def install_stamp(target):
    return target.with_suffix(".installed")


def artifact_size(path):
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def wheel_installed(dest, target, digest):
    distribution, version, *_ = unquote(target.name).split("-")
    record = dest / f"{distribution}-{version}.dist-info" / "RECORD"
    if not record.is_file() or not (dest / distribution).is_dir():
        return False
    if distribution == "torch" and not (dest / "torch/lib/torch_cuda.dll").is_file():
        return False
    if (dest / ".ready").is_file():
        return True
    try:
        return install_stamp(target).read_text("ascii") == digest
    except (OSError, UnicodeError):
        return False


def artifact_installed(root, key, url, size, digest):
    target = artifact_path(root, key, url)
    if key == "model":
        if artifact_size(target) != size:
            return False
        if (root / key / ".ready").is_file():
            return True
        try:
            stamp = f"{digest} {target.stat().st_mtime_ns}"
            return install_stamp(target).read_text("ascii") == stamp
        except (OSError, UnicodeError):
            return False
    return wheel_installed(root / key, target, digest)


def installed(device, root=ROOT):
    return all(artifact_installed(root, key, url, size, digest)
               for key in groups(device) for url, size, digest in FILES[key])


def local_dirs(folder=None):
    # HF 快照使用固定模型版本，读取缓存中的普通文件或链接。
    url = FILES["model"][0][0]
    repo, revision = urlsplit(url).path.lstrip("/").split("/resolve/", 1)
    hf_home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    hub = Path(os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE") or hf_home / "hub")
    snapshot = Path("models--" + repo.replace("/", "--")) / "snapshots" / revision.split("/", 1)[0]
    return ([folder, folder / snapshot] if folder else []) + [hub / snapshot]


def candidates(root, key, url, directories):
    target = artifact_path(root, key, url)
    yield target
    name = relative(url) if key == "model" else unquote(target.name)
    for directory in directories:
        yield directory / key / name
        yield directory / name
        if key != "model" and name != target.name:
            yield directory / key / target.name
            yield directory / target.name


def snapshot(root=ROOT, folder=None):
    directories = local_dirs(folder)
    result = {}
    for key, files in FILES.items():
        counts = dict(ready=0, local=0, partial=0, missing=0, remaining=0)
        for url, size, digest in files:
            target = artifact_path(root, key, url)
            partial = artifact_size(target.with_suffix(target.suffix + ".part"))
            if artifact_installed(root, key, url, size, digest):
                counts["ready"] += 1
            elif partial == size or any(artifact_size(p) == size for p in candidates(root, key, url, directories)):
                counts["local"] += 1
            elif 0 < partial < size:
                counts["partial"] += 1
                counts["remaining"] += size - partial
            else:
                counts["missing"] += 1
                counts["remaining"] += size
        result[key] = counts
    return result


def verified(path, digest):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest


class InvalidDigest(ValueError):
    pass


def block(url, start, end, size):
    for attempt in range(6):
        mirror = url
        if attempt % 2 and urlsplit(url).netloc == "download-r2.pytorch.org":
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
    if not verified(part, digest):
        part.rename(part.with_suffix(f".bad-{time.time_ns()}"))
        raise InvalidDigest("文件校验未通过，已隔离损坏的下载。")


def install(device, root=ROOT, *, folder=None, sources=None, offline=False):
    import msvcrt

    if sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise RuntimeError("生成式扩图运行库需要 64 位 Python 3.12。")
    root.mkdir(exist_ok=True, parents=True)
    with (root / "install.lock").open("a+b") as guard:
        try:
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("已有另一个工作台正在安装 SDXL。") from exc
        directories = local_dirs(folder)
        info = snapshot(root, folder)
        total = sum(info[key]["remaining"] for key in groups(device))
        done = 0
        last = 0

        def show(count):
            nonlocal last
            if time.monotonic()-last < .25:
                return
            last = time.monotonic()
            percent = int(96 * (done+count) / max(1, total))
            report("PROGRESS", f"{min(96, percent)}\t下载本地扩图组件　已接收 {(done+count)/1e9:.2f} GB")

        for key in groups(device):
            dest = root / key
            dest.mkdir(exist_ok=True)
            for url, size, digest in FILES[key]:
                if artifact_installed(root, key, url, size, digest):
                    continue
                target = artifact_path(root, key, url)
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_suffix(target.suffix + ".part")
                source = None
                for path in dict.fromkeys((*candidates(root, key, url, directories), part)):
                    if artifact_size(path) == size:
                        report("STAGE", f"正在校验本机文件 {unquote(target.name)}…")
                        if verified(path, digest):
                            source = path
                            break
                if source is None:
                    if offline:
                        continue
                    fetch_url = source_url(key, url, (sources or {}).get(key))
                    offset = artifact_size(part)
                    if offset >= size:
                        part.rename(part.with_suffix(f".bad-{time.time_ns()}"))
                        offset = 0
                    try:
                        receive(fetch_url, part, size, digest, lambda count: show(count - offset))
                    except InvalidDigest:
                        # 更换来源后仍可尝试续传。若旧分块内容不匹配，从头重试一次。
                        if not offset:
                            raise
                        offset = 0
                        receive(fetch_url, part, size, digest, show)
                    done += size - offset
                    source = part
                if key == "model":
                    if source == part:
                        part.replace(target)
                    elif source != target:
                        staged = target.with_suffix(".importing")
                        shutil.copyfile(source, staged)
                        staged.replace(target)
                    stamp = f"{digest} {target.stat().st_mtime_ns}"
                    install_stamp(target).write_text(stamp, encoding="ascii")
                else:
                    report("STAGE", f"正在解压 {target.name.split('-')[0]}…")
                    with ZipFile(source) as archive:
                        for member in archive.infolist():
                            if not member.filename.startswith(("torch/include/", "torch/share/")):
                                archive.extract(member, dest)
                    install_stamp(target).write_text(digest, encoding="ascii")
                    if source == part:
                        part.unlink()
        if not installed(device, root):
            if not offline:
                raise RuntimeError("模型安装不完整，请重新检查。")
            report("STAGE", "本机导入完成，仍有组件待安装。")
            return
        report("PROGRESS", "100\t本地生成式扩图已就绪")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("device", choices=("cpu", "cuda"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--folder", type=Path)
    for key in DEFAULT_SOURCES:
        parser.add_argument(f"--{key}-source", default="")
    args = parser.parse_args()
    try:
        if not args.check:
            sources = {key: getattr(args, key + "_source") for key in DEFAULT_SOURCES}
            install(args.device, folder=args.folder, sources=sources, offline=args.offline)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    finally:
        report("INVENTORY", json.dumps(snapshot(folder=args.folder)))
