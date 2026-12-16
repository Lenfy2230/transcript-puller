; Transcript Puller installer — per-user, no admin rights needed. Built by installer\build.ps1.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{BD9F46E1-A52F-4B05-8CD2-19DB0D555539}
AppName=Transcript Puller
AppVersion={#AppVersion}
AppVerName=Transcript Puller {#AppVersion}
AppPublisher=Lenfy2230
AppPublisherURL=https://github.com/Lenfy2230/transcript-puller
AppSupportURL=https://github.com/Lenfy2230/transcript-puller/issues
DefaultDirName={localappdata}\Programs\Transcript Puller
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir={#OutDir}
OutputBaseFilename=TranscriptPullerSetup
SetupIconFile={#SourceDir}\assets\icon.ico
UninstallDisplayIcon={app}\assets\icon.ico
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMADictionarySize=65536
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\Transcript Puller"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Transcript Puller.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"
Name: "{userdesktop}\Transcript Puller"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Transcript Puller.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Transcript Puller.pyw"""; WorkingDir: "{app}"; Description: "Open Transcript Puller"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; files the app adds itself later (updates, graphics-card support, caches)
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\tp"
Type: filesandordirs; Name: "{app}\assets"
Type: filesandordirs; Name: "{app}\.update_staging"
