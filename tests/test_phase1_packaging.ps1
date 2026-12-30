$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$verify = Join-Path $repo 'packaging/Verify.ps1'
$install = Join-Path $repo 'packaging/Install.ps1'
$manage = Join-Path $repo 'packaging/Manage.ps1'
$spec = Get-Content "$repo/packaging/asset-layouts.json" -Raw | ConvertFrom-Json
$fixtureParent = if ($env:PET_VERIFY_ROOT) { $env:PET_VERIFY_ROOT } else { Join-Path $repo 'out' }
$testRoot = Join-Path $fixtureParent ('phase1-fixtures-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $testRoot
$installRoot = Join-Path $testRoot 'versions'

function Assert-Rejected($pattern, [scriptblock] $operation) {
    try { & $operation | Out-Null } catch {
        if ($_.Exception.Message -notlike $pattern) { throw }
        return
    }
    throw "Expected rejection: $pattern"
}

function Write-Inventory($package) {
    $app = Join-Path $package 'AntigravityPet'
    Get-ChildItem -LiteralPath $app -File -Recurse | ForEach-Object {
        @{file=$_.FullName.Substring($app.Length+1).Replace('\','/'); sha256=(Get-FileHash $_.FullName).Hash}
    } | ConvertTo-Json | Set-Content -LiteralPath "$package/SHA256.json" -Encoding UTF8
}

function New-Fixture($version, $modern) {
    $package = Join-Path $testRoot $version
    $app = Join-Path $package 'AntigravityPet'
    $names = @($spec.base_files)
    if ($modern) { $names += $spec.wardrobe_files }
    $hashes = @{}
    foreach ($name in $names) {
        $file = Join-Path "$app/assets" $name
        $null = New-Item -ItemType Directory -Path (Split-Path $file) -Force
        Set-Content -LiteralPath $file -Value $name
        $hashes[$name] = (Get-FileHash -LiteralPath $file).Hash
    }
    $build = @{version=$version;assets=$hashes}
    if ($modern) { $build.asset_layout = 'wardrobe-v1' }
    $build | ConvertTo-Json | Set-Content -LiteralPath "$app/build.json" -Encoding UTF8
    Set-Content -LiteralPath "$app/AntigravityPet.exe" -Value 'fixture'
    Set-Content -LiteralPath "$package/VERSION.txt" -Value $version
    Copy-Item -LiteralPath $manage -Destination "$app/Manage.ps1"
    Copy-Item -LiteralPath $manage -Destination "$package/Manage.ps1"
    Write-Inventory $package
    $package
}

$old = New-Fixture '1.6.0-local' $false
$modern = New-Fixture '2.0.1-local' $true
$future = New-Fixture '3.1.0-local' $true
foreach ($package in @($old,$modern,$future)) {
    $version = Split-Path $package -Leaf
    $tracks, $frames = if ($package -eq $old) { 24,2930 } else { 23,2924 }
    $report = Join-Path $testRoot 'report.json'
    $result = @{version=$version;status='ok';tracks=$tracks;frames=$frames;canvas=320;pose_map=$true}
    $result | ConvertTo-Json | Set-Content -LiteralPath $report
    if ((& $verify -PackageRoot $package -SelfTestReport $report).self_test -ne 'passed') {
        throw 'Report validation failed'
    }
    $result.frames--
    $result | ConvertTo-Json | Set-Content -LiteralPath $report
    Assert-Rejected 'Unexpected motion pack' { & $verify -PackageRoot $package -SelfTestReport $report }
}

# A rebuilt inventory and asset hash list must not make a reduced pack valid.
foreach ($package in @($modern,$future)) {
    $app = Join-Path $package 'AntigravityPet'
    $buildFile = Join-Path $app 'build.json'
    $original = Get-Content -LiteralPath $buildFile -Raw -Encoding UTF8
    $legacy = $original | ConvertFrom-Json
    $legacy.PSObject.Properties.Remove('asset_layout')
    $legacy | ConvertTo-Json | Set-Content -LiteralPath $buildFile -Encoding UTF8
    Write-Inventory $package
    & $verify -PackageRoot $package | Out-Null

    foreach ($asset in 'v19-polish/volt/frames.bin','v19-poses/0.png') {
        $file = Join-Path "$app/assets" $asset
        $backup = Join-Path $testRoot 'missing-layout-fixture'
        Move-Item -LiteralPath $file -Destination $backup
        try {
            $build = $original | ConvertFrom-Json
            $build.asset_layout = 'motion-v3'
            $build.assets.PSObject.Properties.Remove($asset)
            $build | ConvertTo-Json | Set-Content -LiteralPath $buildFile -Encoding UTF8
            Write-Inventory $package
            Assert-Rejected 'Asset layout mismatch*' { & $verify -PackageRoot $package }
        } finally {
            Move-Item -LiteralPath $backup -Destination $file
            Set-Content -LiteralPath $buildFile -Value $original -NoNewline -Encoding UTF8
            Write-Inventory $package
        }
    }

    foreach ($layout in @('motion-v3','WARDROBE-V1','unrecognized',$null)) {
        try {
            $build = $original | ConvertFrom-Json
            $build.asset_layout = $layout
            $build | ConvertTo-Json | Set-Content -LiteralPath $buildFile -Encoding UTF8
            Write-Inventory $package
            Assert-Rejected 'Asset layout mismatch*' { & $verify -PackageRoot $package }
        } finally {
            Set-Content -LiteralPath $buildFile -Value $original -NoNewline -Encoding UTF8
            Write-Inventory $package
        }
    }
}

$localBuilder = Join-Path $repo 'tools/build_v05.ps1'
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$buildOutput = Join-Path $testRoot 'invalid-build'
Assert-Rejected 'Asset layout mismatch*' {
    & $localBuilder -PythonPath $python -Version '2.0.1-local' -AssetLayout 'motion-v3' -Output $buildOutput
}
if (Test-Path -LiteralPath $buildOutput) { throw 'Invalid layout created a build directory' }

$packVersion = Join-Path $modern 'VERSION.txt'
Set-Content -LiteralPath $packVersion -Value '2.0.1'
Assert-Rejected 'Invalid version' { & $verify -PackageRoot $modern }
Assert-Rejected 'Invalid package version*' { & $install -PackageRoot $modern -InstallRoot $installRoot }
Set-Content -LiteralPath $packVersion -Value '2.0.1-local'

$file = Join-Path $modern 'AntigravityPet/assets/v19-polish/volt/frames.bin'
$backup = Join-Path $testRoot 'volt.bin'
Move-Item -LiteralPath $file -Destination $backup
Write-Inventory $modern
Assert-Rejected 'Missing manifest entry*' { & $verify -PackageRoot $modern }
Move-Item -LiteralPath $backup -Destination $file
Write-Inventory $modern
Add-Content -LiteralPath $file -Value 'tampered'
Assert-Rejected 'Hash mismatch*' { & $verify -PackageRoot $modern }
Write-Inventory $modern
Assert-Rejected 'Build asset hash mismatch*' { & $verify -PackageRoot $modern }
Assert-Rejected 'Build asset hash mismatch*' { & $install -PackageRoot $modern -InstallRoot $installRoot }
if (Test-Path -LiteralPath $installRoot) { throw 'Invalid source created an install root' }

$oldExe = & $install -PackageRoot $old -InstallRoot $installRoot
$null = & $manage -InstallRoot $installRoot -Action EnableStartup
$launcher = Join-Path $installRoot 'AntigravityPet.lnk'
$startup = Join-Path $installRoot 'TestStartup.lnk'
$protected = Join-Path $installRoot 'preferences.json'
Set-Content -LiteralPath $protected -Value 'owner data'
$oldHash = (Get-FileHash -LiteralPath $oldExe).Hash
$protectedHash = (Get-FileHash -LiteralPath $protected).Hash
$target = Join-Path $installRoot '3.1.0-local'
function Assert-PreviousInstall {
    param([switch]$Adopted)
    $status = & $manage -InstallRoot $installRoot -Action Status
    if ($status.Active -ne '1.6.0-local' -or $status.Startup -ne '1.6.0-local' -or
        (Get-FileHash -LiteralPath $oldExe).Hash -ne $oldHash -or
        (Get-FileHash -LiteralPath $protected).Hash -ne $protectedHash -or
        (Get-ChildItem -LiteralPath $installRoot -Filter '.install-*' -Force) -or
        (!$Adopted -and (Test-Path -LiteralPath $target))) { throw 'Failed install changed protected state' }
}

$copyFault = 'copy'
function Copy-Item {
    param($LiteralPath, $Destination, [switch] $Recurse)
    Microsoft.PowerShell.Management\Copy-Item @PSBoundParameters
    if ($copyFault -eq 'copy') { throw 'Injected copy failure' }
    if ($copyFault -eq 'verify' -and (Split-Path $LiteralPath -Leaf) -eq 'AntigravityPet.exe') {
        Add-Content -LiteralPath (Join-Path $Destination 'AntigravityPet.exe') -Value 'tampered copy'
    }
}
Assert-Rejected '*Injected copy failure*' { & $install -PackageRoot $future -InstallRoot $installRoot }
Assert-PreviousInstall
$copyFault = 'verify'
Assert-Rejected 'Hash mismatch*' { & $install -PackageRoot $future -InstallRoot $installRoot }
Assert-PreviousInstall
$copyFault = ''

$lock = [IO.File]::Open($startup,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
try {
    Assert-Rejected '*Replace*' { & $install -PackageRoot $future -InstallRoot $installRoot }
} finally { $lock.Dispose() }
Assert-PreviousInstall

Copy-Item -LiteralPath "$future/AntigravityPet" -Destination $target -Recurse
Assert-Rejected 'Version already exists*' { & $install -PackageRoot $future -InstallRoot $installRoot }
$adoptHash = (Get-FileHash -LiteralPath "$target/AntigravityPet.exe").Hash
$lock = [IO.File]::Open($startup,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
try {
    Assert-Rejected '*Replace*' { & $install -PackageRoot $future -InstallRoot $installRoot -AdoptExisting }
} finally { $lock.Dispose() }
Assert-PreviousInstall -Adopted
if ((Test-Path -LiteralPath "$target/.pet-files.json") -or
    (Get-FileHash -LiteralPath "$target/AntigravityPet.exe").Hash -ne $adoptHash) {
    throw 'Failed adoption changed the existing payload'
}
$null = & $install -PackageRoot $future -InstallRoot $installRoot -AdoptExisting
$status = & $manage -InstallRoot $installRoot -Action Status
if ($status.Active -ne '3.1.0-local' -or $status.Startup -ne '3.1.0-local') { throw 'Activation failed' }
Write-Output 'PASS: legacy/current/future profiles, layout downgrade rejection, copy and activation rollback, adoption'
