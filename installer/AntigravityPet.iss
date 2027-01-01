#ifndef OutputName
#define OutputName "AntigravityPet-" + Release + "-Setup-x64"
#endif
[Setup]
AppId=seemooner.AntigravityPet
AppName=Antigravity Pet
AppVersion={#Release}
AppPublisher=seemooner
VersionInfoVersion={#Release}.0
VersionInfoProductVersion={#Release}.0
VersionInfoProductName=Antigravity Pet
VersionInfoDescription=Antigravity Pet Setup
VersionInfoCompany=seemooner
DefaultDirName={localappdata}\Programs\AntigravityPet
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableDirPage=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=no
WizardStyle=modern
SetupIconFile=..\branding\antigravity.ico
UninstallDisplayIcon={app}\AntigravityPet.exe
UninstallDisplayName=Antigravity Pet
OutputBaseFilename={#OutputName}
Compression=zip/1
SolidCompression=no
InfoBeforeFile=Notice.txt
CloseApplications=yes
RestartApplications=no
[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: checkedonce
Name: "startup"; Description: "Start Antigravity Pet when I sign in"; Flags: unchecked
[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\Antigravity Pet"; Filename: "{app}\AntigravityPet.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\Antigravity Pet"; Filename: "{app}\AntigravityPet.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userstartup}\Antigravity Pet"; Filename: "{app}\AntigravityPet.exe"; WorkingDir: "{app}"; Tasks: startup; Flags: uninsneveruninstall
[Run]
Filename: "{app}\AntigravityPet.exe"; Description: "Launch Antigravity Pet"; Flags: nowait postinstall skipifsilent
[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var Shell, Link: Variant; FileName: String;
begin
  if Step = usUninstall then begin
    FileName := ExpandConstant('{userstartup}\Antigravity Pet.lnk');
    if FileExists(FileName) then begin
      Shell := CreateOleObject('WScript.Shell');
      Link := Shell.CreateShortcut(FileName);
      if CompareText(Link.TargetPath, ExpandConstant('{app}\AntigravityPet.exe')) = 0 then DeleteFile(FileName);
    end;
  end;
end;
