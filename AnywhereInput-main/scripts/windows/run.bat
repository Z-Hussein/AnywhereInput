@echo off
setlocal EnableDelayedExpansion

title AnywhereInput - Universal Launcher

REM Change to project root (two levels up from scripts\windows)
cd /d "%~dp0..\.." || (
    echo [ERROR] Failed to change to project root.
    pause
    exit /b 1
)

REM Optional shortcut argument (used by launch_*.bat):
REM   run.bat [cloudflare^|tailscale^|pinggy^|zrok2^|local]
set "TUNNEL=%~1"
if defined TUNNEL set "AI_ONESHOT=1"

goto :main

REM ── Print banner function ──────────────────────────────────────────────────
:print_banner
cls
echo.
echo ░█▀█░█▀█░█░█░█ ░ █░█░█░█▀▀░█▀▄░█▀▀░▀█▀░█▀█░█▀█░█░█░▀█▀
echo ░█▀█░█░█░░█░░█▄▀▄█░█▀█░█▀▀░█▀▄░█▀▀░░█░░█░█░█▀▀░█░█░░█░
echo ░▀░▀░▀░▀░░▀░░▀░ ░▀ ▀░▀░▀▀▀░▀░▀░▀▀▀░▀▀▀░▀░▀░▀░░░▀▀▀░░▀░.com
echo   AnywhereInput v%AI_VERSION% - Remote Control Your PC
echo         by AnywhereInput.com Github: @Z-Hussein
echo.
goto :eof

REM ── Main Program ───────────────────────────────────────────────────────────
:main

REM Read the version from pyproject.toml so the banner never goes stale
set "AI_VERSION=dev"
for /f "tokens=2 delims==" %%v in ('findstr /b "version = " pyproject.toml 2^>nul') do set "AI_VERSION=%%v"
set "AI_VERSION=%AI_VERSION: =%"
set "AI_VERSION=%AI_VERSION:"=%"

:: ── Check Python ─────────────────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found! Please install Python 3.10+ from python.org
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)
for /f "tokens=*" %%a in ('python --version') do echo [OK] %%a

:: ── Activate venv ─────────────────────────────────────────────────────────
if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) else (
    echo [WARNING] Virtual environment not found. Running setup first...
    call scripts\windows\setup.bat
    if errorlevel 1 (
        echo [ERROR] Setup failed!
        pause
        exit /b 1
    )
    call .venv\Scripts\activate.bat
)

:: ── Verify anywhereinput is available ──────────────────────────────────────
python -c "import anywhereinput" >nul 2>&1
if errorlevel 1 (
    echo [WARNING] Package not found. Installing...
    pip install -e .
    if errorlevel 1 (
        echo [ERROR] Failed to install package!
        pause
        exit /b 1
    )
)

if defined TUNNEL goto :start_tunnel

:menu
set "TUNNEL="
call :print_banner
echo Select tunnel provider for remote access:
echo.
echo [1] Cloudflare Tunnel (Recommended - FREE, no account)
echo [2] Tailscale (FREE, requires Tailscale account)
echo [3] Pinggy.io (FREE, uses SSH, no install)
echo [4] Zrok2 (FREE, open source, 5GB/day)
echo [5] Local only (Same WiFi, no tunnel)
echo.
echo [S] Setup / Repair
echo [Q] Quit
echo.
set /p choice="Enter choice (1-5, S, Q): "

if "%choice%"=="1" set "TUNNEL=cloudflare"
if "%choice%"=="2" set "TUNNEL=tailscale"
if "%choice%"=="3" set "TUNNEL=pinggy"
if "%choice%"=="4" set "TUNNEL=zrok2"
if "%choice%"=="5" set "TUNNEL=local"
if defined TUNNEL goto :start_tunnel
if /I "%choice%"=="S" goto :setup
if /I "%choice%"=="Q" goto :quit
goto :menu

:start_tunnel
call :print_banner
if /I "%TUNNEL%"=="local" (
    echo [Local] Starting server ^(no tunnel^)...
) else (
    echo [%TUNNEL%] Starting tunnel...
)
python -m anywhereinput --tunnel %TUNNEL%
if errorlevel 1 (
    echo.
    echo [ERROR] Server failed to start (exit code: %errorlevel%)
    echo.
)
goto :end

:setup
call scripts\windows\setup.bat
goto :menu

:quit
exit /b 0

:end
echo.
echo Server stopped.
pause
if defined AI_ONESHOT exit /b 0
goto :menu
