@echo off
title Pikadive - SCUT
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" -u windows\scut.py %*
if errorlevel 1 (
    echo Pikadive could not start or was disconnected. See the message above.
    pause
    exit /b 1
)
