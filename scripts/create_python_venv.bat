@echo off

setlocal

cd %~dp0\..\..

if exist venv\Scripts\python.exe (
    echo Python virtual environment already created, exiting
    exit /B
)

rem PyRI requires Python 3.11 to 3.14
py -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 14) else 'PyRI requires Python 3.11 to 3.14')"
if %errorlevel% neq 0 exit /b %errorlevel%

py -m venv venv
if %errorlevel% neq 0 exit /b %errorlevel%
venv\Scripts\python -m pip install --upgrade pip
