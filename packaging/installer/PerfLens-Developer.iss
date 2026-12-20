; Inno Setup 6 definition for the PyInstaller onedir distribution.
; Compile this script from the repository checkout after build_windows.ps1.

#define MyAppName "PerfLens Developer"
#define MyAppVersion "0.3.0"
#define RepoRoot AddBackslash(SourcePath) + "..\.."
#define DistRoot AddBackslash(RepoRoot) + "dist\windows-developer\PerfLens-Developer"
#define PresentMonSource AddBackslash(RepoRoot) + "src\perflens\components\presentmon"

[Setup]
AppId={{7D1A6B9C-4F3E-4B7A-9C2D-5E8F1A6B3C4D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=parumezatizu
AppCopyright=Copyright (c) 2026 parumezatizu
DefaultDirName={localappdata}\Programs\PerfLens Developer
; Show the destination page so users can choose a different install folder.
DisableDirPage=no
DefaultGroupName=PerfLens Developer
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
; The license page shows PerfLens's own MIT license, not a bundled
; component's license. Component notices ship in licenses\ and NOTICE.md.
LicenseFile={#RepoRoot}\LICENSE
OutputDir=..\..\dist\installer
OutputBaseFilename=PerfLens-Developer-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=PerfLens Developer

[Files]
; Copy all PyInstaller runtime files.  The four PresentMon files are listed
; separately below so a missing file fails the installer compilation instead
; of being silently hidden by the recursive wildcard.  The licenses\ tree is
; also excluded and re-added explicitly from the repository (source of
; truth, hash-pinnable).
Source: "{#DistRoot}\*"; DestDir: "{app}"; Excludes: "\perflens\components\presentmon\*,\perflens\components\wpr\*,\tools\wpr_etl\windows\publish\*,WprEtlExtractor.*,Microsoft.Windows.EventTracing.Processing*,\licenses\*"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\PresentMon.exe"; DestDir: "{app}\perflens\components\presentmon"; Hash: "9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191"; Flags: ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\LICENSE.txt"; DestDir: "{app}\perflens\components\presentmon"; Hash: "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6"; Flags: ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\THIRD_PARTY.txt"; DestDir: "{app}\perflens\components\presentmon"; Hash: "e039937f1a2fc2eb8f24a25b4229551a5a8056026d2da878507e20269eb56267"; Flags: ignoreversion
Source: "{#DistRoot}\perflens\components\presentmon\manifest.json"; DestDir: "{app}\perflens\components\presentmon"; Hash: "c087007f4880deb56e04e013e97aadc21aac97bd8db6e6126b00bfe8369a6bca"; Flags: ignoreversion

; Developer edition keeps the WPR profile for the experimental WPR capture path.
Source: "{#DistRoot}\perflens\components\wpr\StutterLight.wprp"; DestDir: "{app}\perflens\components\wpr"; Flags: ignoreversion

; Keep the legal notices visible outside the private PyInstaller tree too.
Source: "{#RepoRoot}\NOTICE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#RepoRoot}\LICENSE"; DestDir: "{app}\licenses\PerfLens"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "{#PresentMonSource}\LICENSE.txt"; DestDir: "{app}\licenses\PresentMon"; Hash: "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6"; Flags: ignoreversion
Source: "{#PresentMonSource}\THIRD_PARTY.txt"; DestDir: "{app}\licenses\PresentMon"; Hash: "e039937f1a2fc2eb8f24a25b4229551a5a8056026d2da878507e20269eb56267"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\python\LICENSE.cpython"; DestDir: "{app}\licenses\python"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\python\SOURCE.txt"; DestDir: "{app}\licenses\python"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\pyinstaller\COPYING.txt"; DestDir: "{app}\licenses\pyinstaller"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\pyinstaller\SOURCE.txt"; DestDir: "{app}\licenses\pyinstaller"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\tcltk\tcl-license.terms"; DestDir: "{app}\licenses\tcltk"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\tcltk\tk-license.terms"; DestDir: "{app}\licenses\tcltk"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\tcltk\SOURCE.txt"; DestDir: "{app}\licenses\tcltk"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\openssl\LICENSE.txt"; DestDir: "{app}\licenses\openssl"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\openssl\SOURCE.txt"; DestDir: "{app}\licenses\openssl"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\zlib\LICENSE.txt"; DestDir: "{app}\licenses\zlib"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\zlib\SOURCE.txt"; DestDir: "{app}\licenses\zlib"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\sqlite\PUBLIC-DOMAIN.txt"; DestDir: "{app}\licenses\sqlite"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\sqlite\SOURCE.txt"; DestDir: "{app}\licenses\sqlite"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\libffi\LICENSE.txt"; DestDir: "{app}\licenses\libffi"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\libffi\SOURCE.txt"; DestDir: "{app}\licenses\libffi"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\pyside6\LICENSE.LGPLv3"; DestDir: "{app}\licenses\pyside6"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\pyside6\GPL-3.0.txt"; DestDir: "{app}\licenses\pyside6"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\pyside6\QT-NOTICE.txt"; DestDir: "{app}\licenses\pyside6"; Flags: ignoreversion
Source: "{#RepoRoot}\licenses\pyside6\SOURCE.txt"; DestDir: "{app}\licenses\pyside6"; Flags: ignoreversion

[Icons]
Name: "{group}\PerfLens Developer"; Filename: "{app}\PerfLens.exe"; WorkingDir: "{app}"
; Always create the user-facing desktop shortcut; this is not an optional task.
Name: "{autodesktop}\PerfLens Developer"; Filename: "{app}\PerfLens.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\PerfLens.exe"; Description: "PerfLens Developerを起動"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent unchecked
