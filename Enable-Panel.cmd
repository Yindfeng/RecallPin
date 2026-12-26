@echo off
setlocal
python -B -E -s "%~dp0install_panel.py" enable
if errorlevel 1 (pause & exit /b 1)
pause
