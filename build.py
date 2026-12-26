"""执行离线测试并构建 Windows 单文件桌面程序。"""
import os
from pathlib import Path
import subprocess
import sys
import tkinter

ROOT = Path(__file__).resolve().parent


def run(*args):
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


if __name__ == '__main__':
    # 兼容项目虚拟环境内的便携 Tcl/Tk 资源。
    for variable, folder in [('TCL_LIBRARY', 'tcl8.6'), ('TK_LIBRARY', 'tk8.6')]:
        resource = Path(sys.prefix) / 'tcl' / folder
        if resource.is_dir():
            os.environ.setdefault(variable, str(resource))
    # 提前检查界面运行库，避免产生缺少 Tkinter 的不可用 EXE。
    tkinter.Tcl().eval('info library')
    os.environ.setdefault('PYINSTALLER_CONFIG_DIR', str(ROOT / 'build' / 'pyinstaller-cache'))
    run('-B', '-m', 'unittest', 'discover', '-s', 'tests', '-v')
    # 将可执行文件与源码分开存放。
    run('-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed',
        '--paths', str(ROOT / 'sharp-wallpaper'), '--collect-binaries', 'onnxruntime',
        '--name', 'WeiboPhotoArchiver', '--distpath', str(ROOT / 'dist'),
        '--workpath', str(ROOT / 'build' / 'desktop'), '--specpath', str(ROOT / 'build'),
        str(ROOT / 'desktop_app.py'))
    print('构建完成：', ROOT / 'dist' / 'WeiboPhotoArchiver.exe')
