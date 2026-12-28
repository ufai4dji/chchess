; Inno Setup 7: установщик ch∞ss для Windows x64.
; Откройте этот файл в Inno Setup 7 Compiler и нажмите Build > Compile,
; либо запустите: powershell -File packaging\build_installer.ps1
; Перед компиляцией должна существовать папка dist\ch∞ss со сборкой из build_exe.ps1.

#define MyAppName "ch∞ss"
#define MyAppVersion "1.0.1"
#define MyAppExeName "ch∞ss.exe"
#define MyAppPublisher "ch∞ss contributors"
#define MyAppURL "https://github.com/ufai4dji/chchess"

[Setup]
AppId={{B70A632F-9D74-4D97-8F09-59B28C20C5A4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases/latest
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=chchess-setup-{#MyAppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion=1.0.1.0
VersionInfoProductName={#MyAppName}
VersionInfoDescription=Установщик игры {#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoCopyright=Copyright (C) 2026 ch∞ss contributors

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\ch∞ss\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\engine\COPYING.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion
Source: "..\assets\engine\README.md"; DestDir: "{app}\licenses"; DestName: "Fairy-Stockfish-README.md"; Flags: ignoreversion
Source: "..\assets\pieces\wikipedia\LICENSE.md"; DestDir: "{app}\licenses"; DestName: "chessboardjs-MIT.md"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
