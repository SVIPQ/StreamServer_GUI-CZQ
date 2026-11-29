#define MyAppName "Czq-流媒体推流控制台"
#define MyAppExeBase "Czq-流媒体推流控制台"
#define MyAppPublisher "Czq"

#ifndef AppVersion
  #define AppVersion "v1.0.2"
#endif

[Setup]
AppId={{8E6B3A7A-6C4E-4C1E-9B2A-5F1A7D9C2E01}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppExeBase}_{#AppVersion}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=installer_output
OutputBaseFilename=Setup_{#MyAppExeBase}_{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#MyAppExeBase}_{#AppVersion}.exe

[Files]
Source: "dist\{#MyAppExeBase}_{#AppVersion}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autodesktop}\{#MyAppName} {#AppVersion}"; Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; WorkingDir: "{app}"
Name: "{group}\{#MyAppName} {#AppVersion}"; Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; WorkingDir: "{app}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; Description: "立即启动 {#MyAppName}"; Flags: nowait postskip unchecked