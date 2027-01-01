; Inno Setup 6 — instalator VPS Pilot dla Windows (x64, instalacja per-user, bez UAC).
; Budowanie: ISCC.exe /DAppVersion=1.0.8 packaging\windows\VPS-Pilot.iss
; (skrypt packaging\windows\build.ps1 robi to automatycznie po zbudowaniu VPS-Pilot.exe)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#define MyAppName "VPS Pilot"
#define MyAppPublisher "MagisterKEBAB99"
#define MyAppURL "https://github.com/MagisterKEBAB99/VPS-Pilot"
#define MyAppExeName "VPS-Pilot.exe"

[Setup]
AppId={{8F3D0C7A-5B2E-4A1B-9D6E-2F1C7B9E4A10}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\VPS Pilot
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=VPS-Pilot-{#AppVersion}-setup
SetupIconFile=..\..\vpspilot\resources\vps-pilot.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=no
RestartApplications=no
SetupLogging=yes
LicenseFile=..\..\LICENSE
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription=VPS Pilot - instalator
VersionInfoCompany={#MyAppPublisher}

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"

[Tasks]
Name: "desktopicon"; Description: "Utwórz skrót na pulpicie"; GroupDescription: "Dodatkowe skróty:"; Flags: checkedonce

[Files]
Source: "..\..\dist\VPS-Pilot.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\README.md"; DestDir: "{app}"; DestName: "README.md"; Flags: ignoreversion
Source: "..\..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\VPS Pilot\VPS Pilot"; Filename: "{app}\VPS-Pilot.exe"; WorkingDir: "{app}"; IconFilename: "{app}\VPS-Pilot.exe"; Comment: "Klient SFTP, FTP i SSH"
Name: "{userprograms}\VPS Pilot\Odinstaluj VPS Pilot"; Filename: "{uninstallexe}"
Name: "{userdesktop}\VPS Pilot"; Filename: "{app}\VPS-Pilot.exe"; WorkingDir: "{app}"; IconFilename: "{app}\VPS-Pilot.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\VPS-Pilot.exe"; Description: "Uruchom VPS Pilot"; Flags: nowait postinstall

[Code]
function SetEnvironmentVariableW(lpName: String; lpValue: String): BOOL;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

procedure ClearPyInstallerEnvironment();
var
  Names: array[0..5] of String;
  I: Integer;
begin
  { Nowa wersja nie może dziedziczyć środowiska PyInstaller onefile po starym procesie,
    który uruchomił instalator (inaczej okno „Failed to load Python DLL”). }
  Names[0] := '_PYI_PARENT_PROCESS_LEVEL';
  Names[1] := '_PYI_APPLICATION_HOME_DIR';
  Names[2] := '_PYI_ARCHIVE_FILE';
  Names[3] := '_PYI_SPLASH_IPC';
  Names[4] := '_MEIPASS2';
  Names[5] := '_MEIPASS';
  for I := 0 to 5 do
    SetEnvironmentVariableW(Names[I], '');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    ClearPyInstallerEnvironment();
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  { Zamykamy działającą kopię VPS Pilot, żeby podmiana pliku EXE nie czekała
    na Restart Manager i nie kończyła się błędem „Odmowa dostępu” (kod 5). }
  Exec('taskkill.exe', '/F /IM VPS-Pilot.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(400);
  Result := '';
end;
