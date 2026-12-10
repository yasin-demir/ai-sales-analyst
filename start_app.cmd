@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  chcp 65001 >nul
  echo Python ortamı bulunamadı. Kurulum adımları için README.md dosyasına bakın.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m src.app
if errorlevel 1 pause
