@echo off
rem Starts G1R Lockpick Helper. The first start creates a private Python environment in .venv.
cd /d "%~dp0"
set "VPY=.venv\Scripts\python.exe"
%VPY% -c "import tkinter, pip" >nul 2>&1 && goto install

set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && goto create
set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && goto create
echo Python 3.10 or newer was not found.
echo Install it from https://www.python.org/downloads/windows/
echo In the installer tick "Add python.exe to PATH", then start run.bat again.
goto fail

:create
echo First start: setting up. This takes a few minutes and needs internet...
%PY% -m venv --clear .venv || goto fail

:install
%VPY% -m pip install -q --disable-pip-version-check -r app\requirements.txt || goto fail
%VPY% app\main.py || goto fail
exit /b 0

:fail
echo.
echo Something went wrong. If the setup is broken, delete the .venv folder and try again.
pause
exit /b 1
