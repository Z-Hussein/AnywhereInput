@echo off
setlocal EnableDelayedExpansion

title AnywhereInput - Windows Setup

REM Change to project root (two levels up from scripts\windows)
cd /d "%~dp0..\.."

REM Read the version from pyproject.toml so the banner never goes stale
set "AI_VERSION=dev"
for /f "tokens=2 delims==" %%v in ('findstr /b "version = " pyproject.toml 2^>nul') do set "AI_VERSION=%%v"
set "AI_VERSION=%AI_VERSION: =%"
set "AI_VERSION=%AI_VERSION:"=%"

REM Print banner
cls
echo.
echo ░█▀█░█▀█░█░█░█ ░ █░█░█░█▀▀░█▀▄░█▀▀░▀█▀░█▀█░█▀█░█░█░▀█▀
echo ░█▀█░█░█░░█░░█▄▀▄█░█▀█░█▀▀░█▀▄░█▀▀░░█░░█░█░█▀▀░█░█░░█░
echo ░▀░▀░▀░▀░░▀░░▀░ ░▀ ▀░▀░▀▀▀░▀░▀░▀▀▀░▀▀▀░▀░▀░▀░░░▀▀▀░░▀░.com
echo   AnywhereInput v%AI_VERSION% - Remote Control Your PC
echo         by AnywhereInput.com Github: @Z-Hussein
echo.

:: Check for Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found! Please install Python 3.10+ from python.org
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

for /f "tokens=*" %%a in ('python --version') do echo [OK] Found: %%a

:: Create virtual environment
if not exist ".venv" (
    echo [1/4] Creating virtual environment...
    python -m venv .venv
) else (
    echo [1/4] Virtual environment already exists
)

:: Activate and install
echo [2/4] Activating virtual environment...
call .venv\Scripts\activate.bat

echo [3/4] Upgrading pip...
python -m pip install --upgrade pip

echo [4/4] Installing dependencies...
pip install -e .

if errorlevel 1 (
    echo [ERROR] Installation failed!
    pause
    exit /b 1
)

echo.
echo Setup complete! Run 'scripts\windows\run.bat' to start.
echo.
pause
exit /b 0
