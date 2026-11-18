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
    # 提前检查界面运行库，避免产生缺少 Tkinter 的不可用 EXE。
    tkinter.Tcl().eval('info library')
    os.environ.setdefault('PYINSTALLER_CONFIG_DIR', str(ROOT / 'build' / 'pyinstaller-cache'))
    run('-B', '-m', 'unittest', 'discover', '-s', 'tests', '-v')
    # 将可执行文件与源码分开存放。
    run('-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed',
        '--name', 'WeiboPhotoArchiver', '--distpath', str(ROOT / 'dist'),
        '--workpath', str(ROOT / 'build' / 'desktop'), '--specpath', str(ROOT / 'build'),
        str(ROOT / 'desktop_app.py'))
    print('构建完成：', ROOT / 'dist' / 'WeiboPhotoArchiver.exe')
