@echo off
rem Starts Vibration DAS from the source code (no console window).
rem Extra arguments are passed on, for example:   "Start Vibration DAS.bat" --jki --connect
rem                                                "Start Vibration DAS.bat" --no-splash
cd /d "%~dp0"
set "PYW=.venv\Scripts\pythonw.exe"
if not exist "%PYW%" (
  echo The Python environment .venv was not found in %CD%
  echo Create it once with:
  echo    py -3.12 -m venv .venv
  echo    .venv\Scripts\pip install -r python\requirements.txt
  pause
  exit /b 1
)
start "" "%PYW%" "python\dashboard_scipy.py" %*
