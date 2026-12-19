@echo off
setlocal EnableExtensions
title NoneIT Agent
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Virtual environment not found. Running install.bat first...
    call "%~dp0install.bat"
    exit /b %errorlevel%
)

if not exist ".env" (
    copy /Y ".env.example" ".env" >nul
)

rem Load .env into current process environment
for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if not "%%~A"=="" set "%%~A=%%~B"
)

if "%APP_HOST%"=="" set "APP_HOST=127.0.0.1"
if "%APP_PORT%"=="" set "APP_PORT=8000"

set "APP_URL=http://%APP_HOST%:%APP_PORT%/ui/"
echo Starting NoneIT Agent at %APP_URL%
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; Start-Process '%APP_URL%'"

".venv\Scripts\python.exe" -m uvicorn app.main:app --host %APP_HOST% --port %APP_PORT%
pause
