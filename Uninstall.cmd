@echo off
setlocal
python -B -E -s "%~dp0manage.py" uninstall
if errorlevel 1 (pause & exit /b 1)
