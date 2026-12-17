@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import sys,struct,tkinter; assert (3,11) <= sys.version_info[:2] <= (3,13) and struct.calcsize('P')==8" >nul 2>&1
if errorlevel 1 (
 echo Install 64-bit Python 3.11-3.13 with Tk and the Python launcher from python.org.
 pause
 exit /b 1
)
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -c "import cv2,numpy,tkinter,cryptography; print('NIGHTSCANNERS_DESKTOP_DEPENDENCIES_PASS')"
if errorlevel 1 goto fail
call NIGHTSCANNERS.cmd
exit /b %errorlevel%
:fail
echo Installation failed. Check the errors above.
pause
exit /b 1
