#ifndef BundleDir
  #error BundleDir must identify the verified Windows onedir bundle.
#endif
#ifndef GuiVersion
  #error GuiVersion must come from gui/pyproject.toml.
#endif

[Setup]
AppId={{753BB013-997C-4CC3-9AE9-DAE656C8E4A2}
AppName=MONet
AppVersion={#GuiVersion}
DefaultDirName={localappdata}\Programs\MONet GUI
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
OutputBaseFilename=MONet-GUI-{#GuiVersion}-windows-x86_64-Setup
UninstallDisplayIcon={app}\MONet-GUI.exe
SetupIconFile=monet.ico
Compression=lzma2
SolidCompression=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "windows-installer-notices.txt"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
Type: files; Name: "{userprograms}\MONet GUI.lnk"; Check: FileExists(ExpandConstant('{app}\MONet-GUI.exe'))
Type: files; Name: "{userdesktop}\MONet GUI.lnk"; Check: FileExists(ExpandConstant('{app}\MONet-GUI.exe'))

[Icons]
Name: "{userprograms}\MONet"; Filename: "{app}\MONet-GUI.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\MONet"; Filename: "{app}\MONet-GUI.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Code]
const
  RuntimeKey = 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
  RuntimeMinimum = '14.52.37025.0';
  RuntimeURL = 'https://aka.ms/vc14/vc_redist.x64.exe';
  RuntimeFile = 'vc_redist.x64.exe';

var
  DownloadPage: TDownloadWizardPage;

function RuntimeReady: Boolean;
var
  Installed, Major, Minor, Build, Revision: Cardinal;
  Minimum: Int64;
begin
  Result := False;
  if RegQueryDWordValue(HKLM64, RuntimeKey, 'Installed', Installed) and (Installed = 1) and
     RegQueryDWordValue(HKLM64, RuntimeKey, 'Major', Major) and
     RegQueryDWordValue(HKLM64, RuntimeKey, 'Minor', Minor) and
     RegQueryDWordValue(HKLM64, RuntimeKey, 'Bld', Build) and
     RegQueryDWordValue(HKLM64, RuntimeKey, 'Rbld', Revision) and
     (Major <= 65535) and (Minor <= 65535) and (Build <= 65535) and (Revision <= 65535) then
  begin
    StrToVersion(RuntimeMinimum, Minimum);
    Result := ComparePackedVersion(PackVersionComponents(Major, Minor, Build, Revision), Minimum) >= 0;
  end;
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Download Microsoft Visual C++ Redistributable',
    'Setup needs the Microsoft x64 runtime to install MONet.', nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

function RunRuntimeSetup(var ExitCode: Integer): Boolean;
var
  Command: String;
begin
  { The child inherits Setup's private temporary working directory. Keep the
    command independent of the path, including any apostrophes in the profile. }
  Command :=
    '$ErrorActionPreference=''Stop''; ' +
    '$p=Join-Path $PWD.Path ''' + RuntimeFile + '''; ' +
    'try { ' +
      'Set-Content -LiteralPath $p -Stream Zone.Identifier -Value (''[ZoneTransfer]'',''ZoneId=3'',''HostUrl=' + RuntimeURL + '''); ' +
      '$lock=[IO.File]::Open($p,''Open'',''Read'',''Read''); ' +
      'try { ' +
        '$signature=Get-AuthenticodeSignature -LiteralPath $p; ' +
        '$cert=$signature.SignerCertificate; ' +
        '$info=[Diagnostics.FileVersionInfo]::GetVersionInfo($p); ' +
        '$version=[version]::new($info.FileMajorPart,$info.FileMinorPart,$info.FileBuildPart,$info.FilePrivatePart); ' +
        'Write-Output (''Microsoft installer signature: ''+$signature.Status+''; file version: ''+$version); ' +
        'if ($signature.Status -ne ''Valid'' -or !$cert -or ' +
            '$cert.GetNameInfo(''SimpleName'',$false) -ne ''Microsoft Corporation'' -or ' +
            '$cert.Subject -notmatch ''(^|,\s*)O=Microsoft Corporation(,|$)'' -or ' +
            '$info.OriginalFilename -ine ''' + RuntimeFile + ''' -or ' +
            '$info.CompanyName -ne ''Microsoft Corporation'' -or ' +
            '$info.ProductName -notlike ''Microsoft Visual C++ v14 Redistributable (x64)*'' -or ' +
            '$version -lt [version]''' + RuntimeMinimum + ''') { exit 100 }; ' +
        '$setup=Start-Process -FilePath $p -Verb RunAs -PassThru; ' +
        '$setup.WaitForExit(); exit $setup.ExitCode ' +
      '} finally { $lock.Dispose() } ' +
    '} catch { ' +
      'for ($e=$_.Exception; $e; $e=$e.InnerException) { ' +
        'if ($e -is [ComponentModel.Win32Exception] -and $e.NativeErrorCode -in 5,1223) { exit 1223 } ' +
      '}; Write-Output $_.Exception.Message; exit 101 ' +
    '}';
  Result := ExecAndLogOutput(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoLogo -NoProfile -NonInteractive -Command "' + Command + '"',
    ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, ExitCode, nil);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
  FileName: String;
begin
  Result := '';
  if RuntimeReady then
    Exit;
  Result := 'Install Microsoft Visual C++ Redistributable x64 ' + RuntimeMinimum +
    ' or later, then run MONet Setup again. Official download: ' + RuntimeURL;
  if WizardSilent then
    Exit;
  if MsgBox('MONet needs Microsoft Visual C++ Redistributable x64 ' +
    RuntimeMinimum + ' or later. Download it directly from Microsoft and open Microsoft setup?',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    Exit;

  FileName := ExpandConstant('{tmp}\' + RuntimeFile);
  try
    DownloadPage.Clear;
    DownloadPage.Add(RuntimeURL, RuntimeFile, '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
      except
        Log(GetExceptionMessage);
        if DownloadPage.AbortedByUser then
          Result := 'The Microsoft runtime download was cancelled. ' + Result
        else
          Result := 'The Microsoft runtime download failed. Check your connection. ' + Result;
        Exit;
      end;
    finally
      DownloadPage.Hide;
    end;

    if not RunRuntimeSetup(ExitCode) then
    begin
      Log(Format('Could not launch Windows PowerShell (error %d).', [ExitCode]));
      Result := 'Windows could not verify and open the Microsoft installer. ' + Result;
      Exit;
    end;
    Log(Format('Microsoft prerequisite result: %d.', [ExitCode]));
    case ExitCode of
      0, 1638, -2147023258:
        if RuntimeReady then
          Result := ''
        else
          Result := 'Setup did not find the required x64 runtime after Microsoft setup. ' + Result;
      1641, 3010:
        begin
          NeedsRestart := True;
          Result := 'Microsoft setup requires a restart. Restart Windows, then run MONet Setup again.';
        end;
      1223, 1602, -2147023673, -2147023294:
        Result := 'Microsoft setup was cancelled or administrator permission was declined. ' + Result;
      100:
        Result := 'The download failed Microsoft signature, identity or version verification. ' + Result;
      else
        Result := Format('Microsoft runtime setup failed (code %d). ', [ExitCode]) + Result;
    end;
  finally
    if FileExists(FileName) and not DeleteFile(FileName) then
      Log('Windows is holding the temporary installer. Setup will retry cleanup on exit.');
  end;
end;
