@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Program Files\Python312\python.exe"
if not exist "%PY%" set "PY=python"
if not "%~1"=="" set "PHOTO_MAP_FOLDER=%~1"
"%PY%" "%~dp0photo_map.py" --ask-folder --port 8765
if errorlevel 1 pause
