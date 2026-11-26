@echo off
rem Ash Trans from anywhere (any Wi-Fi or mobile data) at your fixed ngrok address.
rem First time:  start_remote.bat your-name.ngrok-free.dev   (the address is remembered)
rem Keep this window open; closing it turns the public link off.
setlocal
cd /d "%~dp0"
set PORT=7860

if not "%~1"=="" (
  > .ngrok_domain echo %~1
)
if not exist .ngrok_domain (
  echo Give your ngrok address once, e.g.:  start_remote.bat my-name.ngrok-free.dev
  pause
  exit /b 1
)
set /p DOMAIN=<.ngrok_domain
set DOMAIN=%DOMAIN:https://=%
set DOMAIN=%DOMAIN: =%

where ngrok >nul 2>nul || (
  echo ngrok is not installed. Run:  winget install ngrok.ngrok   then open a new window.
  pause
  exit /b 1
)
if not exist auth.json (
  echo auth.json is missing: it holds the login that protects the public link.
  echo Create it as described in README.md, "Use it from your phone".
  pause
  exit /b 1
)
tasklist /fi "imagename eq ngrok.exe" | find /i "ngrok.exe" >nul && (
  echo ngrok is already running ^(a free account allows one at a time^). Close it first.
  pause
  exit /b 1
)

rem Start Ash Trans in its own minimized window if it isn't running yet
netstat -ano | find ":%PORT% " | find "LISTENING" >nul || (
  echo Starting Ash Trans...
  start "Ash Trans server" /min ".venv\Scripts\python.exe" app.py
)
echo Waiting for Ash Trans to start...
for /l %%i in (1,1,120) do (
  netstat -ano | find ":%PORT% " | find "LISTENING" >nul && goto ready
  timeout /t 1 /nobreak >nul
)
echo Ash Trans did not start. Look at the "Ash Trans server" window for the error.
pause
exit /b 1

:ready
rem Never publish a server that opens without the login
for /f %%c in ('curl -s -o NUL -w "%%{http_code}" http://127.0.0.1:%PORT%/config') do set CODE=%%c
if "%CODE%"=="200" (
  echo Ash Trans is running WITHOUT a login. Close the "Ash Trans server" window, then run this again.
  pause
  exit /b 1
)

echo.
echo Ash Trans is online at:  https://%DOMAIN%
echo Enter that address in the Android app. Keep this window open.
echo.
ngrok http --url=https://%DOMAIN% %PORT%
