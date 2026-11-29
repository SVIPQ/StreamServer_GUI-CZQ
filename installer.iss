#define MyAppName "Czq-流媒体推流控制台"
#define MyAppExeBase "Czq-流媒体推流控制台"
#define MyAppPublisher "Czq"

#ifndef AppVersion
  #define AppVersion "v2.0.0.2"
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
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
WizardSizePercent=105
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#MyAppExeBase}_{#AppVersion}.exe
PrivilegesRequired=admin
CloseApplications=yes
RestartApplications=no

[Messages]
SetupAppTitle=安装 - {#MyAppName} {#AppVersion}
SetupWindowTitle=安装 - {#MyAppName} {#AppVersion}
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonInstall=立即安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
ClickNext=请点击“下一步”继续，或点击“取消”退出安装向导。
SelectDirLabel3=安装程序将把 {#MyAppName} 安装到以下文件夹。
SelectDirBrowseLabel=若要继续，请点击“下一步”。如果要选择其他文件夹，请点击“浏览”。
DiskSpaceMBLabel=至少需要 [mb] MB 可用磁盘空间。
InstallingLabel=正在安装 {#MyAppName}，请稍候...
FinishedHeadingLabel=正在完成 {#MyAppName} 安装向导
FinishedLabelNoIcons=安装程序已在您的计算机上完成 {#MyAppName} 的安装。
FinishedLabel=安装程序已在您的计算机上完成 {#MyAppName} 的安装。您可以点击快捷方式运行程序。
RunEntryExec=安装完成后立即启动 {#MyAppName}

[Files]
Source: "dist\{#MyAppExeBase}_{#AppVersion}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autodesktop}\Czq-流媒体推流控制台 {#AppVersion}"; Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; WorkingDir: "{app}"
Name: "{group}\Czq-流媒体推流控制台 {#AppVersion}"; Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; WorkingDir: "{app}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; Description: "立即启动 {#MyAppName}"; Flags: nowait postskip runasoriginaluser; Check: WizardSilent = False

[Code]
function InitializeSetup(): Boolean;
var
  ResultCode: Integer;
begin
  // 安装前自动关闭可能正在运行的旧版控制台与 MediaMTX 引擎，避免文件被占用
  Exec('taskkill.exe', '/F /IM {#MyAppExeBase}*.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM mediamtx.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := True;
end;