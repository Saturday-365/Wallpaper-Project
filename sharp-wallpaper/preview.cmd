@echo off
setlocal
set "scene=%~1"
if not defined scene set "scene=%~dp0..\output\sharp-trial\wallpaper\project.json"
set "player=%ProgramFiles(x86)%\Steam\steamapps\common\wallpaper_engine\wallpaper64.exe"
if not exist "%scene%" (
    echo Build the scene first: see sharp-wallpaper\README.md
    pause
    exit /b 1
)
if not exist "%player%" (
    echo Open the generated index.html in Wallpaper Engine's editor.
    pause
    exit /b 1
)
"%player%" -control openWallpaper -file "%scene%" -playInWindow "SHARP Courtyard Preview" -width 960 -height 640
