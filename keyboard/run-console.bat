@echo off
cd /d "%~dp0"
py -3 main.py --debug --keep-console --log-file logs\debug.log
if errorlevel 1 pause
