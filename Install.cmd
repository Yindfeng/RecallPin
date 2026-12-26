@echo off
setlocal
python -B -E -s -c "import sys; sys.exit(sys.version_info < (3,14))"
if errorlevel 1 (
    echo Install Python 3.14 or later and make sure python is on PATH.
    pause
    exit /b 1
)
python -B -E -s "%~dp0manage.py" install
if errorlevel 1 (pause & exit /b 1)
