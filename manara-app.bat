@echo off
rem Launch the Manara desktop app (no console window).
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
  start "Manara" python app.py
) else (
  start "Manara" pythonw app.py
)
