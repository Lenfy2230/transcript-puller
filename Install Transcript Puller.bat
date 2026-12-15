@echo off
REM One-time setup: installs what Transcript Puller needs and adds Start menu + desktop shortcuts.
REM After this, open Transcript Puller from its icon - no black window. Safe to run again to repair.
cd /d "%~dp0"
echo Setting up Transcript Puller. This can take a few minutes the first time...
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo Python 3.10 or newer is needed. Install it from python.org ^(tick "Add to PATH"^), then run this again.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check --upgrade pip
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -U -r requirements.txt
if errorlevel 1 (
  echo.
  echo Install failed - see the messages above.
  pause
  exit /b 1
)
echo ok> ".venv\installed.ok"

REM remove the old launcher files from the previous version (your settings and transcripts are kept)
if exist "Start Transcript Puller.bat" del /q "Start Transcript Puller.bat"
if exist "start_mac_linux.command" del /q "start_mac_linux.command"
if exist "transcript_puller.py" del /q "transcript_puller.py"

echo Adding shortcuts...
".venv\Scripts\python.exe" -m tp.shortcuts

echo.
echo Done! Open "Transcript Puller" from your Start menu or desktop.
start "" ".venv\Scripts\pythonw.exe" "%~dp0Transcript Puller.pyw"
timeout /t 4 >nul
