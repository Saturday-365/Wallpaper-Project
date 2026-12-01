@echo off
setlocal
set "qtpython=%~dp0..\output\sharp-qt-env\Scripts\pythonw.exe"
if not exist "%qtpython%" (
    echo Set up the Qt workbench environment first. See sharp-wallpaper\README.md.
    pause
    exit /b 1
)
start "" "%qtpython%" "%~dp0qt_prototype.py"
