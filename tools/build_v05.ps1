[CmdletBinding()]
param(
    [string] $PythonPath = '.venv/Scripts/python.exe',
    [string] $Version = '2.0.0-local',
    [string] $AssetPack = 'out/v184-final/package/AntigravityPet/assets',
    [string] $AssetLayout,
    [switch] $Sign,
    [string] $Thumbprint,
    [uri] $TimestampUrl,
    [string] $Output = 'out/v20-final'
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
    $assetSpec = Get-Content -LiteralPath 'packaging/asset-layouts.json' -Raw | ConvertFrom-Json
    $profile = & $python tools/build_manifest.py --profile-for $Version | ConvertFrom-Json
    if ($LASTEXITCODE -or !$profile) { throw 'Could not select the asset layout.' }
    if ($PSBoundParameters.ContainsKey('AssetLayout') -and $AssetLayout -cne $profile.id) {
        throw "Asset layout mismatch for $Version. Expected $($profile.id)."
    }
    $assets = (Resolve-Path -LiteralPath $AssetPack).Path
    if (Test-Path -LiteralPath $Output) { throw "Output already exists: $Output" }
    $outputPath = (New-Item -ItemType Directory -Path $Output).FullName
    $package = (New-Item -ItemType Directory -Path (Join-Path $outputPath 'package')).FullName
    $spec = (New-Item -ItemType Directory -Path (Join-Path $outputPath 'spec')).FullName
    $manifest = Join-Path $outputPath 'build.json'
    $snapshotAssets = $assets
    if ($profile.wardrobe) {
        $snapshotAssets = (New-Item -ItemType Directory -Path "$package/AntigravityPet-assets").FullName
        foreach ($file in $assetSpec.base_files) {
            Copy-Item -LiteralPath "$assets/$file" -Destination $snapshotAssets
        }
        & $python tools/compact_wardrobe.py $assets $snapshotAssets
        if ($LASTEXITCODE) { throw 'Costume roundtrip failed.' }
        $poses = New-Item -ItemType Directory -Path "$snapshotAssets/v19-poses"
        foreach ($file in $assetSpec.wardrobe_files | Where-Object { $_ -like 'v19-poses/*' }) {
            Copy-Item -LiteralPath "out/$file" -Destination $poses.FullName
        }
    }
    & $python tools/build_manifest.py $snapshotAssets $Version $manifest --layout $profile.id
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
    $destination = Join-Path $app 'assets'
    if ($profile.wardrobe) {
        [IO.Directory]::Move($snapshotAssets, $destination)
    } else {
        New-Item -ItemType Directory -Path $destination | Out-Null
        foreach ($file in $assetSpec.base_files) {
            Copy-Item -LiteralPath "$assets/$file" -Destination $destination
        }
    }
    & $python tools/build_manifest.py $destination $Version $manifest --layout $profile.id
    if ($LASTEXITCODE) { throw 'Build inputs changed.' }
    Copy-Item -LiteralPath $manifest -Destination $app
    & $python tools/collect_runtime_notices.py (Join-Path $app 'notices')
    if ($LASTEXITCODE) { throw 'Could not collect runtime notices.' }
    Copy-Item -LiteralPath 'packaging/Manage.ps1' -Destination $app
    Copy-Item -LiteralPath 'packaging/Manage.ps1' -Destination $package
    Copy-Item -LiteralPath 'packaging/Verify.ps1','packaging/asset-layouts.json' -Destination $package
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

