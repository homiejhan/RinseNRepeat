@echo off
rem Double-click to start RinseNRepeat on Windows.
rem The first run sets it up, which needs Python 3.9 or newer and an internet connection.
cd /d "%~dp0" || exit /b 1
rem Setup creates .venv\setup-complete once everything is installed. Without it,
rem setup was cut short (say, the window was closed) and starts over from scratch.
if exist ".venv\setup-complete" goto run

echo Setting up RinseNRepeat (first run only)...
if exist ".venv" rmdir /s /q .venv
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m venv .venv
) else (
    python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
type nul > ".venv\setup-complete"

:run
start "" ".venv\Scripts\pythonw.exe" run.py
exit /b 0

:nopython
echo.
echo Python 3 isn't installed. Get it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer. Then double-click this file again.
pause
exit /b 1

:failed
echo.
echo Couldn't install what RinseNRepeat needs. Check your internet connection and try again.
rmdir /s /q .venv
pause
exit /b 1
