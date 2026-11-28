[CmdletBinding()]
param([switch]$SkipInstall)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program exited with code $LASTEXITCODE"
    }
}

$buildDir = Join-Path $PSScriptRoot '.build'
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    Invoke-Checked python @('-m', 'venv', '.venv')
}
if (-not $SkipInstall) {
    Invoke-Checked $python @('-m', 'pip', 'install', '-r', 'requirements-build.txt')
}

$version = '1.5.1'
$hash = 'bb849221c06b8fdbff42aefb86baea9c07256568658d80f4be72a39a2a1632dc'
$archive = Join-Path $buildDir "ncmdump-$version.zip"
if (-not (Test-Path -LiteralPath $archive)) {
    Invoke-WebRequest -Uri "https://github.com/taurusxin/ncmdump/releases/download/$version/ncmdump-$version-windows-amd64.zip" -OutFile $archive
}
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash -ne $hash) {
    throw "SHA-256 mismatch: $archive"
}
$ncmDir = Join-Path $buildDir "ncmdump-$version"
Expand-Archive -LiteralPath $archive -DestinationPath $ncmDir -Force
$converter = Join-Path $ncmDir 'ncmdump.exe'
$ncmLicense = Join-Path $buildDir 'ncmdump-LICENSE.txt'
if (-not (Test-Path -LiteralPath $ncmLicense)) {
    Invoke-WebRequest -Uri "https://raw.githubusercontent.com/taurusxin/ncmdump/$version/LICENSE.txt" -OutFile $ncmLicense
}

$go = (Get-Command go -ErrorAction Stop).Source
$unlockVersion = 'v0.2.12'
$unlockModule = "unlock-music.dev/cli@$unlockVersion"
$unlockDir = Join-Path $buildDir "unlock-music-$($unlockVersion.TrimStart('v'))"
$unlockBinary = Join-Path $unlockDir 'um.exe'
$unlockBuildModule = Join-Path $PSScriptRoot 'tools/unlock-music'
$previousCgo = $env:CGO_ENABLED
Push-Location -LiteralPath $unlockBuildModule
try {
    $env:CGO_ENABLED = '0'
    $unlockModuleInfo = Invoke-Checked $go @('mod', 'download', '-json', $unlockModule) | Out-String | ConvertFrom-Json
    if ($unlockModuleInfo.Sum -ne 'h1:mB/qjsILXij9I6jd3EInlIHlFERNX6ePypJ6WyEvcjk=') {
        throw "Go module checksum mismatch: $unlockModule"
    }
    New-Item -ItemType Directory -Force -Path $unlockDir | Out-Null
    Invoke-Checked $go @('build', '-mod=readonly', '-trimpath', '-o', $unlockBinary, 'unlock-music.dev/cli/cmd/um')
    $goSourceRoot = Invoke-Checked $go @('env', 'GOROOT')
} finally {
    $env:CGO_ENABLED = $previousCgo
    Pop-Location
}
$unlockBuild = Invoke-Checked $go @('version', '-m', $unlockBinary)

$appIcon = Join-Path $buildDir 'app.ico'
$resources = Join-Path $PSScriptRoot 'resources'
$releaseRoot = Join-Path $PSScriptRoot 'dist/MultiFormat'
$releaseZip = Join-Path $PSScriptRoot 'dist/NCMConverter-MultiFormat-Windows-x64.zip'
Invoke-Checked $python @('-c', 'import sys; from app import MINT, create_app, icon; app = create_app(); assert icon("audio-lines", MINT, 64).pixmap(64, 64).save(sys.argv[1], "ICO")', $appIcon)
Invoke-Checked $python @(
    '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
    '--name', 'NCMConverter', '--icon', $appIcon, '--specpath', '.build', '--workpath', '.build/packager',
    '--distpath', $releaseRoot, '--add-data', ($resources + ':resources'), '--add-binary', ($converter + ':tools'),
    '--add-binary', ($unlockBinary + ':tools'), 'app.py'
)

$distDir = Join-Path $releaseRoot 'NCMConverter'
$licenses = Join-Path $distDir 'licenses'
New-Item -ItemType Directory -Force -Path $licenses | Out-Null
Copy-Item -LiteralPath $ncmLicense -Destination (Join-Path $licenses 'ncmdump-MIT.txt')
$unlockLicenses = Join-Path $licenses 'unlock-music'
New-Item -ItemType Directory -Force -Path $unlockLicenses | Out-Null
$unlockBuild | Set-Content -LiteralPath (Join-Path $unlockLicenses 'modules.txt') -Encoding UTF8
foreach ($entry in $unlockBuild) {
    if ($entry -match '^\s+(?:mod|dep)\s+(\S+)\s+(\S+)\s+') {
        $moduleName = $Matches[1]
        $moduleVersion = $Matches[2]
        $moduleInfo = Invoke-Checked $go @('mod', 'download', '-json', "$moduleName@$moduleVersion") |
            Out-String | ConvertFrom-Json
        $licenseFiles = Get-ChildItem -LiteralPath $moduleInfo.Dir -File |
            Where-Object Name -Match '^(COPYING|LICENSE|NOTICE|PATENTS)'
        foreach ($file in $licenseFiles) {
            $component = $moduleName -replace '/', '_'
            Copy-Item -LiteralPath $file.FullName -Destination (Join-Path $unlockLicenses "$component-$($file.Name)")
        }
    }
}
Copy-Item -LiteralPath (Join-Path $goSourceRoot 'LICENSE') -Destination (Join-Path $unlockLicenses 'Go-LICENSE.txt')
# Go's module cache can contain read-only files. Keep the build output replaceable.
Get-ChildItem -LiteralPath $unlockLicenses -File | ForEach-Object { $_.IsReadOnly = $false }
Copy-Item -LiteralPath 'resources/icons/LICENSE' -Destination (Join-Path $licenses 'Lucide-LICENSE.txt')
foreach ($component in @('pyside6_essentials', 'shiboken6', 'mutagen', 'pycryptodome')) {
    $match = Get-ChildItem -Path '.venv/Lib/site-packages' -Directory -Filter "$component-*.dist-info" | Select-Object -First 1
    if ($match) {
        $source = Join-Path $match.FullName 'licenses'
        if (Test-Path -LiteralPath $source) {
            Copy-Item -LiteralPath $source -Destination (Join-Path $licenses $component) -Recurse -Force
        } else {
            $componentLicenses = Get-ChildItem -LiteralPath $match.FullName -File |
                Where-Object Name -Match '^(COPYING|LICENSE|NOTICE)'
            foreach ($license in $componentLicenses) {
                Copy-Item -LiteralPath $license.FullName -Destination (Join-Path $licenses ($component + '-' + $license.Name))
            }
        }
    }
}
$pythonLicense = & $python -c 'import sys; from pathlib import Path; print(Path(sys.base_prefix) / "LICENSE.txt")'
if (Test-Path -LiteralPath $pythonLicense) {
    Copy-Item -LiteralPath $pythonLicense -Destination (Join-Path $licenses 'Python-LICENSE.txt')
}
Copy-Item -LiteralPath 'README.md' -Destination $distDir
Compress-Archive -LiteralPath $distDir -DestinationPath $releaseZip -CompressionLevel Optimal -Force
Get-Item -LiteralPath (Join-Path $distDir 'NCMConverter.exe'), $releaseZip |
    Select-Object FullName, Length
