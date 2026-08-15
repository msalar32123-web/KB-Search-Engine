@echo off
setlocal
title KB Search Production v3
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel% neq 0 (
  echo Python 3 was not found. Install Python 3.10+ and run this file again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  python -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --disable-pip-version-check -q -r requirements.txt

if "%KB_ADMIN_TOKEN%"=="" set KB_ADMIN_TOKEN=kb-local-admin-change-me

echo.
echo KB Search:  http://127.0.0.1:8080
echo Crawler:    http://127.0.0.1:8080/admin
echo Local admin token: %KB_ADMIN_TOKEN%
echo.
python app.py
pause
