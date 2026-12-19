@echo off
setlocal EnableExtensions
title NoneIT Agent Installer
cd /d "%~dp0"

echo ========================================
echo   NoneIT Agent - One-Click Installer
echo ========================================
echo.

if exist "%~dp0app\main.py" if exist "%~dp0requirements.txt" goto :have_source
echo [0/3] NoneIT Agent source not found here - downloading from master...
set "BOOT_URL=https://github.com/civenz-035/noneit-agent/archive/refs/heads/master.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $zip = Join-Path $env:TEMP ('noneit-agent-bootstrap-' + $PID + '.zip'); $dir = Join-Path $env:TEMP ('noneit-agent-bootstrap-' + $PID); Invoke-WebRequest -Uri '%BOOT_URL%' -OutFile $zip -UseBasicParsing; Expand-Archive -LiteralPath $zip -DestinationPath $dir -Force; $src = Get-ChildItem -LiteralPath $dir -Directory | Select-Object -First 1; if (-not $src) { throw 'archive has no top-level folder' }; Get-ChildItem -LiteralPath $src.FullName -Force | Copy-Item -Destination (Get-Location).Path -Recurse -Force; Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue; Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue } catch { Write-Host ('[ERROR] Download failed: ' + $_.Exception.Message); exit 1 }"
if errorlevel 1 (
    echo [ERROR] Could not download NoneIT Agent from %BOOT_URL%
    echo         Check your internet connection or download the ZIP manually from the README.
    pause
    exit /b 1
)
if not exist "%~dp0app\main.py" (
    echo [ERROR] Download finished but app\main.py is still missing.
    pause
    exit /b 1
)
echo [0/3] Source ready.
echo.

:have_source
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ not found. Please install Python from https://www.python.org/downloads/
    echo         Make sure to check "Add Python to PATH".
    pause
    exit /b 1
)

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    python --version
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [1/3] Virtual environment already exists.
)

echo [2/3] Installing Python dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

if not exist ".env" (
    echo [3/3] Creating .env from .env.example...
    copy /Y ".env.example" ".env" >nul
) else (
    echo [3/3] .env already exists (keeping your settings).
)

echo.
echo [OK] Installation complete!
echo      Starting NoneIT Agent...
echo.
call "%~dp0start.bat"
