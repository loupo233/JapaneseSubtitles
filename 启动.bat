@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto missing
py -3.11 --version >nul 2>nul
if errorlevel 1 goto missing
if not exist ".venv\Scripts\python.exe" (
  py -3.11 -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto failed
exit /b
:missing
echo Please install 64-bit Python 3.11 from https://www.python.org/downloads/
echo Enable the Python launcher during installation, then run this file again.
pause
exit /b 1
:failed
echo Setup or launch failed. See the error above.
pause
exit /b 1
