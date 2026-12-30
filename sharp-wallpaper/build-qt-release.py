"""默认构建 Qt 工作台的 Windows 安装程序。"""

import argparse
import hashlib
from importlib.metadata import distributions
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from portable_runtime import APP, DIST, ROOT, cached, copy_tree, prepare_runtime, zip_payload

PACKAGE = APP / "qt-package"
VERSION = "2.4.0"
LAUNCHER = "空间壁纸工作台.exe"


def checked_asset(name, url, digest):
    path = cached(name, url)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"构建资源校验失败，请检查缓存文件 {path}")
    return path


def find_iscc():
    candidates = [os.environ.get("ISCC"), shutil.which("ISCC.exe")]
    for base in (Path(os.environ["LOCALAPPDATA"]) / "Programs", Path(os.environ["ProgramFiles(x86)"])):
        candidates.append(base / "Inno Setup 6/ISCC.exe")
    for path in candidates:
        if path and Path(path).is_file():
            return Path(path).resolve()
    raise ValueError("请安装 Inno Setup 6，或将 ISCC 环境变量指向 ISCC.exe。")


def add_qt(payload):
    source = ROOT / "output/sharp-qt-env/Lib/site-packages"
    site = payload / "runtime/python/Lib/site-packages"
    qt = source / "PySide6"
    if not (qt / "QtWidgets.pyd").is_file():
        raise ValueError("请先按 README 安装 Qt 工作台的 x64 界面环境。")
    dest = site / "PySide6"
    dest.mkdir()
    # Widgets 使用动态 Qt 库和 Windows 平台插件，避免附带 Qt Designer、QML 工具链。
    modules = ("Core", "Gui", "Widgets", "OpenGL", "OpenGLWidgets")
    for file in [*qt.glob("*.py"), qt / "pyside6.abi3.dll", qt / "opengl32sw.dll",
                 *(qt / f"Qt{module}.pyd" for module in modules),
                 *(qt / f"Qt6{module}.dll" for module in modules)]:
        shutil.copy2(file, dest)
    copy_tree(qt / "support", dest / "support")
    (dest / "plugins/platforms").mkdir(parents=True)
    shutil.copy2(qt / "plugins/platforms/qwindows.dll", dest / "plugins/platforms")
    # Qt 在运行时通过 ICO 插件选择与屏幕缩放比例匹配的图标。
    (dest / "plugins/imageformats").mkdir()
    shutil.copy2(qt / "plugins/imageformats/qico.dll", dest / "plugins/imageformats")
    shutil.copy2(APP / "workbench-blue.ico", payload)
    copy_tree(source / "shiboken6", site / "shiboken6", {Path("include"), Path("lib")})
    for info in distributions(path=[str(source)]):
        if info.metadata["Name"].lower().replace("-", "_") in {"pyside6_essentials", "shiboken6"}:
            for rel in info.files or ():
                if rel.parts[0].endswith(".dist-info") and rel.name != "RECORD":
                    target = site / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(info.locate_file(rel), target)
    licenses = payload / "runtime/licenses"
    for name, digest in [
        ("GPL-3.0-only", "fb981668c18a279e285fc4d83fba1e836cc84dd4daa73c9697d3cfd2d8aca6e0"),
        ("LGPL-3.0-only", "996af0513df21f7496288951c41428a03c174e9e4a9d63665c57d670f845ccb1"),
    ]:
        file = name + ".txt"
        url = f"https://raw.githubusercontent.com/spdx/license-list-data/v3.26.0/text/{file}"
        shutil.copyfile(checked_asset(file, url, digest), licenses / file)
    for name in ("qt_prototype.py", "qt_design.py", "qt_shell.py", "qt_photo.py", "qt_crop_view.py", "qt_workspace_pages.py", "qt_model_worker.py",
                 "qt_wallpaper_preview.py", "preview_scene.py", "qt_expand.py", "outpaint.py", "sharp_device.py",
                 "expand_repair.py", "qt_watermark.py", "qt_clipboard.py", "qt_model_storage.py", "model_storage.py",
                 "qt_batch.py", "qt_batch_files.py", "batch_queue.py", "batch_worker.py", "legacy_sdxl_v1.json"):
        shutil.copyfile(APP / name, payload / name)


def remove_old_packages(directory, version):
    # 只处理当前构建器生成的两个文件名，保留新版、手动备份和其他项目。
    current = tuple(map(int, version.split(".")))
    pattern = re.compile(r"SharpWallpaper-Qt-([0-9]{1,5}(?:\.[0-9]{1,5}){2})-Windows-x64-(?:Lite\.zip|Setup\.exe)")
    if directory.is_symlink() or directory.is_junction():
        print("构建目录为链接，已跳过旧包清理。")
        return
    for path in directory.iterdir():
        match = pattern.fullmatch(path.name)
        if not match or tuple(map(int, match[1].split("."))) >= current:
            continue
        if path.is_file() and not path.is_symlink():
            try:
                path.unlink()
                print(f"已删除旧版构建包 {path.name}")
            except OSError as exc:
                print(f"未能清理 {path.name}，请关闭占用程序后重试。{exc}")


def build(version, portable_only=False):
    if not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", version) or any(int(n) >= 65535 for n in version.split(".")):
        raise ValueError("版本号须为三个 0 至 65534 的整数，例如 1.1.0。")
    if not portable_only:
        iscc = find_iscc()
        messages = checked_asset("Inno-6.7.3-ChineseSimplified.isl",
                                 "https://raw.githubusercontent.com/jrsoftware/issrc/is-6_7_3/Files/Languages/Unofficial/ChineseSimplified.isl",
                                 "7d544b9bb1d142cfa11f2e5d3cc8abe2e55f8e066c5124e3772675aa236e1278")
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DIST) as temp:
        stage = Path(temp)
        payload = stage / "app"
        print("正在组装 Qt、SHARP 和嵌入式运行库…", flush=True)
        prepare_runtime(payload)
        add_qt(payload)
        attributes = stage / "Version.cs"
        attributes.write_text(f'using System.Reflection;\n[assembly: AssemblyVersion("{version}.0")]\n'
                              f'[assembly: AssemblyFileVersion("{version}.0")]\n', encoding="ascii")
        csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([csc, "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                        "/reference:System.Windows.Forms.dll", f"/win32icon:{payload / 'workbench-blue.ico'}",
                        f"/out:{payload / LAUNCHER}",
                        PACKAGE / "Launcher.cs", attributes], check=True)
        (payload / "使用说明.txt").write_text(
            f"空间壁纸工作台 {version}（Windows x64 按需下载版）\n"
            "启动空间壁纸工作台.exe，在“模型管理”中下载或复用模型，再拖入照片并设置壁纸名称。\n"
            "按 Ctrl+2 打开批量制作，可拖入照片或文件夹。默认去除文件名末尾的微博编码，固定后缀可修改。\n"
            "批量任务按顺序运行，可暂停、继续和重试。重启后点击“开始制作”继续等待项，已完成的作品不会重复生成。\n"
            "SHARP 用于空间重建。可在制作页点“GPT 扩图”，在预览页拖入项目文件夹或 ZIP。\n"
            "在“去除水印”页可预览并保存原尺寸 PNG，默认存入原图目录，后缀为“无水印”。支持保存并扩图或制作壁纸。\n"
            "在 GPT 扩图页导出素材，先向 ChatGPT 上传构图参考图，双图模式再上传高清原图，最后粘贴提示词。\n"
            "分层视差默认上限 30 帧/秒，支持 15、24、30、60。可在“模型管理 → 历史模型与组件”扫描并清理停用的历史组件。\n"
            "“固定后缀”自动保存，无需导出，下次打开仍会保留。清空可关闭。新导出的壁纸可在 Wallpaper Engine 的“显示模式”中切换视差动画和静态原图。\n"
            "用户模型和设置保存在 %LOCALAPPDATA%\\SharpWallpaper。升级和卸载时保留。\n"
            "Qt、PySide6、Shiboken 使用动态链接；许可文本位于 runtime/licenses，组件版本见包内元数据。\n"
            "上游源码：https://code.qt.io/cgit/qt/qtbase.git/ 和 https://code.qt.io/cgit/pyside/pyside-setup.git/\n"
            "Apple Machine Learning Research Model is licensed under the Apple Machine Learning Research Model License Agreement.\n"
            "模型许可见 runtime/source/ml-sharp-main/LICENSE_MODEL。\n", encoding="utf-8-sig")
        # 从发布目录之外启动，及早发现 _pth 路径、Qt DLL 或解释器依赖遗漏。
        system = Path(os.environ["WINDIR"])
        clean_env = {**os.environ, "PATH": os.pathsep.join(map(str, (system / "System32", system)))}
        subprocess.run([payload / "runtime/python/python.exe", "-B", "-X", "utf8", "-c",
                        "from qt_prototype import Studio; from export_wallpaper import RUNTIME; import sys, torch, cv2; "
                        "sys.path.insert(0, str(RUNTIME / 'directml')); import onnx, onnxruntime, sharp_device"],
                       cwd=stage, env=clean_env, check=True)
        prefix = f"SharpWallpaper-Qt-{version}-Windows-x64"
        if portable_only:
            artifact = stage / f"{prefix}-Lite.zip"
            zip_payload(payload, artifact)
            with ZipFile(artifact) as archive:
                if LAUNCHER not in archive.namelist() or archive.testzip():
                    raise ValueError("便携包校验失败，已保留旧版。")
        else:
            artifact = stage / f"{prefix}-Setup.exe"
            print("正在编译 Inno Setup 安装包…", flush=True)
            subprocess.run([iscc, "/Q", f"/DAppVersion={version}", f"/DPayload={payload}",
                            f"/DOutputPath={stage}", f"/DChineseMessages={messages}", PACKAGE / "workbench.iss"], check=True)
            with artifact.open("rb") as setup:
                if setup.read(2) != b"MZ":
                    raise ValueError("安装包校验失败，已保留旧版。")
        artifact.replace(DIST / artifact.name)
        print(DIST / artifact.name, flush=True)
    # 发布默认仅生成安装版，手动生成的便携包仅供本地测试。
    if not portable_only:
        remove_old_packages(DIST, version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=VERSION, help="安装包、启动器及 ZIP 共用的产品版本号")
    parser.add_argument("--portable-only", action="store_true", help="仅供本地测试，生成便携 ZIP")
    args = parser.parse_args()
    build(args.version, args.portable_only)
