@echo off
setlocal EnableExtensions
cd /d "%~dp0\.."
echo Building Linear QWERTY MIDI (Windows Python only — not WSL)
echo Working directory: %CD%
echo.

where py >nul 2>&1
if errorlevel 1 (
  echo ERROR: Windows "py" launcher not found. Install Python 3 from python.org
  goto :fail
)

py -3 -c "import sys; sys.exit(0 if sys.platform == 'win32' else 1)" >nul 2>&1
if errorlevel 1 (
  echo ERROR: This build must run under Windows Python, not WSL/Linux.
  echo Open cmd in the keyboard folder on Windows and run: packaging\build.bat
  goto :fail
)

py -3 -c "import PySide6" >nul 2>&1
if errorlevel 1 (
  echo PySide6 not installed. Installing from requirements.txt...
  py -3 -m pip install -r requirements.txt
  if errorlevel 1 (
    echo ERROR: pip install -r requirements.txt failed.
    goto :fail
  )
)

py -3 -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
  echo PyInstaller not installed. Installing for this user...
  py -3 -m pip install pyinstaller
  if errorlevel 1 (
    echo ERROR: pip install pyinstaller failed.
    goto :fail
  )
)

echo Checking Python imports (packaging graph)...
py -3 -m unittest test_packaging_imports -q
if errorlevel 1 (
  echo ERROR: test_packaging_imports failed — fix imports before building.
  goto :fail
)

echo Running PyInstaller...
py -3 -m PyInstaller --noconfirm packaging\keyboard_midi.spec
if errorlevel 1 (
  echo ERROR: PyInstaller failed — see messages above.
  goto :fail
)

if not exist "dist\LinearQwertyMidi\LinearQwertyMidi.exe" (
  echo ERROR: Expected exe not found under dist\LinearQwertyMidi
  goto :fail
)
copy /Y "packaging\ship\config.json" "dist\LinearQwertyMidi\config.json" >nul
echo Placed clean default config.json next to the exe.

py -3 packaging\verify_dist.py dist\LinearQwertyMidi
if errorlevel 1 goto :fail

echo.
echo OK — built:
echo   %CD%\dist\LinearQwertyMidi\LinearQwertyMidi.exe
echo Zip that whole folder for end users. They still install loopMIDI separately.
goto :done

:fail
echo.
echo Build FAILED.
if /i not "%BUILD_BAT_NO_PAUSE%"=="1" (
  echo Press any key to close...
  pause >nul
)
endlocal
exit /b 1

:done
if /i not "%BUILD_BAT_NO_PAUSE%"=="1" (
  echo Press any key to close...
  pause >nul
)
endlocal
exit /b 0