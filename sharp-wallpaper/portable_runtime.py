"""组装 Windows 发布目录中共用的 SHARP、Python 和 Node 运行库。"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED

APP = Path(__file__).resolve().parent
ROOT = APP.parent
RUNTIME = ROOT / "output/sharp-runtime"
CACHE = ROOT / "build/portable-deps"
DIST = ROOT / "dist"


def cached(name, url):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if not path.is_file():
        with tempfile.NamedTemporaryFile(dir=CACHE, delete=False) as part:
            pending = Path(part.name)
        try:
            with urlopen(url, timeout=60) as source, pending.open("wb") as target:
                shutil.copyfileobj(source, target)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    return path


def copy_tree(source, target, excluded=()):
    def ignore(folder, names):
        relative = Path(folder).relative_to(source)
        return [name for name in names if name in {"__pycache__", ".git", "direct_url.json"}
                or Path(name).suffix in {".pyc", ".whl", ".lib", ".pdb"} or relative / name in excluded]
    shutil.copytree(source, target, ignore=ignore)


def prepare_runtime(payload):
    env = RUNTIME / "venv"
    if Path(sys.prefix).resolve() != env.resolve() or sysconfig.get_platform() != "win-amd64":
        raise ValueError("请使用 output/sharp-runtime/venv/Scripts/python.exe 构建 Windows x64 包。")
    node = shutil.which("node.exe")
    if not node:
        raise ValueError("打包机需要安装 Node.js。")
    version = ".".join(map(str, sys.version_info[:3]))
    embed = f"python-{version}-embed-amd64.zip"
    embedded = cached(embed, f"https://www.python.org/ftp/python/{version}/{embed}")
    node_version = subprocess.check_output([node, "--version"], text=True).strip()
    license_file = cached(f"node-{node_version}-LICENSE", f"https://raw.githubusercontent.com/nodejs/node/{node_version}/LICENSE")
    runtime = payload / "runtime"
    python = runtime / "python"
    python.mkdir(parents=True)
    with ZipFile(embedded) as archive:
        archive.extractall(python)
    # 嵌入式 Python 不使用系统 site-packages；Qt 的子进程也需能导入发布目录中的模块。
    pth = next(python.glob("*._pth"))
    pth.write_text(f"python{sys.version_info.major}{sys.version_info.minor}.zip\n.\nLib/site-packages\n..\\..\n",
                   encoding="ascii")
    for name in ["vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll", "msvcp140.dll",
                 "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll", "vcomp140.dll", "concrt140.dll"]:
        shutil.copyfile(Path(os.environ["WINDIR"]) / "System32" / name, python / name)
    shutil.copyfile(node, python / "node.exe")
    (runtime / "licenses").mkdir()
    shutil.copyfile(license_file, runtime / "licenses/Node-LICENSE.txt")
    copy_tree(env / "Lib/site-packages", python / "Lib/site-packages", {Path("torch/include"), Path("pip")})
    # 旧的开发环境也可用于构建，DirectML 仍用于 SHARP 编码。
    directml = RUNTIME / "directml"
    source = directml if directml.is_dir() else RUNTIME / "inpaint"
    copy_tree(source, runtime / "directml", {Path("onnx/test"), Path("onnx/backend/test"), Path("bin")})
    sharp = RUNTIME / "source/ml-sharp-main"
    target = runtime / "source/ml-sharp-main"
    copy_tree(sharp / "src", target / "src")
    for name in ["LICENSE", "LICENSE_MODEL", "ACKNOWLEDGEMENTS"]:
        shutil.copyfile(sharp / name, target / name)
    for name in ["export_wallpaper.py", "build.mjs"]:
        shutil.copyfile(APP / name, payload / name)
    copy_tree(APP / "web", payload / "web")


def zip_payload(payload, output):
    with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=1) as archive:
        for file in payload.rglob("*"):
            if file.is_file():
                archive.write(file, file.relative_to(payload))
