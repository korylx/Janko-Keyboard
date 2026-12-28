@echo off
cd /d "%~dp0"
if not exist "native\lq_midi\lq_midi.dll" if not exist "lq_midi.dll" (
  echo lq_midi.dll not found. Compile it once with:
  echo   native\lq_midi\build.bat
  echo Then run run-console.bat again.
  pause
  exit /b 1
)
py -3 main.py --debug --keep-console --log-file logs\debug.log
if errorlevel 1 pause
