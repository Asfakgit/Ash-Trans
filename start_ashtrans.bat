@echo off
rem Ash Trans on Windows: double-click to start. Open http://localhost:7860 in your browser.
rem Close this window (or press Ctrl+C) to stop it.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment not found. Follow "Windows setup" in README.md first.
  pause
  exit /b 1
)
if not exist "models\nllb-200-600M-ct2-int8\model.bin" (
  echo Translation model not found. Do step 5 of "Windows setup" in README.md first.
  pause
  exit /b 1
)
title Ash Trans
echo Starting Ash Trans... open http://localhost:7860 when it says "Running on".
".venv\Scripts\python.exe" app.py
pause
