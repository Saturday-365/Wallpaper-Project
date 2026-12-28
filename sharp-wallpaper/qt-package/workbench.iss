; 两种发行形式使用同一个发布目录。AppId 在后续版本中保持不变。
[Setup]
AppId={{91714A87-2C87-495C-BB50-5FFDC8FC1481}
AppName=空间壁纸工作台
AppVersion={#AppVersion}
SetupIconFile={#Payload}\workbench-blue.ico
VersionInfoVersion={#AppVersion}.0
AppPublisher=Wallpaper-Project
AppPublisherURL=https://github.com/Saturday-365/Wallpaper-Project
DefaultDirName={localappdata}\Programs\SharpWallpaperQt
DefaultGroupName=空间壁纸工作台
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\空间壁纸工作台.exe
AllowNoIcons=yes
DisableProgramGroupPage=yes
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=no
CloseApplications=yes
RestartApplications=no
OutputDir={#OutputPath}
OutputBaseFilename=SharpWallpaper-Qt-{#AppVersion}-Windows-x64-Setup

[Languages]
Name: "chinesesimplified"; MessagesFile: "{#ChineseMessages}"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Icons]
Name: "{group}\空间壁纸工作台"; Filename: "{app}\空间壁纸工作台.exe"; AppUserModelID: "WallpaperProject.SharpWallpaperQt"
Name: "{autodesktop}\空间壁纸工作台"; Filename: "{app}\空间壁纸工作台.exe"; AppUserModelID: "WallpaperProject.SharpWallpaperQt"; Tasks: desktopicon

[Run]
Filename: "{app}\空间壁纸工作台.exe"; Description: "{cm:LaunchProgram,空间壁纸工作台}"; Flags: nowait postinstall skipifsilent
