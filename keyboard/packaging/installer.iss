; Optional Inno Setup script (install after build.bat).
; Adjust Source paths if your repo layout differs.

#define MyAppName "Silt"
#define MyAppVersion "1.5.3"
#define MyAppPublisher "Silt"
#define MyAppExeName "Silt.exe"

[Setup]
AppId={{8F2E9A1B-4C3D-4E5F-9A0B-1C2D3E4F5A6B}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
; Beside this script; PyInstaller output stays keyboard\dist\
OutputDir=.
OutputBaseFilename=Silt-setup
SetupIconFile=..\silt.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64

[Files]
Source: "..\dist\Silt\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent