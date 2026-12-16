@echo off
title SRT Translator - Loading
echo Loading SRT Translator, please wait...
echo A loading window will appear in a moment.
cd /d "%~dp0app"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup.
  pause
  exit /b 1
)
python -c "import tkinterdnd2" >nul 2>nul
if errorlevel 1 (
  echo First run: installing the drag-and-drop helper...
  python -m pip install --user --quiet tkinterdnd2 windnd
)
where pythonw >nul 2>nul
if errorlevel 1 (
  python srt_translator_gui.py %*
) else (
  start "" pythonw srt_translator_gui.py %*
)
