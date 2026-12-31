; 微双开 · Inno Setup 安装脚本（按当前用户安装，无需管理员权限）
; 编译：ISCC.exe installer.iss（需先执行 PyInstaller 生成 dist\WeChatDuo）

#define MyAppName "微双开"
#define MyAppVersion "1.3.0"
#define MyAppExeName "WeChatDuo.exe"
#define MyAppPublisher "WeChatDuo"
#define MyAppId "{{8F3C2B7A-5D4E-4A91-9C2B-7E6F1A0D3C84}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion=1.3.0.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} 安装程序
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion=1.3.0.0
DefaultDirName={autopf}\WeChatDuo
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=dist
OutputBaseFilename=WeChatDuo-Setup-{#MyAppVersion}
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
WizardStyle=modern
ShowLanguageDialog=no
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "installer\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
Source: "dist\WeChatDuo\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "微信双开小工具"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "微信双开小工具"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即运行 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Code]
const
  WebView2ClientGuid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  AppMutexLocal = 'Local\WeChatDuo_SingleInstance_v1';
  AppMutexPlain = 'WeChatDuo_SingleInstance_v1';
  WebView2Url = 'https://developer.microsoft.com/zh-cn/microsoft-edge/webview2/';

function ReadPv(const RootKey: Integer; const SubKey: String; var Version: String): Boolean;
var
  Pv: String;
begin
  Result := False;
  if RegQueryStringValue(RootKey, SubKey, 'pv', Pv) then
  begin
    Pv := Trim(Pv);
    if (Pv <> '') and (Pv <> '0.0.0.0') then
    begin
      Version := Pv;
      Result := True;
    end;
  end;
end;

{ 检测 WebView2 Evergreen 运行时：机器级（64 位视图 / WOW6432Node / 32 位视图）与当前用户级 }
function GetWebView2Version(var Version: String): Boolean;
var
  SubKey: String;
begin
  Version := '';
#ifdef FORCE_MISSING_WEBVIEW2
  { 仅用于验证“未安装 WebView2”分支的测试编译 }
  Result := False;
  Exit;
#endif
  SubKey := 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2ClientGuid;
  Result :=
    ReadPv(HKLM, SubKey, Version) or
    ReadPv(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2ClientGuid, Version) or
    ReadPv(HKLM32, SubKey, Version) or
    ReadPv(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WebView2ClientGuid, Version);
end;

function IsAppRunning(): Boolean;
begin
  Result := CheckForMutexes(AppMutexLocal) or CheckForMutexes(AppMutexPlain);
end;

{ 安装前：如果微双开正在运行（含收进托盘），先请用户确认并关闭它，避免覆盖正在使用的文件 }
function StopRunningApp(): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  if not IsAppRunning() then
    Exit;

  Log('检测到微双开正在运行');
  if not WizardSilent then
  begin
    if MsgBox('微双开正在运行。' + #13#10 + #13#10 +
              '安装前需要先退出它（包括右下角托盘里的图标）。是否现在自动关闭微双开并继续？',
              mbConfirmation, MB_YESNO) <> IDYES then
    begin
      Result := False;
      Exit;
    end;
  end;

  Exec('taskkill.exe', '/IM WeChatDuo.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Log('已结束正在运行的微双开，taskkill 退出码: ' + IntToStr(ResultCode));
  Sleep(700);
end;

function InitializeSetup(): Boolean;
var
  Version: String;
  ErrorCode: Integer;
begin
  Result := True;

  if not StopRunningApp() then
  begin
    Result := False;
    Exit;
  end;

  if GetWebView2Version(Version) then
  begin
    Log('WebView2 运行时: 已安装，版本 ' + Version);
  end
  else
  begin
    Log('WebView2 运行时: 未检测到');
    if WizardSilent then
      Exit;

    if MsgBox('微双开需要 Microsoft Edge WebView2 运行时来显示界面，' + #13#10 +
              '但当前系统尚未检测到它。' + #13#10 + #13#10 +
              '是否现在打开官方下载页面？（安装完成后重新运行本安装程序即可）',
              mbConfirmation, MB_YESNO) = IDYES then
    begin
      ShellExec('open', WebView2Url, '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
      Result := False;
      Exit;
    end;

    if MsgBox('没有 WebView2 运行时，微双开启动后将无法显示界面。' + #13#10 +
              '仍要继续安装吗？', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
      Result := False;
  end;
end;

{ 卸载前同样先关闭正在运行的微双开，保证程序文件能够被完整删除 }
function InitializeUninstall(): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  if not IsAppRunning() then
    Exit;

  Log('卸载前检测到微双开正在运行');
  if not UninstallSilent then
  begin
    if MsgBox('微双开正在运行。' + #13#10 + #13#10 +
              '卸载前需要先退出它（包括右下角托盘里的图标）。是否现在自动关闭微双开并继续卸载？',
              mbConfirmation, MB_YESNO) <> IDYES then
    begin
      Result := False;
      Exit;
    end;
  end;

  Exec('taskkill.exe', '/IM WeChatDuo.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Log('已结束正在运行的微双开，taskkill 退出码: ' + IntToStr(ResultCode));
  Sleep(700);
end;

{ 卸载时询问是否一并删除个人设置与日志（默认保留） }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\WeChatDuo');
    if not DirExists(DataDir) then
      Exit;
    if UninstallSilent then
    begin
      Log('静默卸载：保留个人设置与日志目录 ' + DataDir);
      Exit;
    end;
    if MsgBox('是否同时删除微双开的个人设置与日志？' + #13#10 + DataDir + #13#10 + #13#10 +
              '选择「否」将保留它们，以后重新安装时设置仍然有效。',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      if DelTree(DataDir, True, True, True) then
        Log('已删除个人设置与日志目录 ' + DataDir)
      else
        Log('删除个人设置与日志目录失败 ' + DataDir);
    end
    else
      Log('用户选择保留个人设置与日志目录 ' + DataDir);
  end;
end;
