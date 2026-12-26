[CmdletBinding()]
param([switch]$SelfTest, [string]$PackageRoot=$PSScriptRoot)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $PackageRoot).Path
$app=Join-Path $root 'AntigravityPet'
$version=(Get-Content -LiteralPath "$root/VERSION.txt" -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+-local$') {throw 'Invalid version'}
$entries=(Get-Content -LiteralPath "$root/SHA256.json" -Raw -Encoding UTF8 | ConvertFrom-Json)
$expected=@{}
foreach ($entry in $entries) {
    $key=([string]$entry.file).Replace('\','/')
    if ($key -match '(^/|:|(^|/)(\.{1,2}|)(/|$))' -or $expected.ContainsKey($key) -or
        $entry.sha256 -notmatch '^[a-f0-9]{64}$') {throw "Invalid manifest entry: $key"}
    $expected[$key]=$entry.sha256
}
foreach ($key in 'AntigravityPet.exe','build.json','assets/frames.bin','assets/index.json','assets/pose-transitions.json') {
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
Test-PetTree $app
if ($expected.Count) { throw "Missing file: $($expected.Keys | Select-Object -First 1)" }
if ((Get-Content -LiteralPath "$app/build.json" -Raw -Encoding UTF8 | ConvertFrom-Json).version -ne $version) {throw 'Build version mismatch'}
if ((Test-Path -LiteralPath "$app/Manage.ps1") -and (Get-FileHash -LiteralPath "$root/Manage.ps1").Hash -ne (Get-FileHash -LiteralPath "$app/Manage.ps1").Hash) {throw 'Manager mismatch'}
$exe=Join-Path $app 'AntigravityPet.exe'
$result=[ordered]@{version=$version;verified_files=$entries.Count;signature=[string](Get-AuthenticodeSignature -LiteralPath $exe).Status}
if ($SelfTest) {
    $folder=(New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('PetCheck-'+[guid]::NewGuid().ToString('N')))).FullName
    $p=Start-Process -FilePath $exe -WorkingDirectory $folder -ArgumentList '--self-test-report result.json' -PassThru -WindowStyle Hidden
    if (!$p.WaitForExit(90000) -or $p.ExitCode -ne 0) {throw 'Frozen self-test failed'}
    $test=Get-Content -LiteralPath "$folder/result.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $tracks, $frames = if ($version -in '1.6.1-local','1.7.0-local','1.7.1-local','1.7.2-local','1.8.0-local','1.8.1-local','1.8.2-local','1.8.3-local','1.8.4-local','1.9.0-local','1.9.1-local','2.0.0-local') { 23,2924 } elseif ($version -like '1.6.*') { 24,2930 } else { 20,2462 }
    if ($test.version -ne $version -or $test.status -ne 'ok' -or $test.tracks -ne $tracks -or $test.frames -ne $frames -or $test.canvas -ne 320 -or !$test.pose_map) {throw 'Unexpected motion pack'}
    $result.tracks=$test.tracks
    $result.frames=$test.frames
    $result.self_test='passed'
    $result.report="$folder/result.json"
}
[pscustomobject]$result

