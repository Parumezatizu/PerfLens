; Inno Setup 6 definition for the PyInstaller onedir distribution.
; Compile this script from the repository checkout after build_windows.ps1.

#define MyAppName "PerfLens"
#define MyAppVersion "0.2.0"
#define RepoRoot AddBackslash(SourcePath) + "..\.."
#define DistRoot AddBackslash(RepoRoot) + "dist\windows\PerfLens"
#define PresentMonSource AddBackslash(RepoRoot) + "src\perflens\components\presentmon"

[Setup]
AppId={{B4C3C2F2-CE54-4B4F-9A6D-8E8EBD0E7B0E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=PerfLens contributors
DefaultDirName={localappdata}\Programs\PerfLens
; Show the destination page so users can choose a different install folder.
DisableDirPage=no
DefaultGroupName=PerfLens
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
LicenseFile={#PresentMonSource}\LICENSE.txt
OutputDir=..\..\dist\installer
OutputBaseFilename=PerfLens-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=PerfLens

[Files]
; Copy all PyInstaller runtime files.  The four PresentMon files are listed
; separately below so a missing file fails the installer compilation instead
; of being silently hidden by the recursive wildcard.
Source: "{#DistRoot}\*"; DestDir: "{app}"; Excludes: "\perflens\components\presentmon\*"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\PresentMon.exe"; DestDir: "{app}\perflens\components\presentmon"; Hash: "9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191"; Flags: ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\LICENSE.txt"; DestDir: "{app}\perflens\components\presentmon"; Hash: "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6"; Flags: ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\THIRD_PARTY.txt"; DestDir: "{app}\perflens\components\presentmon"; Hash: "e039937f1a2fc2eb8f24a25b4229551a5a8056026d2da878507e20269eb56267"; Flags: ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\manifest.json"; DestDir: "{app}\perflens\components\presentmon"; Hash: "c087007f4880deb56e04e013e97aadc21aac97bd8db6e6126b00bfe8369a6bca"; Flags: ignoreversion

; Keep the legal notices visible outside the private PyInstaller tree too.
Source: "{#RepoRoot}\NOTICE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PresentMonSource}\LICENSE.txt"; DestDir: "{app}\licenses\PresentMon"; Hash: "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6"; Flags: ignoreversion
Source: "{#PresentMonSource}\THIRD_PARTY.txt"; DestDir: "{app}\licenses\PresentMon"; Hash: "e039937f1a2fc2eb8f24a25b4229551a5a8056026d2da878507e20269eb56267"; Flags: ignoreversion

[Icons]
Name: "{group}\PerfLens"; Filename: "{app}\PerfLens.exe"; WorkingDir: "{app}"
; Always create the user-facing desktop shortcut; this is not an optional task.
Name: "{autodesktop}\PerfLens"; Filename: "{app}\PerfLens.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\PerfLens.exe"; Description: "PerfLensを起動"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent unchecked
