@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run INSTALL-WINDOWS.cmd first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" nightscanners.py
if errorlevel 1 pause
