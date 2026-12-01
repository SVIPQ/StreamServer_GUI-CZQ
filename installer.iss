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
; 固定安装目录名，不带版本号后缀
DefaultDirName={autopf}\{#MyAppExeBase}
DefaultGroupName={#MyAppName}
UsePreviousAppDir=no
DisableDirPage=no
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
; 若打包目录下存在 app.ico，一并释放到安装目录作为备用图标源
Source: "app.ico"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
; 固定名称的唯一桌面与开始菜单快捷方式，覆盖旧版，直接读取 EXE 内置图标
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; IconIndex: 0
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeBase}_{#AppVersion}.exe"; IconIndex: 0
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"

[UninstallDelete]
Type: files; Name: "{app}\auto.key"
Type: files; Name: "{app}\auto.crt"
Type: files; Name: "{app}\*.key"
Type: files; Name: "{app}\*.crt"
Type: files; Name: "{app}\*.log"
Type: files; Name: "{app}\mediamtx.yml"
Type: files; Name: "{app}\server_config.json"
Type: dirifempty; Name: "{app}"

[Code]
procedure KillRunningProcesses();
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/F /IM {#MyAppExeBase}*.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM mediamtx.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure RemovePreviousVersion();
var
  UninstallPath: string;
  ResultCode: Integer;
  PfDir: string;
  TargetAppDir: string;
  FindRec: TFindRec;
  CandidateDir: string;
begin
  // 1. 若存在已注册的旧版本卸载程序，先执行静默卸载
  if RegQueryStringValue(
    HKLM,
    'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{8E6B3A7A-6C4E-4C1E-9B2A-5F1A7D9C2E01}_is1',
    'UninstallString',
    UninstallPath
  ) then
  begin
    UninstallPath := RemoveQuotes(UninstallPath);
    if FileExists(UninstallPath) then
      Exec(UninstallPath, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;

  // 2. 删除 Program Files 下所有历史版本目录（含带版本号旧目录及旧版同名目录），实现干净覆盖
  TargetAppDir := ExpandConstant('{app}');
  PfDir := ExpandConstant('{autopf}');
  if FindFirst(AddBackslash(PfDir) + '{#MyAppExeBase}*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
        begin
          if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
          begin
            CandidateDir := AddBackslash(PfDir) + FindRec.Name;
            DelTree(CandidateDir, True, True, True);
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;

  if DirExists(TargetAppDir) then
    DelTree(TargetAppDir, True, True, True);

  // 3. 清理残留的旧版桌面与开始菜单快捷方式（含公共桌面与当前用户桌面）
  DeleteFile(ExpandConstant('{autodesktop}\{#MyAppName}*.lnk'));
  DeleteFile(ExpandConstant('{userdesktop}\{#MyAppName}*.lnk'));
  DelTree(ExpandConstant('{group}'), True, True, True);
end;

function InitializeSetup(): Boolean;
begin
  KillRunningProcesses();
  Result := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    KillRunningProcesses();
    RemovePreviousVersion();
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  AppDir: string;
begin
  if CurUninstallStep = usUninstall then
  begin
    KillRunningProcesses();
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    AppDir := ExpandConstant('{app}');
    if DirExists(AppDir) then
    begin
      DeleteFile(AddBackslash(AppDir) + 'auto.key');
      DeleteFile(AddBackslash(AppDir) + 'auto.crt');
      DeleteFile(AddBackslash(AppDir) + 'mediamtx.yml');
      DeleteFile(AddBackslash(AppDir) + 'server_config.json');
      // 如需在卸载时连同安装目录中其余残留文件一并彻底删除，可取消下方注释：
      // DelTree(AppDir, True, True, True);
    end;
  end;
end;
```[cite: 15, 16]