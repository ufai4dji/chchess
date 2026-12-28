<#
.SYNOPSIS
Build the portable ch∞ss folder with all runtime dependencies for Windows x64.

.DESCRIPTION
Creates an isolated .venv-build environment when needed, installs PyInstaller,
Pillow and pygame-ce, regenerates the icon, and runs PyInstaller.
The finished application is placed in dist\ch∞ss and archived as
dist\ch∞ss-portable-<version>.zip. The installer packages the same folder.

If Windows blocks local scripts, run:
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File packaging\build_exe.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv-build"
$Python = Join-Path $Venv "Scripts\python.exe"
$Infinity = [string][char]0x221E
$AppName = "ch${Infinity}ss"
$Dist = Join-Path $Root "dist"
$AppDir = Join-Path $Dist $AppName
$Exe = Join-Path $AppDir ($AppName + ".exe")

Set-Location -LiteralPath $Root

if (-not (Test-Path -LiteralPath $Python)) {
    $Launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($Launcher) {
        & $Launcher.Source -3.15 -m venv $Venv
    } else {
        $Base = Get-Command python -ErrorAction SilentlyContinue
        if (-not $Base) { throw "Python 3.10+ was not found. Install it from python.org and try again." }
        & $Base.Source -m venv $Venv
    }
    if ($LASTEXITCODE -ne 0) { throw "Could not create the build environment." }
    & $Python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot "requirements-build.txt")
    if ($LASTEXITCODE -ne 0) { throw "Could not install the build dependencies." }
}

& $Python -c "import PyInstaller, PIL, pygame" 2>$null
if ($LASTEXITCODE -ne 0) {
    & $Python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot "requirements-build.txt")
    if ($LASTEXITCODE -ne 0) { throw "Could not install the build dependencies." }
}

& $Python (Join-Path $Root "tools\make_icon.py")
if ($LASTEXITCODE -ne 0) { throw "Could not generate the icon." }

& $Python -m PyInstaller --noconfirm --clean --distpath $Dist --workpath (Join-Path $Root "build\pyinstaller") (Join-Path $PSScriptRoot "chchess.spec")
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $Exe -PathType Leaf)) { throw "PyInstaller failed to build the application folder." }

# Fail the build if the runtime dependencies are not staged next to the EXE.
$Internal = Join-Path $AppDir "_internal"
foreach ($Dependency in @("SDL2.dll", "python315.dll", "base_library.zip")) {
    if (-not (Test-Path -LiteralPath (Join-Path $Internal $Dependency) -PathType Leaf)) {
        throw "The portable build is missing a runtime dependency: _internal\$Dependency"
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $Internal "assets\engine\fairy-stockfish_x86-64-modern.exe") -PathType Leaf)) {
    throw "The portable build is missing the bundled Fairy-Stockfish engine."
}

# Make a portable archive from the same folder that the Inno Setup installer packages.
$VersionMatch = Select-String -LiteralPath (Join-Path $PSScriptRoot "version_info.txt") -Pattern 'StringStruct\("ProductVersion",\s*"([^"]+)"\)' | Select-Object -First 1
if (-not $VersionMatch) { throw "Could not read ProductVersion from packaging\version_info.txt." }
$Version = $VersionMatch.Matches[0].Groups[1].Value
$Zip = Join-Path $Dist ("ch" + $Infinity + "ss-portable-" + $Version + ".zip")
if (Test-Path -LiteralPath $Zip) { Remove-Item -LiteralPath $Zip -Force }
Compress-Archive -LiteralPath $AppDir -DestinationPath $Zip -CompressionLevel Optimal
if (-not (Test-Path -LiteralPath $Zip -PathType Leaf)) { throw "Could not create the portable ZIP archive." }

$FolderMb = [math]::Round(((Get-ChildItem -LiteralPath $AppDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
$ZipMb = [math]::Round((Get-Item -LiteralPath $Zip).Length / 1MB, 1)
Write-Host "Built portable folder: $AppDir ($FolderMb MB)"
Write-Host "Built portable archive: $Zip ($ZipMb MB)"
