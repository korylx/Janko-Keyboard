@echo off
setlocal EnableExtensions
cd /d "%~dp0"

where py >nul 2>&1
if errorlevel 1 (
  echo Python not found. Install Python 3 from https://www.python.org/downloads/
  echo Then try again, or run: py -3 main.py
  pause
  exit /b 1
)

if not exist "native\lq_midi\lq_midi.dll" if not exist "lq_midi.dll" (
  echo lq_midi.dll not found. Compile it once with:
  echo   native\lq_midi\build.bat
  echo Then run run.bat again. packaging\build.bat is only needed for the frozen exe.
  pause
  exit /b 1
)

set "PYTHONW="
for /f "usebackq delims=" %%P in (`py -3 -c "import pathlib,sys; print(pathlib.Path(sys.executable).with_name('pythonw.exe'))"`) do set "PYTHONW=%%P"

if defined PYTHONW if exist "%PYTHONW%" (
  "%PYTHONW%" main.py
) else (
  py -3 main.py
)

if errorlevel 1 (
  echo.
  echo GUI failed to start. Try run-console.bat or: py -3 main.py --console
  pause
)
endlocal