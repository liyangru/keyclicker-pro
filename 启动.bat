@echo off
cd /d "%~dp0"
where pythonw.exe >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw.exe "%~dp0main.py"
    exit /b
)
where python.exe >nul 2>nul
if %errorlevel%==0 (
    python "%~dp0main.py"
    exit /b
)
echo Python 3.9+ not found.
pause
