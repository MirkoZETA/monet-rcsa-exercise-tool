param(
    [Parameter(Mandatory)][string]$Output,
    [switch]$Probe,
    [switch]$IncludePackage
)

$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess -or
    [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne [Runtime.InteropServices.Architecture]::X64) {
    throw 'Build the installer in 64-bit PowerShell on Windows x64.'
}

$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Python = Join-Path $Repo '.venv-windows-build\Scripts\python.exe'
$Bundle = Join-Path $Repo 'dist\MONet-GUI'
$Collector = Join-Path $PSScriptRoot 'collect_native_artifact.py'
$Recipe = Join-Path $PSScriptRoot 'windows-installer.iss'
$Version = '6.7.4'
$ExpectedSHA256 = 'a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c'
$CompilerUrl = 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe'

if (-not (Test-Path -LiteralPath (Join-Path $Bundle 'MONet-GUI.exe') -PathType Leaf)) {
    throw 'Build the regular Windows onedir bundle before compiling the installer.'
}
$GuiVersion = & $Python -I -c 'from pathlib import Path; import sys,tomllib; print(tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["project"]["version"])' (Join-Path $Repo 'gui\pyproject.toml')
if ($LASTEXITCODE -ne 0 -or $GuiVersion -notmatch '^\d+\.\d+\.\d+$') {
    throw 'Cannot read the GUI release version.'
}

$Work = Join-Path ([IO.Path]::GetTempPath()) ('monet-inno-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $Work
try {
    $Bootstrap = Join-Path $Work 'inno-setup.exe'
    Invoke-WebRequest -Uri $CompilerUrl -OutFile $Bootstrap
    if ((Get-FileHash -LiteralPath $Bootstrap -Algorithm SHA256).Hash -ne $ExpectedSHA256) {
        throw 'Inno Setup compiler download did not match the pinned SHA-256.'
    }
    $Signature = Get-AuthenticodeSignature -LiteralPath $Bootstrap
    if ($Signature.Status -ne 'Valid' -or
        $Signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Pyrsys B.V.') {
        throw 'Inno Setup compiler download did not have a valid Pyrsys B.V. signature.'
    }

    $Tools = Join-Path $Work 'compiler'
    $CompilerInstall = Start-Process -FilePath $Bootstrap -ArgumentList @(
        '/SP-', '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER',
        '/PORTABLE=1', '/NOICONS', "/DIR=`"$Tools`""
    ) -Wait -PassThru
    if ($CompilerInstall.ExitCode -ne 0) {
        throw "Inno Setup compiler installation failed ($($CompilerInstall.ExitCode))."
    }
    $ISCC = Join-Path $Tools 'ISCC.exe'
    $Compilation = & $ISCC "/DBundleDir=$Bundle" "/DGuiVersion=$GuiVersion" "/O$Work" $Recipe
    $CompileExitCode = $LASTEXITCODE
    $Compilation | ForEach-Object { Write-Host $_ }
    if ($CompileExitCode -ne 0) {
        throw "Installer compilation failed ($CompileExitCode)."
    }
    $CompilerBanner = "Compiler engine version: Inno Setup $Version"
    if ($Compilation -notcontains $CompilerBanner) {
        throw "The compiler did not report the pinned Inno Setup version $Version."
    }
    $Setup = Join-Path $Work "MONet-GUI-$GuiVersion-windows-x86_64-Setup.exe"
    $Receipt = [ordered]@{
        version = $Version
        installer_url = $CompilerUrl
        compiler_installer_sha256 = $ExpectedSHA256
        compiler_installer_publisher = $Signature.SignerCertificate.Subject
        compiler_reported_version = $CompilerBanner
        compiler_sha256 = (Get-FileHash -LiteralPath $ISCC -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $Receipt | ConvertTo-Json | Set-Content -LiteralPath ([IO.Path]::ChangeExtension($Setup, '.compiler.json')) -Encoding UTF8

    $CollectArgs = @($Collector, '--bundle', $Bundle, '--output', $Output, '--arch', 'x86_64',
        '--windows-installer', $Setup)
    if ($Probe) { $CollectArgs += '--probe' }
    if (-not $IncludePackage) { $CollectArgs += '--reports-only' }
    & $Python -I @CollectArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Installer collection or qualification failed ($LASTEXITCODE)."
    }
} finally {
    Remove-Item -LiteralPath $Work -Recurse -Force
}
