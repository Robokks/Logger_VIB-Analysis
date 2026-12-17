@echo off
cd /d "%~dp0.."
start "" ".venv\Scripts\pythonw.exe" "python\dashboard_scipy.py" --jki --connect
