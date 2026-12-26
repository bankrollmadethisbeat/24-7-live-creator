@echo off
cd /d "%~dp0"
python "%~dp0engine.py" --stop
echo Live stopped.
