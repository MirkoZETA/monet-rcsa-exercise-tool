# Windows PowerShell 5.1 or PowerShell 7; no activation or administrator required.
[CmdletBinding()]
param(
    [switch]$Console,
    [switch]$Clean,
    [string]$PythonExe
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Invoke-Checked {
    param([string]$Program, [string[]]$ArgumentList)
    & $Program @ArgumentList
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

$ExitStatus = 0
$TranscriptStarted = $false
$OldConsoleSetting = $env:MONET_BUILD_CONSOLE
try {
    if ($env:OS -ne 'Windows_NT') { throw 'Build on a Windows host with Python 3.12 x64.' }
    $Repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
    $Venv = Join-Path $Repo '.venv-windows-build'
    $BuildRoot = Join-Path $Repo 'build\windows-internal'
    $Name = if ($Console) { 'MONet-GUI-Console' } else { 'MONet-GUI' }
    $Work = Join-Path $BuildRoot $Name
    $Dist = Join-Path $Repo 'dist'
    $Output = Join-Path $Dist $Name
    $Lock = Join-Path $PSScriptRoot 'requirements-windows.lock'
    $Spec = Join-Path $PSScriptRoot 'monet_gui.spec'
    if (-not (Test-Path -LiteralPath (Join-Path $Repo 'backend_contract.json'))) {
        throw 'Cannot find the GUI checkout root.'
    }
    if ($Clean) {
        # Only disposable paths owned by this recipe. Never the results directory.
        foreach ($Path in @($Venv, $Work, $Output)) {
            if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force }
        }
    }
    New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null
    $Log = Join-Path $BuildRoot ("build-{0}-{1}.log" -f $Name, (Get-Date -Format 'yyyyMMdd-HHmmss'))
    Start-Transcript -LiteralPath $Log | Out-Null
    $TranscriptStarted = $true
    $Commit = & git -C $Repo rev-parse HEAD
    if ($LASTEXITCODE -ne 0) { throw 'Git could not identify the source commit.' }
    $Branch = & git -C $Repo rev-parse --abbrev-ref HEAD
    if ($LASTEXITCODE -ne 0) { throw 'Git could not identify the branch.' }
    $Changes = @(& git -C $Repo status --porcelain --untracked-files=normal)
    if ($LASTEXITCODE -ne 0) { throw 'Git status failed.' }
    Write-Host "Internal source: $Branch at $Commit"
    if ($Changes.Count) { Write-Warning 'Working tree has local changes; recorded in build-info.json.' }
    $CheckPython = "import struct,sys,platform; assert sys.platform=='win32' and sys.version_info[:2]==(3,12) and struct.calcsize('P')==8 and platform.machine().upper() in ('AMD64','X86_64'), 'Use Windows Python 3.12 x64'; print(sys.version)"
    if (-not (Test-Path -LiteralPath (Join-Path $Venv 'Scripts\python.exe'))) {
        if ($PythonExe) {
            Invoke-Checked -Program $PythonExe -ArgumentList @('-I', '-c', $CheckPython)
            Invoke-Checked -Program $PythonExe -ArgumentList @('-I', '-m', 'venv', $Venv)
        } else {
            Invoke-Checked -Program 'py' -ArgumentList @('-3.12', '-I', '-c', $CheckPython)
            Invoke-Checked -Program 'py' -ArgumentList @('-3.12', '-I', '-m', 'venv', $Venv)
        }
    }
    $BuildPython = Join-Path $Venv 'Scripts\python.exe'
    Invoke-Checked -Program $BuildPython -ArgumentList @('-I', '-c', $CheckPython)
    # Hash-locked Windows wheels, including all runtime and packaging dependencies.
    Invoke-Checked -Program $BuildPython -ArgumentList @('-I', '-m', 'pip', 'install', '--disable-pip-version-check', '--isolated', '--index-url', 'https://pypi.org/simple', '--only-binary=:all:', '--require-hashes', '-r', $Lock)
    Invoke-Checked -Program $BuildPython -ArgumentList @('-I', '-m', 'pip', 'check')
    Invoke-Checked -Program $BuildPython -ArgumentList @('-I', (Join-Path $PSScriptRoot 'verify_environment.py'), $Lock)
    $PythonVersion = & $BuildPython -I -c 'import sys; print(sys.version)'
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read Python version.' }
    $InstallerVersion = & $BuildPython -I -m PyInstaller --version
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read PyInstaller version.' }
    $Freeze = @(& $BuildPython -I -m pip freeze --all)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot record dependency versions.' }
    Write-Host "Python: $PythonVersion; PyInstaller: $InstallerVersion"
    $env:MONET_BUILD_CONSOLE = if ($Console) { '1' } else { '0' }
    Invoke-Checked -Program $BuildPython -ArgumentList @('-I', '-m', 'PyInstaller', '--noconfirm', '--clean', '--distpath', $Dist, '--workpath', $Work, $Spec)
    # The schema is inert metadata; copy it beside the seed after onedir collection.
    Copy-Item -LiteralPath (Join-Path $Repo 'backend_contract.schema.json') -Destination (Join-Path $Output '_internal\backend_contract.schema.json') -Force
    $Runtime = Get-Content -LiteralPath (Join-Path $Output '_internal\windows-runtime.json') -Raw | ConvertFrom-Json
    foreach ($Required in @(
        ($Name + '.exe'),
        '_internal\backend_contract.json', '_internal\backend_contract.schema.json',
        '_internal\PyQt6\Qt6\plugins\platforms\qwindows.dll',
        '_internal\matplotlib\mpl-data\matplotlibrc'
    )) {
        if (-not (Test-Path -LiteralPath (Join-Path $Output $Required) -PathType Leaf)) {
            throw "Build is missing required runtime file: $Required"
        }
    }
    $Info = [ordered]@{
        kind = 'Windows x86_64; unsigned; onedir'
        commit = "$Commit"; branch = "$Branch"; local_changes = $Changes
        python = "$PythonVersion"; pyinstaller = "$InstallerVersion"; dependencies = $Freeze
        requirements_sha256 = (Get-FileHash -LiteralPath $Lock -Algorithm SHA256).Hash
        contract_sha256 = (Get-FileHash -LiteralPath (Join-Path $Repo 'backend_contract.json') -Algorithm SHA256).Hash
        built_at = (Get-Date).ToString('o'); console = [bool]$Console
        windows_runtime = $Runtime.windows_runtime
        numpy_runtime_transformation = $Runtime.numpy_runtime_transformation
        removed_runtime_files = $Runtime.removed_runtime_files
    }
    $Info | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $Output 'build-info.json') -Encoding UTF8
    Write-Host "Internal application: $Output"
    Write-Host "Keep the entire folder together. Build transcript: $Log"
} catch {
    Write-Error -Message $_ -ErrorAction Continue
    $ExitStatus = 1
} finally {
    $env:MONET_BUILD_CONSOLE = $OldConsoleSetting
    if ($TranscriptStarted) { Stop-Transcript | Out-Null }
}
exit $ExitStatus
