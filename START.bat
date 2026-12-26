@echo off
cd /d "%~dp0"
python "%~dp0start_live.py" %*
if errorlevel 1 pause
