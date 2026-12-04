@echo off
setlocal EnableExtensions
title Linear QWERTY MIDI — build installer
cd /d "%~dp0\.." || (
  echo ERROR: Could not open the keyboard folder: %~dp0..
  goto :fail
)

echo Working directory: %CD%
echo.

if not exist "dist\LinearQwertyMidi\LinearQwertyMidi.exe" (
  echo ERROR: Build the app first:
  echo   packaging\build.bat
  goto :fail
)

set "ISCC="
if defined INNO_SETUP_DIR if exist "%INNO_SETUP_DIR%\ISCC.exe" set "ISCC=%INNO_SETUP_DIR%\ISCC.exe"
if not defined ISCC if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" (
  set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
)
if not defined ISCC if exist "C:\Program Files\Inno Setup 6\ISCC.exe" (
  set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
)
if not defined ISCC (
  where ISCC >nul 2>&1
  if not errorlevel 1 set "ISCC=ISCC"
)

if not defined ISCC (
  echo ERROR: Inno Setup not found.
  echo Install Inno Setup 6 from https://jrsoftware.org/isinfo.php
  echo Or set INNO_SETUP_DIR to the folder that contains ISCC.exe
  goto :fail
)

echo Compiling installer...
echo   ISCC: %ISCC%
echo   Script: %~dp0installer.iss
echo   Output: %~dp0..\..\LinearQwertyMidi-setup.exe
echo.
"%ISCC%" "%~dp0installer.iss"
if errorlevel 1 (
  echo.
  echo ERROR: ISCC failed — see messages above.
  goto :fail
)

set "SETUP=%~dp0..\..\LinearQwertyMidi-setup.exe"
if not exist "%SETUP%" (
  echo ERROR: Expected output not found:
  echo   %SETUP%
  goto :fail
)

echo.
echo OK — installer at repo root (commit for git users):
echo   %SETUP%
goto :done

:fail
echo.
echo Build installer FAILED.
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