; Optional Inno Setup script (install after build.bat).
; Adjust Source paths if your repo layout differs.

#define MyAppName "Linear QWERTY MIDI"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Linear QWERTY MIDI"
#define MyAppExeName "LinearQwertyMidi.exe"

[Setup]
AppId={{8F2E9A1B-4C3D-4E5F-9A0B-1C2D3E4F5A6B}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
; Keyboard project root (versioned in git; PyInstaller output stays under dist/)
OutputDir=..
OutputBaseFilename=LinearQwertyMidi-setup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64

[Files]
Source: "..\dist\LinearQwertyMidi\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent