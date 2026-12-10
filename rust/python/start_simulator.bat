@echo off
cd /d "%~dp0"
py -3.12 simulator_server.py
if errorlevel 1 pause
