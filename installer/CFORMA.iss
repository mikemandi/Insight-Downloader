#ifndef MyAppVersion
  #define MyAppVersion "0.8.1"
#endif

#define MyAppName "CFORMA"
#define MyAppPublisher "Insight Development"
#define MyAppExeName "CFORMA.exe"
#define MyAppId "InsightDevelopment.CFORMA.Desktop"

[Setup]
AppId={{6D327C95-E67D-49D5-8EF9-20A7785D98B6}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\CFORMA
DefaultGroupName=CFORMA
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release
OutputBaseFilename=CFORMASetup-v{#MyAppVersion}
SetupIconFile=..\app\assets\cforma.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes
UsePreviousGroup=no
AppMutex={#MyAppId}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"; Flags: unchecked

[Files]
Source: "..\dist\CFORMA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\app\assets\cforma.ico"; DestDir: "{app}"; DestName: "cforma.ico"; Flags: ignoreversion

; A shared installer GUID retains the uninstall entry and install location on upgrade.
[InstallDelete]
Type: files; Name: "{app}\_internal\yt_dlp_plugins\extractor\getpot_wpc.py"
Type: filesandordirs; Name: "{app}\_internal\nodriver"
Type: filesandordirs; Name: "{app}\_internal\nodriver-0.50.3.dist-info"
Type: filesandordirs; Name: "{app}\_internal\yt_dlp_getpot_wpc-1.1.2.dist-info"
Type: files; Name: "{app}\Insight Downloader.exe"
Type: files; Name: "{app}\InsightUpdater.exe"
Type: files; Name: "{app}\Insight.ico"
Type: files; Name: "{app}\_internal\app\assets\insight.ico"
Type: files; Name: "{app}\_internal\app\assets\insight_app_icon.png"
Type: files; Name: "{app}\_internal\app\assets\insight_logo.png"
Type: files; Name: "{app}\_internal\app\assets\insight_mark.png"
Type: files; Name: "{autoprograms}\Insight Downloader.lnk"
Type: files; Name: "{autodesktop}\Insight Downloader.lnk"

[Icons]
Name: "{autoprograms}\CFORMA"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\cforma.ico"; AppUserModelID: "{#MyAppId}"
Name: "{autodesktop}\CFORMA"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\cforma.ico"; AppUserModelID: "{#MyAppId}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить CFORMA"; Flags: nowait postinstall skipifsilent
