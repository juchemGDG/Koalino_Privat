; Inno-Setup-Skript fuer Koalino (Windows-Installer, "Setup.exe").
;
; Erzeugt aus dem PyInstaller-One-Folder-Build (dist\Koalino) ein klassisches
; Setup, das pro Benutzer ohne Admin-Rechte installiert (wie Thonny).
;
; Fuer Softwareverteilung (opsi, siehe release\opsi) laesst sich mit /ALLUSERS
; fuer alle Benutzer nach "Program Files" installieren. Dann legt das Setup die
; Markierungsdatei "managed-install" in den Programmordner: Koalino blendet
; daraufhin die eigene Update-Funktion aus, aktualisiert wird ueber die
; Softwareverteilung.
;
; Kompiliert wird ueber release\scripts\build_windows.ps1, das die Versionsnummer
; aus koalino/config.py liest und hier als /DAppVersion uebergibt.

#ifndef AppVersionNumeric
  #define AppVersionNumeric "0.0.0.0"
#endif
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#define AppName "Koalino"
#define AppPublisher "Koalino"
#define AppExeName "Koalino.exe"

[Setup]
; AppId fix lassen, damit Updates die alte Version sauber ersetzen.
AppId={{8F4D2A1C-7B3E-4C9A-9D2F-1E5A6B7C8D90}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion={#AppVersionNumeric}

; --- Per-User-Installation ohne Admin-Rechte (wie Thonny) ---
PrivilegesRequired=lowest
; /ALLUSERS auf der Kommandozeile installiert fuer alle Benutzer (opsi).
PrivilegesRequiredOverridesAllowed=commandline
; {autopf}: ohne Admin-Rechte %LOCALAPPDATA%\Programs (wie bisher),
; mit /ALLUSERS C:\Program Files.
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
; Die AppId stammt noch aus NIT_Code-Zeiten. Ohne diese beiden Zeilen nimmt
; Inno Setup den alten Ordner (...\Programs\NIT_Code) und die alte
; Startmenue-Gruppe wieder. Aufgeraeumt wird der alte Ordner unten in [Code].
UsePreviousAppDir=no
UsePreviousGroup=no
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName} {#AppVersion}

OutputDir=downloads\windows
OutputBaseFilename=Koalino-Setup
SetupIconFile=Koalino.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; x64compatible deckt natives x64 UND ARM64-Windows (x64-Emulation) ab.
; NICHT "x64" verwenden: Inno Setup >=6.3 deutet das in das restriktive "x64os"
; um, das ARM64-Windows-11-Geraete ausschliesst.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "associatepy"; Description: "Python-Dateien (.py) mit {#AppName} oeffnen"; Flags: unchecked

[InstallDelete]
; Ueberbleibsel der Vorgaenger-Version NIT_Code (Verknuepfungen, Programmordner).
Type: files; Name: "{userdesktop}\NIT_Code.lnk"
Type: filesandordirs; Name: "{userprograms}\NIT_Code"
Type: filesandordirs; Name: "{localappdata}\Programs\NIT_Code"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Registry]
; .py-Dateizuordnung, nur wenn gewaehlt. HKA = HKCU bei Installation pro
; Benutzer, HKLM bei /ALLUSERS. Ueberschreibt nicht den globalen Standard,
; sondern bietet Koalino unter "Oeffnen mit" an.
Root: HKA; Subkey: "Software\Classes\.py\OpenWithProgids"; ValueType: string; ValueName: "{#AppName}.pyfile"; ValueData: ""; Flags: uninsdeletevalue; Tasks: associatepy
Root: HKA; Subkey: "Software\Classes\{#AppName}.pyfile"; ValueType: string; ValueName: ""; ValueData: "Python-Datei"; Flags: uninsdeletekey; Tasks: associatepy
Root: HKA; Subkey: "Software\Classes\{#AppName}.pyfile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExeName},0"; Tasks: associatepy
Root: HKA; Subkey: "Software\Classes\{#AppName}.pyfile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExeName}"" ""%1"""; Tasks: associatepy

[UninstallDelete]
Type: files; Name: "{app}\managed-install"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  UninstKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8F4D2A1C-7B3E-4C9A-9D2F-1E5A6B7C8D90}_is1';

var
  OldAppDir: String;

{ Vor der Installation merken, wo die Vorgaenger-Version lag (gleiche AppId). }
function InitializeSetup(): Boolean;
begin
  OldAppDir := '';
  RegQueryStringValue(HKCU, UninstKey, 'Inno Setup: App Path', OldAppDir);
  Result := True;
end;

{ Lag die alte Version in einem NIT_Code-Ordner ausserhalb des Standardpfads,
  wird dieser nach erfolgreicher Installation entfernt. Nur Ordner, deren Name
  "NIT_Code" enthaelt und die nicht der neue Installationsordner sind. }
procedure CurStepChanged(CurStep: TSetupStep);
begin
  { Installation fuer alle Benutzer (/ALLUSERS, z. B. per opsi): Markierung
    fuer Koalino, die eigene Update-Funktion auszublenden. }
  if (CurStep = ssPostInstall) and IsAdminInstallMode then
    SaveStringToFile(ExpandConstant('{app}\managed-install'),
      'Koalino wurde fuer alle Benutzer installiert (Softwareverteilung).' + #13#10 +
      'Updates kommen ueber die Softwareverteilung, nicht ueber Koalino selbst.' + #13#10,
      False);

  if (CurStep = ssPostInstall) and (OldAppDir <> '') then
    if (Pos('nit_code', Lowercase(ExtractFileName(RemoveBackslash(OldAppDir)))) > 0)
       and (CompareText(RemoveBackslash(OldAppDir), RemoveBackslash(ExpandConstant('{app}'))) <> 0)
       and DirExists(OldAppDir) then
      DelTree(OldAppDir, True, True, True);
end;
