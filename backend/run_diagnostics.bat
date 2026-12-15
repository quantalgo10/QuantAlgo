@echo off
REM Quick launcher for signal diagnostics
echo ========================================
echo Signal Generation Diagnostics
echo ========================================
echo.

cd /d %~dp0

REM Check if colorama is installed
python -c "import colorama" 2>nul
if errorlevel 1 (
    echo Installing colorama for colored output...
    pip install colorama
    echo.
)

REM Run diagnostics
python test_signal_diagnostics.py %*

echo.
pause
