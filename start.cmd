@echo off
cd /d "%~dp0"
if not exist "dist\WeiboPhotoArchiver.exe" (
  echo Please build first: .venv\Scripts\python.exe build.py
  pause
  exit /b 1
)
start "" "dist\WeiboPhotoArchiver.exe"
