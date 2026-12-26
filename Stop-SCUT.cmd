@echo off
title Pikadive - SCUT
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -u windows\scut.py stop
if errorlevel 1 pause
