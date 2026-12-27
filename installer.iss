#ifndef AppVersion
  #define AppVersion "2.2.0"
#endif

[Setup]
AppId={{8F4E2D1A-5B3C-4E91-9A77-ICTC2026CAMAI}}
AppName=ICTC Camera An Ninh AI
AppVersion={#AppVersion}
AppVerName=ICTC Camera An Ninh AI v{#AppVersion}
AppPublisher=ICTC Surveillance Ecosystem
AppPublisherURL=https://github.com/huyictc-source/ictc-camera-anninh
DefaultDirName={localappdata}\ICTC_Camera_AnNinh
DefaultGroupName=ICTC Camera An Ninh AI
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=ICTC_Camera_AnNinh_Setup_v{#AppVersion}
SetupIconFile=assets\ictc_cam.ico
UninstallDisplayIcon={app}\ICTC_Camera_AnNinh.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng trên màn hình Desktop"; GroupDescription: "Tùy chọn bổ sung:"
Name: "autostart"; Description: "Tự động khởi động cùng Windows khi mở máy"; GroupDescription: "Tùy chọn bổ sung:"; Flags: unchecked

[Files]
Source: "dist\ICTC_Camera_AnNinh\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ICTC Camera An Ninh AI"; Filename: "{app}\ICTC_Camera_AnNinh.exe"; IconFilename: "{app}\ICTC_Camera_AnNinh.exe"
Name: "{group}\Gỡ cài đặt ICTC Camera An Ninh AI"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ICTC Camera An Ninh AI"; Filename: "{app}\ICTC_Camera_AnNinh.exe"; IconFilename: "{app}\ICTC_Camera_AnNinh.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ICTC_Camera_AnNinh_AI"; ValueData: """{app}\ICTC_Camera_AnNinh.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\ICTC_Camera_AnNinh.exe"; Description: "Khởi chạy ICTC Camera An Ninh AI ngay bây giờ"; Flags: nowait postinstall skipifsilent
