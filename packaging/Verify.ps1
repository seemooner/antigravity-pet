[CmdletBinding()]
param(
    [switch]$SelfTest,
    [string]$PackageRoot=$PSScriptRoot,
    [string]$PayloadRoot,
    [string]$InventoryJson,
    [string]$SelfTestReport
)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $PackageRoot).Path
$app=if ($PayloadRoot) { (Resolve-Path -LiteralPath $PayloadRoot).Path } else { Join-Path $root 'AntigravityPet' }
$version=(Get-Content -LiteralPath "$root/VERSION.txt" -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+-local$') {throw 'Invalid version'}
if (!$PSBoundParameters.ContainsKey('InventoryJson')) {
    $InventoryJson=Get-Content -LiteralPath "$root/SHA256.json" -Raw -Encoding UTF8
}
$entries=$InventoryJson | ConvertFrom-Json
$expected=@{}
foreach ($entry in $entries) {
    $key=([string]$entry.file).Replace('\','/')
    if ($key -match '(^/|:|(^|/)(\.{1,2}|)(/|$))' -or $expected.ContainsKey($key) -or
        $entry.sha256 -notmatch '^[a-f0-9]{64}$') {throw "Invalid manifest entry: $key"}
    $expected[$key]=$entry.sha256
}
foreach ($key in 'AntigravityPet.exe','build.json') {
    if (!$expected.ContainsKey($key)) {throw "Missing manifest entry: $key"}
}
function Test-PetTree($path) {
    if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Redirected payload'}
    foreach ($item in Get-ChildItem -LiteralPath $path -Force) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Redirected entry'}
        if ($item.PSIsContainer) {Test-PetTree $item.FullName; continue}
        $key=$item.FullName.Substring($app.Length+1).Replace('\','/')
        if (!$expected.ContainsKey($key)) {throw "Unexpected file: $key"}
        if ((Get-FileHash -LiteralPath $item.FullName).Hash -ne $expected[$key]) {throw "Hash mismatch: $key"}
        $expected.Remove($key)
    }
}
$inventory=$expected.Clone()
Test-PetTree $app
if ($expected.Count) { throw "Missing file: $($expected.Keys | Select-Object -First 1)" }
$build=Get-Content -LiteralPath "$app/build.json" -Raw -Encoding UTF8 | ConvertFrom-Json
if ($build.version -ne $version) {throw 'Build version mismatch'}
$spec=Get-Content -LiteralPath "$PSScriptRoot/asset-layouts.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$number=[version]($version -replace '-local$','')
$profile=$spec.profiles | Where-Object { $number -ge [version]$_.since } | Select-Object -First 1
if (!$profile) {throw "No asset layout for $version"}
if ($build.PSObject.Properties['asset_layout'] -and
    ($build.asset_layout -isnot [string] -or $build.asset_layout -cne $profile.id)) {
    throw "Asset layout mismatch for $version. Expected $($profile.id)."
}
$assets=@($spec.base_files)
if ($profile.wardrobe) { $assets += $spec.wardrobe_files }
foreach ($asset in $assets) {
    $key="assets/$asset"
    if (!$inventory.ContainsKey($key)) { throw "Missing manifest entry: $key" }
    if ($profile.wardrobe -or $build.assets -or $build.asset_layout) {
        $hash=$null
        if ($build.assets) { $hash=$build.assets.PSObject.Properties[$asset] }
        if (!$hash -or $hash.Value -ne $inventory[$key]) { throw "Build asset hash mismatch: $asset" }
    }
}
if ((Test-Path -LiteralPath "$app/Manage.ps1") -and (Get-FileHash -LiteralPath "$root/Manage.ps1").Hash -ne (Get-FileHash -LiteralPath "$app/Manage.ps1").Hash) {throw 'Manager mismatch'}
$exe=Join-Path $app 'AntigravityPet.exe'
$result=[ordered]@{version=$version;verified_files=$entries.Count;signature=[string](Get-AuthenticodeSignature -LiteralPath $exe).Status}
if ($SelfTest) {
    $folder=(New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('PetCheck-'+[guid]::NewGuid().ToString('N')))).FullName
    $p=Start-Process -FilePath $exe -WorkingDirectory $folder -ArgumentList '--self-test-report result.json' -PassThru -WindowStyle Hidden
    if (!$p.WaitForExit(90000) -or $p.ExitCode -ne 0) {throw 'Frozen self-test failed'}
    $SelfTestReport="$folder/result.json"
}
if ($SelfTestReport) {
    $test=Get-Content -LiteralPath $SelfTestReport -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($test.version -ne $version -or $test.status -ne 'ok' -or $test.tracks -ne $profile.tracks -or
        $test.frames -ne $profile.frames -or $test.canvas -ne $spec.canvas -or !$test.pose_map) {throw 'Unexpected motion pack'}
    $result.tracks=$test.tracks
    $result.frames=$test.frames
    $result.self_test='passed'
    $result.report=$SelfTestReport
}
[pscustomobject]$result

