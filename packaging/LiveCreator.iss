#define MyAppName "24/7 Live Creator"
#define MyAppShortName "24-7 Live Creator"
#define MyAppVersion "1.3.2"
#define MyAppPublisher "BMTB"
#define MyAppExeName "LiveCreator.exe"

[Setup]
AppId={{8E2C4B71-6A19-4F0D-9C55-24A7B1E0C917}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\24-7 Live Creator
DefaultGroupName={#MyAppShortName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\release
OutputBaseFilename=24-7-Live-Creator-Setup-1.3.2
SetupIconFile=..\assets\app.ico
WizardImageFile=wizard-large.png
WizardSmallImageFile=wizard-small.png,wizard-small-2x.png,wizard-small-3x.png
WizardImageStretch=yes
WizardImageBackColor=$000000
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartIfNeededByRun=no
MinVersion=10.0
UninstallDisplayName={#MyAppName}
VersionInfoVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=24/7 Live Creator Setup
VersionInfoProductName={#MyAppName}
InfoBeforeFile=USER_GUIDE.txt
LicenseFile=THIRD_PARTY_NOTICES.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\LiveCreator\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\assets\app.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "WATCHDOG.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "STOP-LIVE.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "USER_GUIDE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\release\INSTALL.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autodesktop}\{#MyAppShortName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\{#MyAppShortName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\Stop Live"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--stop"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\User Guide"; Filename: "{app}\USER_GUIDE.txt"
Name: "{group}\Uninstall {#MyAppShortName}"; Filename: "{uninstallexe}"
Name: "{userstartup}\{#MyAppShortName} Watchdog"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--watchdog"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyAppExeName}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Open {#MyAppName}"; Flags: nowait postinstall

[UninstallRun]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopLive"
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN ""LiveCreatorWatchdog"" /F"; Flags: runhidden; RunOnceId: "RemoveWatchdogTask"

[UninstallDelete]
Type: files; Name: "{userstartup}\{#MyAppShortName} Watchdog.lnk"
Type: files; Name: "{userstartup}\LiveCreatorWatchdog.bat"
Type: files; Name: "{userstartup}\DreCashLiveWatchdog.bat"
