@echo off
rem Same as "Start Vibration DAS.bat" but keeps a console window open so error messages stay visible.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment .venv was not found in %CD%
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "python\dashboard_scipy.py" %*
if errorlevel 1 pause
