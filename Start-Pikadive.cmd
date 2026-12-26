@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
    echo Usage: Start-Pikadive.cmd user@host
    exit /b 2
)
if not exist ".venv\Scripts\python.exe" (
    echo Run windows\install_windows.bat first.
    exit /b 2
)
".venv\Scripts\python.exe" "deploy\portable\windows-client.py" "%~1"
exit /b %errorlevel%
