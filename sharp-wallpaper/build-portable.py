"""使用本机已验证的 SHARP 环境，生成可离线解压运行的 Windows x64 ZIP。"""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

APP = Path(__file__).resolve().parent
ROOT = APP.parent
RUNTIME = ROOT / "output" / "sharp-runtime"
CACHE = ROOT / "build" / "portable-deps"
MODEL_HASH = "94211a75198c47f61fca7d739ba08a215418d8d398d48fddf023baccc24f073d"


def cached(name, url):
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


def add_tree(package, source, target, excluded=()):
    for folder, dirs, files in os.walk(source):
        relative = Path(folder).relative_to(source)
        dirs[:] = [d for d in dirs if d not in {"__pycache__", ".git"} and relative / d not in excluded]
        for name in files:
            file = Path(folder) / name
            if file.suffix in {".pyc", ".whl", ".lib", ".pdb"} or name == "direct_url.json":
                continue
            package.write(file, target / relative / name)


def build(include_model=True):
    env = RUNTIME / "venv"
    if Path(sys.prefix).resolve() != env.resolve() or sysconfig.get_platform() != "win-amd64":
        raise SystemExit("请使用 output/sharp-runtime/venv/Scripts/python.exe 运行此脚本（Windows x64）。")
    node = shutil.which("node.exe")
    if not node:
        raise SystemExit("打包机需要安装 Node.js。")
    weights = RUNTIME / "sharp.pt"
    if include_model:
        with weights.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != MODEL_HASH:
                raise ValueError("SHARP 模型校验失败。")
    CACHE.mkdir(parents=True, exist_ok=True)
    version = ".".join(map(str, sys.version_info[:3]))
    embed_name = f"python-{version}-embed-amd64.zip"
    embedded = cached(embed_name, f"https://www.python.org/ftp/python/{version}/{embed_name}")
    node_version = subprocess.check_output([node, "--version"], text=True).strip()
    node_license = cached(f"node-{node_version}-LICENSE", f"https://raw.githubusercontent.com/nodejs/node/{node_version}/LICENSE")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    output = dist / ("SharpWallpaper-Windows-x64.zip" if include_model else "SharpWallpaper-Windows-x64-Lite.zip")
    with tempfile.TemporaryDirectory(dir=dist) as stage:
        stage = Path(stage)
        exe = stage / "空间壁纸生成器.exe"
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(compiler), "/nologo", "/target:winexe", "/optimize+", "/codepage:65001",
                        "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                        f"/out:{exe}", str(APP / "WallpaperGenerator.cs"), str(APP / "ModelPage.cs"),
                        str(APP / "CropDialog.cs")], check=True)
        archive = stage / output.name
        python = Path("runtime/python")
        site = python / "Lib/site-packages"
        system = Path(os.environ["WINDIR"]) / "System32"
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=1) as package:
            package.write(exe, exe.name)
            for name in ["export_wallpaper.py", "build.mjs"]:
                package.write(APP / name, name)
            add_tree(package, APP / "web", Path("web"))
            # 相对路径配置隔离宿主机 Python、注册表和用户包。
            with ZipFile(embedded) as embed:
                for member in embed.namelist():
                    if member.endswith("._pth"):
                        package.writestr((python / member).as_posix(),
                                         f"python{sys.version_info.major}{sys.version_info.minor}.zip\n.\nLib/site-packages\n")
                    elif not member.startswith("vcruntime140"):
                        package.writestr((python / member).as_posix(), embed.read(member))
            # Python、Node 和数值计算库使用同目录的 x64 C++ 运行库。
            for name in ["vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll", "msvcp140.dll", "msvcp140_1.dll",
                         "msvcp140_2.dll", "msvcp140_atomic_wait.dll", "vcomp140.dll", "concrt140.dll"]:
                package.write(system / name, python / name)
            package.write(node, python / "node.exe")
            package.write(node_license, "runtime/licenses/Node-LICENSE.txt")
            add_tree(package, env / "Lib/site-packages", site, {Path("torch/include"), Path("pip")})
            sharp = RUNTIME / "source/ml-sharp-main"
            target = Path("runtime/source/ml-sharp-main")
            add_tree(package, sharp / "src", target / "src")
            for name in ["LICENSE", "LICENSE_MODEL", "ACKNOWLEDGEMENTS"]:
                package.write(sharp / name, target / name)
            package.writestr("使用说明.txt", (
                "请将整个 ZIP 解压到可写目录，双击“空间壁纸生成器.exe”。\r\n"
                "如果提示缺少模型，打开“模型管理”，点击“下载模型”。\r\n"
                "拖入 JPG 或 PNG，点击“裁切照片…”，可自由框选或选择常用宽高比，再点“应用裁切”。\r\n"
                "选择导出目录、格式和画布像素上限，点击“生成并导出”。默认 1080p；最高可选裁切后的原图像素。\r\n"
                "模型用于非商业科学研究，许可见 runtime/source/ml-sharp-main/LICENSE_MODEL。\r\n"
                "Apple Machine Learning Research Model is licensed under the Apple Machine Learning Research Model License Agreement.\r\n"
            ).encode("utf-8-sig"))
            if include_model:
                package.write(weights, "runtime/sharp.pt", compress_type=ZIP_STORED)
        archive.replace(output)
    print(output, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--without-model", action="store_true", help="模型由使用者在软件内下载")
    build(not parser.parse_args().without_model)
