@echo off
setlocal
python -B -E -s "%~dp0install_panel.py" disable
if errorlevel 1 (pause & exit /b 1)
