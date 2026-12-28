@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PKG_VER=0.99.107-preview.15"
set "PKG_NAME=Windows.Devices.Midi2.%PKG_VER%.nupkg"
set "PKG_URL=https://github.com/microsoft/MIDI/releases/download/inbox-preview-15/%PKG_NAME%"
set "PKG_DIR=%~dp0packages\Windows.Devices.Midi2.%PKG_VER%"
set "GEN_DIR=%~dp0generated"
set "OUT_DLL=%~dp0lq_midi.dll"

echo Building lq_midi.dll (Windows MIDI Services virtual device)

where cl >nul 2>&1
if not errorlevel 1 goto :have_compiler

set "VSWHERE="
if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not defined VSWHERE if exist "%ProgramFiles%\Microsoft Visual Studio\Installer\vswhere.exe" set "VSWHERE=%ProgramFiles%\Microsoft Visual Studio\Installer\vswhere.exe"
if not defined VSWHERE (
  echo ERROR: Visual Studio C++ tools are not installed.
  echo lq_midi.dll must be compiled with Microsoft MSVC. Any current Visual Studio with the C++ tools works.
  echo Install the current Build Tools, then reopen this window:
  echo   winget install --id Microsoft.VisualStudio.BuildTools -e --override "--wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
  echo Or install Visual Studio with the Desktop development with C++ workload.
  echo After that, run native\lq_midi\build.bat again. packaging\build.bat is only needed for the frozen exe.
  exit /b 1
)

set "VSINSTALL="
for /f "usebackq delims=" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSINSTALL=%%I"
if not defined VSINSTALL (
  echo ERROR: Visual Studio is installed, but the C++ tools are missing.
  echo Add the Desktop development with C++ workload, or rerun:
  echo   winget install --id Microsoft.VisualStudio.BuildTools -e --override "--wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
  exit /b 1
)

call "%VSINSTALL%\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 (
  echo ERROR: vcvars64.bat failed.
  exit /b 1
)

:have_compiler

if not exist "%PKG_DIR%\ref\native\Windows.Devices.Midi2.winmd" (
  echo Downloading %PKG_NAME% ...
  if not exist "%~dp0packages" mkdir "%~dp0packages"
  powershell -NoProfile -Command "Invoke-WebRequest -Uri '%PKG_URL%' -OutFile '%~dp0packages\%PKG_NAME%'"
  if errorlevel 1 (
    echo ERROR: Failed to download %PKG_URL%
    exit /b 1
  )
  copy /Y "%~dp0packages\%PKG_NAME%" "%~dp0packages\%PKG_NAME%.zip" >nul
  powershell -NoProfile -Command "Expand-Archive -Force -Path '%~dp0packages\%PKG_NAME%.zip' -DestinationPath '%PKG_DIR%'"
  if errorlevel 1 (
    echo ERROR: Failed to extract %PKG_NAME%
    exit /b 1
  )
)

set "CPPWINRT="
for /f "delims=" %%F in ('where cppwinrt.exe 2^>nul') do if not defined CPPWINRT set "CPPWINRT=%%F"
if not defined CPPWINRT if defined WindowsSdkVerBinPath if exist "%WindowsSdkVerBinPath%cppwinrt.exe" set "CPPWINRT=%WindowsSdkVerBinPath%cppwinrt.exe"
if not defined CPPWINRT if defined WindowsSdkDir if defined WindowsSDKVersion if exist "%WindowsSdkDir%bin\%WindowsSDKVersion%\x64\cppwinrt.exe" set "CPPWINRT=%WindowsSdkDir%bin\%WindowsSDKVersion%\x64\cppwinrt.exe"
if not defined CPPWINRT (
  echo ERROR: cppwinrt.exe not found. Install a Windows 11 SDK.
  exit /b 1
)

if exist "%GEN_DIR%" rmdir /s /q "%GEN_DIR%"
mkdir "%GEN_DIR%"
"%CPPWINRT%" -input "%PKG_DIR%\ref\native\Windows.Devices.Midi2.winmd" -reference sdk -output "%GEN_DIR%"
if errorlevel 1 (
  echo ERROR: cppwinrt projection failed.
  exit /b 1
)

set "CPPWINRT_INC="
if defined WindowsSdkDir if defined WindowsSDKVersion if exist "%WindowsSdkDir%Include\%WindowsSDKVersion%\cppwinrt\winrt\base.h" set "CPPWINRT_INC=%WindowsSdkDir%Include\%WindowsSDKVersion%\cppwinrt"
if not defined CPPWINRT_INC (
  echo ERROR: C++/WinRT headers not found in the Windows SDK.
  exit /b 1
)

cl /nologo /std:c++20 /EHsc /O2 /LD /W3 /MD /DUNICODE /D_UNICODE /DWIN32_LEAN_AND_MEAN ^
  /I "%GEN_DIR%" /I "%CPPWINRT_INC%" ^
  "%~dp0lq_midi.cpp" ^
  /Fe:"%OUT_DLL%" ^
  /link /DEF:"%~dp0lq_midi.def" windowsapp.lib ole32.lib
if errorlevel 1 (
  echo ERROR: cl.exe failed to build lq_midi.dll
  exit /b 1
)

if not exist "%PKG_DIR%\runtimes\win-x64\native\Windows.Devices.Midi2.dll" (
  echo ERROR: NuGet runtime Windows.Devices.Midi2.dll is missing.
  exit /b 1
)
if not exist "%PKG_DIR%\runtimes\win-x64\native\Windows.Devices.Midi2.pri" (
  echo ERROR: NuGet runtime Windows.Devices.Midi2.pri is missing.
  exit /b 1
)
copy /Y "%PKG_DIR%\runtimes\win-x64\native\Windows.Devices.Midi2.dll" "%~dp0Windows.Devices.Midi2.dll" >nul
if errorlevel 1 (
  echo ERROR: Failed to copy Windows.Devices.Midi2.dll
  exit /b 1
)
copy /Y "%PKG_DIR%\runtimes\win-x64\native\Windows.Devices.Midi2.pri" "%~dp0Windows.Devices.Midi2.pri" >nul
if errorlevel 1 (
  echo ERROR: Failed to copy Windows.Devices.Midi2.pri
  exit /b 1
)

echo Built %OUT_DLL%
exit /b 0
