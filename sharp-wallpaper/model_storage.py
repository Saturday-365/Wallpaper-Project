"""登记历史模型，按当前功能引用和文件身份生成可复核的清理清单。"""

import base64
from concurrent.futures import CancelledError
from contextlib import ExitStack, contextmanager
import csv
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat

from qt_model_worker import lama_model, sharp_model

CORE, OPTIONAL, RETIRED, UNKNOWN = "必需", "可选", "历史遗留", "待确认"
# 多个功能可以引用同一组件。任何有效引用都优先于历史停用记录。
FEATURES = {
    "空间壁纸三维重建": (CORE, {"sharp"}),
    "微博批量水印修补": (OPTIONAL, {"lama"}),
    "GPT 扩图助手水印修补": (OPTIONAL, {"lama"}),
}


@dataclass(frozen=True)
class Component:
    name: str
    root: Path
    files: dict
    retired: str = ""
    lock: Path | None = None
    wheels: bool = False


@dataclass(frozen=True)
class Item:
    path: Path
    size: int
    identity: tuple


@dataclass(frozen=True)
class Group:
    key: str
    name: str
    state: str
    reason: str
    files: tuple[Item, ...]

    @property
    def size(self):
        return sum(f.size for f in self.files)


def catalog(data, runtime):
    sharp, lama = sharp_model(), lama_model()
    legacy = json.loads(Path(__file__).with_name("legacy_sdxl_v1.json").read_bytes())
    old = data / "sdxl/v1"
    components = {
        "sharp": Component("Apple SHARP", data / "models", {sharp.cache.name: (sharp.size, sharp.digest)}),
        "lama": Component("LaMa", data / "models", {lama.cache.name: (lama.size, lama.digest)}),
    }
    for part, name in (("model", "SDXL Inpainting 0.1"), ("lib", "SDXL 推理库"), ("cuda", "SDXL CUDA 运行库")):
        components["sdxl." + part] = Component(
            name, old / part, legacy[part], "v2.2.2 已移除本地生成式扩图，当前功能无引用",
            old / "install.lock", part != "model")
    # 手工放置的权重只展示，不取得其删除权限。
    external = {runtime / sharp.local: "sharp", runtime / "lama.onnx": "lama"}
    if override := os.getenv(sharp.variable):
        external[Path(override).absolute()] = "sharp"
    if override := os.getenv(lama.variable):
        external[Path(override).absolute()] = "lama"
    return components, external


def usage(key, spec):
    refs = [(name, level) for name, (level, keys) in FEATURES.items() if key in keys]
    if refs:
        state = CORE if any(level == CORE for _, level in refs) else OPTIONAL
        return state, "、".join(name for name, _ in refs)
    if spec.retired:
        return RETIRED, spec.retired
    return UNKNOWN, "没有有效的停用记录"


def inspect_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or linked(info):
        raise ValueError("链接或非常规文件")
    return Item(path, info.st_size, (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns))


def linked(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def safe_directory(path, data):
    # 逐层拒绝目录联接、符号链接及越界路径，不能只检查末级文件。
    if ".." in path.parts or not path.is_relative_to(data):
        return False
    current = path
    while True:
        info = current.lstat()
        if not stat.S_ISDIR(info.st_mode) or linked(info):
            return False
        if current == data:
            return True
        current = current.parent


def digest(path, cancelled):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(2 ** 20):
            if cancelled():
                raise CancelledError
            checksum.update(block)
    return checksum.hexdigest()


def expected(spec, data):
    # 旧安装程序解压 wheel 后只留下 RECORD。先校验清单本身，再信任其中的文件摘要。
    entries = {}
    for name, (size, sha, *record) in spec.files.items():
        target = spec.root / name
        entries[target] = (size, sha)
        # 完整但未改名的下载文件也须通过同一哈希校验，残缺文件保留。
        entries[Path(str(target) + ".part")] = (size, sha)
        if not spec.wheels:
            entries[target.with_suffix(".importing")] = (size, sha)
        entries[target.with_suffix(".installed")] = (None, sha)
        if not spec.wheels:
            continue
        relative, pinned = record
        path = spec.root / relative
        try:
            if not safe_directory(path.parent, data) or inspect_file(path).size > 16_000_000:
                continue
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != pinned:
                continue
            for file, value, length in csv.reader(raw.decode("utf8").splitlines()):
                if value.startswith("sha256=") and length.isdecimal():
                    candidate = spec.root / file
                    if candidate.is_relative_to(spec.root) and ".." not in candidate.parts:
                        entries[candidate] = (int(length), base64.urlsafe_b64decode(value[7:] + "==").hex())
            entries[path] = (len(raw), pinned)
        except (OSError, ValueError, csv.Error):
            continue
    return entries


def matches(item, signature, cancelled):
    size, sha = signature
    if size is None:
        if item.size > 128:
            return False
        stamp = item.path.read_bytes().split()
        return (len(stamp) in (1, 2) and stamp[0] == sha.encode()
                and (len(stamp) == 1 or stamp[1].isdigit()))
    return size == item.size and digest(item.path, cancelled) == sha


def scan(data, runtime, cancelled=lambda: False):
    specs, external = catalog(data, runtime)
    # 指定模型可能通过目录联接指向托管目录，也要保护其真实位置。
    external = dict(external)
    for path, key in list(external.items()):
        external[path.resolve()] = key
    groups = {}
    seen = set()

    def add(key, state, reason, item):
        name = specs[key].name if key in specs else "未登记文件"
        groups.setdefault((key, name, state, reason), []).append(item)

    def uncertain(path, reason):
        add("", UNKNOWN, reason, Item(path, 0, ()))

    # 权重目录可能由多个功能共享，先合并所有声明，冲突时只读。
    owners = {}
    roots = {data / "models", data / "sdxl"}
    for key, spec in specs.items():
        roots.add(spec.root)
        for path, signature in expected(spec, data).items():
            owners.setdefault(path, []).append((key, signature))
    for root in sorted(roots):
        if any(root != other and root.is_relative_to(other) for other in roots):
            continue
        pending = [root]
        while pending:
            folder = pending.pop()
            try:
                if not safe_directory(folder, data):
                    uncertain(folder, "目录链接或路径异常，已跳过")
                    continue
                children = list(folder.iterdir())
            except FileNotFoundError:
                continue
            except OSError as exc:
                uncertain(folder, str(exc))
                continue
            for path in children:
                if cancelled():
                    raise CancelledError
                seen.add(path)
                try:
                    info = path.lstat()
                    if linked(info):
                        uncertain(path, "链接或重解析点，已跳过")
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                        continue
                    item = inspect_file(path)
                    claims = owners.get(path, [])
                    if path in external:
                        key = external[path]
                        state, reason = usage(key, specs[key])
                        add(key, UNKNOWN if state == RETIRED else state, reason + "（指定路径，受保护）", item)
                    elif len(claims) != 1:
                        if not claims and path.suffix == ".lock" and not item.size:
                            continue
                        add("", UNKNOWN, "归属不明确、下载未完成或存在多个声明", item)
                    else:
                        key, signature = claims[0]
                        state, reason = usage(key, specs[key])
                        if state == RETIRED and not matches(item, signature, cancelled):
                            state, reason = UNKNOWN, "文件与历史清单不符"
                        add(key, state, reason, item)
                except (OSError, ValueError) as exc:
                    uncertain(path, str(exc))
    for path, key in external.items():
        if path not in seen:
            try:
                item = inspect_file(path)
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                uncertain(path, str(exc))
                continue
            state, reason = usage(key, specs[key])
            add(key, UNKNOWN if state == RETIRED else state, reason + "（运行库或指定路径，受保护）", item)
    return [Group(*fields, tuple(sorted(files, key=lambda f: f.path))) for fields, files in groups.items()]


@contextmanager
def install_guard(path, data):
    import msvcrt

    if not safe_directory(path.parent, data):
        raise ValueError("安装目录异常")
    try:
        inspect_file(path)
    except FileNotFoundError:
        pass
    with path.open("a+b") as guard:
        guard.seek(0)
        try:
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("旧版正在安装或清理组件，请稍后重试。") from exc
        yield


def clean(data, runtime, selected):
    specs, _ = catalog(data, runtime)
    if not selected or any(g.state != RETIRED or g.key not in specs for g in selected):
        raise ValueError("只能清理已核验的历史组件")
    with ExitStack() as stack:
        for lock in sorted({specs[g.key].lock for g in selected} - {None}):
            stack.enter_context(install_guard(lock, data))
        # 确认后重新校验全部选择，文件或依赖有变化时整批中止。
        current = scan(data, runtime)
        if any(group not in current for group in selected):
            raise ValueError("文件或依赖已变化，请重新扫描。")
        removed, errors = 0, []
        files = {item.path: item for group in selected for item in group.files}
        # 安装标记和 RECORD 最后处理，失败时保留以便重试。
        for path, item in sorted(files.items(), key=lambda pair: pair[0].name == "RECORD"
                                 or pair[0].suffix == ".installed"):
            if errors and (path.name == "RECORD" or path.suffix == ".installed"):
                continue
            try:
                if not safe_directory(path.parent, data) or inspect_file(path) != item:
                    raise ValueError("文件已变化")
                path.unlink()
                removed += item.size
            except (OSError, ValueError) as exc:
                errors.append(f"{path}  {exc}")
        return removed, errors
