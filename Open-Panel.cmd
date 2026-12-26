@echo off
setlocal
python -B -E -s "%~dp0plugins\recallpin\main.py" --panel
if errorlevel 1 (pause & exit /b 1)
