@echo off
rem Builds dist\VibrationDAS\VibrationDAS.exe (needs the .venv and PyInstaller).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Python environment .venv was not found in %CD%
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -c "import PyInstaller" 2>nul || ".venv\Scripts\pip.exe" install -r python\requirements-build.txt
".venv\Scripts\python.exe" scripts\build_exe.py
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)
echo.
echo Done: %CD%\dist\VibrationDAS\VibrationDAS.exe
pause
