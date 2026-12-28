<#
.SYNOPSIS
Build the ch∞ss installer with Inno Setup 7.

.DESCRIPTION
Finds ISCC.exe from Inno Setup 7 (or uses -IsccPath), compiles
packaging\chchess.iss, and writes the installer and SHA-256 checksum to dist\.
The portable application folder dist\ch∞ss (built by build_exe.ps1) must
already exist. The installer packages that folder with every runtime dependency.
Run from any directory:
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File packaging\build_installer.ps1
#>
[CmdletBinding()]
param(
    [string]$IsccPath = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Infinity = [string][char]0x221E
$ExeName = "ch${Infinity}ss.exe"
$Script = Join-Path $PSScriptRoot "chchess.iss"

if (-not $IsccPath) {
    $Candidates = @()
    if (${env:ProgramFiles}) {
        $Candidates += (Join-Path ${env:ProgramFiles} "Inno Setup 7\ISCC.exe")
    }
    if (${env:ProgramFiles(x86)}) {
        $Candidates += (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 7\ISCC.exe")
    }
    $OnPath = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($OnPath) {
        $Candidates += $OnPath.Source
    }
    foreach ($Candidate in $Candidates) {
        if ($Candidate -and (Test-Path -LiteralPath $Candidate -PathType Leaf)) {
            $IsccPath = $Candidate
            break
        }
    }
}

if (-not $IsccPath -or -not (Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
    throw "Inno Setup 7 ISCC.exe was not found. Install it or pass -IsccPath with the full path to ISCC.exe."
}
$IsccPath = (Resolve-Path -LiteralPath $IsccPath).Path

# Ask the compiler for its banner. This also rejects a stray Inno Setup 6 install on PATH.
# ProcessStartInfo is used here because redirected native stderr can throw in Windows PowerShell 5.1.
$StartInfo = New-Object System.Diagnostics.ProcessStartInfo
$StartInfo.FileName = $IsccPath
$StartInfo.UseShellExecute = $false
$StartInfo.RedirectStandardOutput = $true
$StartInfo.RedirectStandardError = $true
$StartInfo.CreateNoWindow = $true
$Probe = New-Object System.Diagnostics.Process
$Probe.StartInfo = $StartInfo
[void]$Probe.Start()
$Banner = $Probe.StandardOutput.ReadToEnd() + $Probe.StandardError.ReadToEnd()
$Probe.WaitForExit()
$Probe.Dispose()
if ($Banner -notmatch "Inno Setup 7") {
    throw "Inno Setup 7 is required, but this compiler is not version 7: $IsccPath"
}

$Required = @(
    (Join-Path $Root ("dist\ch" + $Infinity + "ss\" + $ExeName)),
    (Join-Path $Root ("dist\ch" + $Infinity + "ss\_internal\SDL2.dll")),
    (Join-Path $Root ("dist\ch" + $Infinity + "ss\_internal\assets\engine\fairy-stockfish_x86-64-modern.exe")),
    (Join-Path $Root "assets\icon.ico"),
    (Join-Path $Root "LICENSE"),
    (Join-Path $Root "THIRD_PARTY_NOTICES.md")
)
foreach ($Item in $Required) {
    if (-not (Test-Path -LiteralPath $Item -PathType Leaf)) {
        throw "Required build input is missing: $Item"
    }
}

$VersionMatch = Select-String -LiteralPath $Script -Pattern '^#define MyAppVersion\s+"([^"]+)"' | Select-Object -First 1
if (-not $VersionMatch) {
    throw "Could not read MyAppVersion from $Script"
}
$Version = $VersionMatch.Matches[0].Groups[1].Value

Push-Location -LiteralPath $Root
try {
    # Let ISCC report a failed compile itself and check its exit code below.
    $PreviousErrorAction = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $IsccPath $Script
    $CompileExitCode = $LASTEXITCODE
    $ErrorActionPreference = $PreviousErrorAction
    if ($CompileExitCode -ne 0) {
        throw "Inno Setup compiler failed with exit code $CompileExitCode."
    }
} finally {
    if ($null -ne $PreviousErrorAction) {
        $ErrorActionPreference = $PreviousErrorAction
    }
    Pop-Location
}

$Artifact = Join-Path $Root ("dist\ch" + $Infinity + "ss-setup-" + $Version + ".exe")
if (-not (Test-Path -LiteralPath $Artifact -PathType Leaf)) {
    throw "Compiler finished without producing the expected file: $Artifact"
}

$Item = Get-Item -LiteralPath $Artifact
$Hash = (Get-FileHash -LiteralPath $Artifact -Algorithm SHA256).Hash.ToLowerInvariant()
$ChecksumLines = @($Hash + "  " + $Item.Name)
$PortableZip = Join-Path $Root ("dist\ch" + $Infinity + "ss-portable-" + $Version + ".zip")
if (Test-Path -LiteralPath $PortableZip -PathType Leaf) {
    $PortableItem = Get-Item -LiteralPath $PortableZip
    $PortableHash = (Get-FileHash -LiteralPath $PortableZip -Algorithm SHA256).Hash.ToLowerInvariant()
    $ChecksumLines += $PortableHash + "  " + $PortableItem.Name
}
$ChecksumFile = Join-Path $Root "dist\SHA256SUMS.txt"
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($ChecksumFile, ($ChecksumLines -join "`n") + "`n", $Utf8NoBom)

Write-Host "Built installer: $Artifact"
Write-Host ("Size: {0:N2} MB" -f ($Item.Length / 1MB))
Write-Host "SHA-256: $Hash"
