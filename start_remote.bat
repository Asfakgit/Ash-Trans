@echo off
rem Open Ash Trans from any phone or browser, anywhere, at a fixed https address (Tailscale Funnel).
rem One-time setup: install Tailscale from https://tailscale.com/download and sign in.
rem The first run may show a link to allow Funnel: open it, click Enable.
rem Anyone with the link can use Ash Trans, unless you add a login (auth.json, see README.md).
rem Funnel stays on until:  tailscale funnel --https=443 off
setlocal
cd /d "%~dp0"
set PORT=7860

set TS=tailscale
where tailscale >nul 2>nul || set TS="%ProgramFiles%\Tailscale\tailscale.exe"
%TS% version >nul 2>nul || (
  echo Tailscale is not installed. Get it from https://tailscale.com/download and sign in.
  pause
  exit /b 1
)
set TSIP=
for /f %%i in ('%TS% ip -4 2^>nul') do if not defined TSIP set TSIP=%%i
if not defined TSIP (
  echo Tailscale is not signed in. Open Tailscale from the Start menu and log in, then run this again.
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
rem If a login is set up, never publish a server that started without it
set CODE=
for /f %%c in ('curl -s -o NUL -w "%%{http_code}" http://127.0.0.1:%PORT%/config') do set CODE=%%c
if exist auth.json if "%CODE%"=="200" (
  echo Ash Trans is running WITHOUT a login. Close the "Ash Trans server" window, then run this again.
  pause
  exit /b 1
)

%TS% funnel --bg %PORT% >nul
set URL=
for /f "tokens=1" %%u in ('%TS% funnel status ^| findstr /b "https://"') do if not defined URL set URL=%%u

echo.
echo Ash Trans is online at:  %URL%
echo Open it in the phone app or any browser.
if not exist auth.json echo There is no login: anyone with the link can use it.
echo It stays online while the "Ash Trans server" window is open and this PC is awake.
pause
