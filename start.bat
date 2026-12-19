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

rem Auto port detection: pick the first free port starting from APP_PORT
set "CHOSEN_PORT="
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "$h = '%APP_HOST%'; $b = [int]'%APP_PORT%'; $ip = [System.Net.IPAddress]::Parse($h); for ($p = $b; $p -lt ($b + 20); $p++) { try { $l = [System.Net.Sockets.TcpListener]::new($ip, $p); $l.Start(); $l.Stop(); Write-Output $p; break } catch {} }"`) do set "CHOSEN_PORT=%%P"

if "%CHOSEN_PORT%"=="" (
    echo [ERROR] Could not find an available port starting from %APP_PORT%.
    pause
    exit /b 1
)
if not "%CHOSEN_PORT%"=="%APP_PORT%" (
    echo [INFO] Port %APP_PORT% already in use, switching to port %CHOSEN_PORT%.
)
set "APP_PORT=%CHOSEN_PORT%"

set "APP_URL=http://%APP_HOST%:%APP_PORT%/ui/"
set "HEALTH_URL=http://%APP_HOST%:%APP_PORT%/api/health"
echo Starting NoneIT Agent at %APP_URL%
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for ($i=0; $i -lt 30; $i++) { try { $r = Invoke-WebRequest -Uri '%HEALTH_URL%' -UseBasicParsing -TimeoutSec 1; if ($r.StatusCode -eq 200) { break } } catch {}; Start-Sleep -Milliseconds 500 }; Start-Process '%APP_URL%'"

".venv\Scripts\python.exe" -m uvicorn app.main:app --host %APP_HOST% --port %APP_PORT%
pause
