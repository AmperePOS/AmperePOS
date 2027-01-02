#ifndef AppVersion
  #define AppVersion "0.3.0-beta.1"
#endif

#define AppName "AmperePOS"
#define AppExeName "AmperePOS-Qt.exe"
#define AppPublisher "AmperePOS"

[Setup]
AppId={{8E3A9C5D-7F2B-4C4A-9B1E-2D6F5A8C3E10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} v{#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=AmperePOS-Setup-v{#AppVersion}
SetupIconFile=..\amperepos.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=yes
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"

[Tasks]
Name: "desktopicon"; Description: "Utwórz skrót na pulpicie"; GroupDescription: "Dodatkowe skróty:"; Flags: unchecked

[Files]
Source: "..\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\amperepos.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\amperepos.ico"; Comment: "AmperePOS - aplikacja kasowa dla sklepów RTV"; AppUserModelID: "AmperePOS.POS.Main"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\amperepos.ico"; AppUserModelID: "AmperePOS.POS.Main"; Tasks: desktopicon

[Run]
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""AmperePOS Scanner"" dir=in action=allow protocol=TCP localport=8765-8780 profile=any"; Flags: runhidden; StatusMsg: "Konfiguracja zapory dla skanera lokalnego..."; Check: IsAdminInstallMode
Filename: "{app}\{#AppExeName}"; Description: "Uruchom {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "netsh"; Parameters: "advfirewall firewall delete rule name=""AmperePOS Scanner"""; Flags: runhidden; RunOnceId: "RemoveAmpereFirewall"; Check: IsAdminInstallMode
