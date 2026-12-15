[Setup]
AppId=FreefallWindowsPreview
AppName=Freefall Preview
AppVersion=0.1.0
DefaultDirName={localappdata}\Programs\FreefallPreview
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputDir=..\..\dist
OutputBaseFilename=FreefallPreview-x64
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\Freefall.exe
DisableProgramGroupPage=yes
LicenseFile=..\..\LICENSE

[Files]
Source: "..\..\dist\Freefall\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\..\LICENSE"; DestDir: "{app}"

[Icons]
Name: "{userprograms}\Freefall Preview"; Filename: "{app}\Freefall.exe"
