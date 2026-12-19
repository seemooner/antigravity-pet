[CmdletBinding()]
param(
    [string] $PythonPath = '.venv/Scripts/python.exe',
    [string] $Version = '1.3.0-local',
    [string] $AssetPack = 'out/v02-assets-320-full',
    [switch] $Sign,
    [string] $Thumbprint,
    [uri] $TimestampUrl,
    [string] $Output = 'out/v130-local'
)

$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+-local$') { throw 'Expected an internal candidate version.' }
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $project
try {
    if ($Sign) {
        if (!$Thumbprint -or !$TimestampUrl) { throw 'Explicit certificate and timestamp URL required' }
        & ./tools/sign_candidate.ps1 -CheckOnly -Thumbprint $Thumbprint -TimestampUrl $TimestampUrl
    } elseif ($Thumbprint -or $TimestampUrl) { throw 'Specify -Sign to enable signing' }
    $python = (Resolve-Path -LiteralPath $PythonPath).Path
    $assets = (Resolve-Path -LiteralPath $AssetPack).Path
    if (Test-Path -LiteralPath $Output) { throw "Output already exists: $Output" }
    $outputPath = (New-Item -ItemType Directory -Path $Output).FullName
    $package = (New-Item -ItemType Directory -Path (Join-Path $outputPath 'package')).FullName
    $spec = (New-Item -ItemType Directory -Path (Join-Path $outputPath 'spec')).FullName
    $manifest = Join-Path $outputPath 'build.json'
    & $python tools/build_manifest.py $assets $Version $manifest
    if ($LASTEXITCODE) { throw 'Input snapshot failed.' }
    $prevErrorAction = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $python -m PyInstaller --noconfirm --onedir --windowed --noupx --name AntigravityPet `
            --distpath $package --workpath (Join-Path $outputPath 'build') --specpath $spec `
            --collect-data tzdata pet_v01.py *> (Join-Path $outputPath 'build.log')
    } finally {
        $ErrorActionPreference = $prevErrorAction
    }
    if ($LASTEXITCODE) { throw "PyInstaller failed. See $outputPath/build.log." }

    $app = Join-Path $package 'AntigravityPet'
    $destination = (New-Item -ItemType Directory -Path (Join-Path $app 'assets')).FullName
    foreach ($file in ('index.json', 'frames.bin', 'pose-transitions.json')) {
        Copy-Item -LiteralPath (Join-Path $assets $file) -Destination $destination
    }
    & $python tools/build_manifest.py $destination $Version $manifest
    if ($LASTEXITCODE) { throw 'Build inputs changed.' }
    Copy-Item -LiteralPath $manifest -Destination $app
    & $python tools/collect_runtime_notices.py (Join-Path $app 'notices')
    if ($LASTEXITCODE) { throw 'Could not collect runtime notices.' }
    Copy-Item -LiteralPath 'packaging/Manage.ps1' -Destination $app
    Copy-Item -LiteralPath 'packaging/Manage.ps1' -Destination $package
    Copy-Item -LiteralPath 'packaging/Verify.ps1' -Destination $package
    Copy-Item -LiteralPath 'packaging/Menu.ps1' -Destination $package
    Copy-Item -LiteralPath 'packaging/Install.ps1' -Destination $package
    Copy-Item -LiteralPath 'packaging/LOCAL-CANDIDATE.md' -Destination $package
    Set-Content -LiteralPath (Join-Path $package 'VERSION.txt') -Value $Version -Encoding ascii
    if ($Sign) {
        & ./tools/sign_candidate.ps1 -PackageRoot $package -Thumbprint $Thumbprint -TimestampUrl $TimestampUrl
    }
    Get-ChildItem -LiteralPath $app -File -Recurse | ForEach-Object {
        [pscustomobject]@{
            file = $_.FullName.Substring($app.Length + 1).Replace('\','/')
            sha256 = (Get-FileHash -LiteralPath $_.FullName).Hash
        }
    } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $package 'SHA256.json') -Encoding utf8
    $archive = Join-Path $outputPath "AntigravityPet-$Version.zip"
    & $python tools/package_zip.py $package $archive
    if ($LASTEXITCODE) { throw 'Archive roundtrip failed.' }
    $checksum = (Get-FileHash -LiteralPath $archive).Hash + '  ' + (Split-Path $archive -Leaf)
    Set-Content -LiteralPath "$archive.sha256" -Value $checksum -Encoding ascii
    Get-FileHash -LiteralPath $archive | Format-List
} finally {
    Pop-Location
}

