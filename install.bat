@echo off
setlocal EnableExtensions
title NoneIT Agent Installer
cd /d "%~dp0"

echo ========================================
echo   NoneIT Agent - One-Click Installer
echo ========================================
echo.

rem Already inside the repo folder?
if exist "%~dp0app\main.py" if exist "%~dp0requirements.txt" goto :have_source

rem Already bootstrapped into .\noneit-agent\?
if exist "%~dp0noneit-agent\app\main.py" if exist "%~dp0noneit-agent\requirements.txt" (
    call "%~dp0noneit-agent\install.bat"
    exit /b %errorlevel%
)

set "TARGET_DIR=%~dp0noneit-agent"
echo [0/3] Downloading NoneIT Agent into "%TARGET_DIR%"...
set "BOOT_URL=https://github.com/civenz-035/noneit-agent/archive/refs/heads/master.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $ErrorActionPreference = 'Stop'; Add-Type -AssemblyName System.IO.Compression.FileSystem; $target = '%TARGET_DIR%'; $zip = Join-Path $env:TEMP ('noneit-agent-bootstrap-' + $PID + '.zip'); $dir = Join-Path $env:TEMP ('noneit-agent-bootstrap-' + $PID); if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }; Invoke-WebRequest -Uri '%BOOT_URL%' -OutFile $zip -UseBasicParsing; [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $dir); $src = Get-ChildItem -LiteralPath $dir -Directory | Select-Object -First 1; if (-not $src) { throw 'archive has no top-level folder' }; if (-not (Test-Path -LiteralPath $target)) { New-Item -ItemType Directory -Path $target | Out-Null }; Get-ChildItem -LiteralPath $src.FullName -Force | Copy-Item -Destination $target -Recurse -Force; Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue; Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue } catch { Write-Host ('[ERROR] Download failed: ' + $_.Exception.Message); exit 1 }"
if errorlevel 1 (
    echo [ERROR] Could not download NoneIT Agent from %BOOT_URL%
    echo         Check your internet connection or download the ZIP manually from the README.
    pause
    exit /b 1
)
if not exist "%TARGET_DIR%\app\main.py" (
    echo [ERROR] Download finished but "%TARGET_DIR%\app\main.py" is still missing.
    pause
    exit /b 1
)
echo [0/3] Source ready at "%TARGET_DIR%".
echo.
call "%TARGET_DIR%\install.bat"
exit /b %errorlevel%

:have_source
call :find_python
if defined PY_CMD goto :python_ready

where winget >nul 2>&1
if errorlevel 1 goto :python_missing

echo [INFO] Python 3.10+ not found. Attempting to install Python 3.12 via winget...
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
if not errorlevel 1 (
    call :find_python
    if defined PY_CMD goto :python_ready
)

:python_missing
echo [ERROR] Python 3.10+ not found.
echo         Please install Python 3.12 from https://www.python.org/downloads/
echo         Make sure to check "Add Python to PATH" during installation.
echo         Then close and reopen Command Prompt / PowerShell and run install.bat again.
pause
exit /b 1

:python_ready
echo [INFO] Using Python: %PY_CMD%

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment in .venv...
    %PY_CMD% -m venv .venv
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
    echo [3/3] .env already exists - keeping your settings.
)

echo.
echo [OK] Installation complete!
echo      Starting NoneIT Agent...
echo.
call "%~dp0start.bat"
exit /b %errorlevel%

:find_python
set "PY_CMD="
rem Check standard python (verify version AND skip Microsoft Store stub exit 9009)
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=python"
    exit /b 0
)
rem Check Python Launcher (py -3)
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py -3"
    exit /b 0
)
rem Check common per-user install paths (in case winget updated PATH after this shell opened)
for %%V in (313 312 311 310) do (
    if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" (
        "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=\"%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe\""
            exit /b 0
        )
    )
)
exit /b 0
