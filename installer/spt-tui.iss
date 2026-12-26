; Inno Setup script for SPT-TUI — per-user, no admin, no UAC.
;
; Build:  ISCC /DAppVersion=0.3.0 installer\spt-tui.iss
; Expects the PyInstaller onedir output at dist\spt\ with mpv.exe already
; copied in beside spt.exe. Produces dist\installer\spt-tui-setup-<version>.exe.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#define AppName "spt-tui"
#define AppExeName "spt.exe"
#define AppPublisher "naarvent"
#define AppURL "https://github.com/naarvent/spt-tui"

[Setup]
; A fixed AppId is what makes a newer installer UPGRADE the existing install in
; place (files replaced, PATH and shortcuts kept) instead of installing a second
; copy. Never change it across versions.
AppId={{B7E9F3A1-5C42-4D8B-9E10-2F6A8C3D4E5F}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
DefaultDirName={localappdata}\Programs\{#AppName}
; Paths in [Files]/OutputDir/LicenseFile are relative to SourceDir, which is
; relative to this .iss file's folder (installer/). '..' makes them relative to
; the repo root, so dist\spt, dist\installer and LICENSE resolve the same whether
; built locally or in CI.
SourceDir=..
LicenseFile=LICENSE
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=spt-tui-setup-{#AppVersion}
OutputDir=dist\installer
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
; Upgrading over a running copy: close it (and reopen after) instead of failing on
; a locked spt.exe / mpv.exe / librespot.exe. Silent installs never prompt.
CloseApplications=force
RestartApplications=no
; Never leave the machine needing a reboot because a bundled .exe was in use.
RestartIfNeededByRun=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "addtopath"; Description: "Add SPT-TUI to your PATH (lets you run ""spt"" in any terminal)"; GroupDescription: "Options:"
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Options:"; Flags: unchecked

[InstallDelete]
; Inno overwrites files but never removes ones a newer build no longer ships. The
; PyInstaller _internal folder is entirely owned by the installer and changes
; between versions (renamed/removed modules), so wipe it before copying: an
; upgrade then always ends up identical to a fresh install, with no stale DLLs or
; .pyc from an older version. User data lives elsewhere (config/cache dirs).
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\mpv.exe"
; librespot.exe and yt-dlp.exe came with the installer up to 1.0. Later ones do not ship them: a
; copy there is the user's own (README) and must survive the update.
Type: files; Name: "{app}\yt-dlp.exe"; Check: UpdatingFrom10
Type: files; Name: "{app}\librespot.exe"; Check: UpdatingFrom10

[Files]
; The whole onedir freeze (spt.exe and its Python dependencies) plus mpv.exe,
; which the workflow copies in beside it. No third-party tool whose use may break
; a service's terms is shipped (no librespot, yt-dlp or ytmusicapi): the user
; installs those after accepting a notice in the app (spt_tui/privacy/consent.py).
Source: "dist\spt\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Registry]
; Add the install dir to the *user* PATH so `spt` works in any new terminal.
; Gated on the (default-on) "addtopath" task, so the user can opt out.
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; \
  ValueData: "{olddata};{app}"; Flags: preservestringtype; \
  Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
; Offer to launch the app from the final wizard page (a checkbox the user can
; clear). nowait lets the installer close; skipifsilent keeps silent installs quiet.
Filename: "{app}\{#AppExeName}"; Description: "Launch SPT-TUI now"; \
  Flags: nowait postinstall skipifsilent

[Code]
{ True when the version being replaced is 1.0.x or older (the ones that shipped librespot.exe). }
function UpdatingFrom10(): Boolean;
var
  Old: string;
begin
  Result := False;
  if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{B7E9F3A1-5C42-4D8B-9E10-2F6A8C3D4E5F}_is1',
                         'DisplayVersion', Old) then
    Result := (Pos('0.', Old) = 1) or (Pos('1.0.', Old) = 1);
end;

function NeedsAddPath(Param: string): Boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  { True only when the dir is not already present (idempotent re-install). }
  Result := Pos(';' + Uppercase(Param) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;

procedure RemovePath(Param: string);
var
  OrigPath, Padded: string;
  P: Integer;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', OrigPath) then exit;
  Padded := ';' + OrigPath + ';';
  P := Pos(';' + Uppercase(Param) + ';', Uppercase(Padded));
  if P = 0 then exit;
  { Remove ';<dir>' (Length(Param)+1 chars) from the padded copy, then trim the
    padding semicolons we added. }
  Delete(Padded, P, Length(Param) + 1);
  if (Length(Padded) > 0) and (Padded[1] = ';') then Delete(Padded, 1, 1);
  if (Length(Padded) > 0) and (Padded[Length(Padded)] = ';') then Delete(Padded, Length(Padded), 1);
  RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Padded);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RemovePath(ExpandConstant('{app}'));
end;
