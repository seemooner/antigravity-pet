[CmdletBinding()]
param([Parameter(Mandatory)][string]$Archive, [switch]$Install)
$ErrorActionPreference = 'Stop'
$zip = (Resolve-Path -LiteralPath $Archive).Path
$sha = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
if ($sha -ne '74A19178F00F38D7FFFFE912516EDD281A965C72C2F2358019AD80F23CE1EC97') { throw 'Unexpected RC1 archive' }
$base = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) ('AntigravityPet-Test\异机 验收-' + [guid]::NewGuid().ToString('N').Substring(0,8))
$dir = Join-Path $base 'expanded'
New-Item -Path $base -ItemType Directory | Out-Null
Write-Host $base
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::ExtractToDirectory($zip,$dir)
$check = & "$dir\Verify.ps1" -SelfTest
if ($check.verified_files -ne 832 -or $check.self_test -ne 'passed') { throw 'RC1 verification failed' }
$result = [ordered]@{
    utc=[DateTimeOffset]::UtcNow.ToString('o')
    windows=[Environment]::OSVersion.VersionString
    version=$check.version
    sha256=$sha
    files=$check.verified_files
    signature=$check.signature
    self_test=$check.self_test
    tracks=$check.tracks
    frames=$check.frames
    isolated_install='not_run'
}
if ($Install) {
    $installed = & "$dir\Install.ps1" -InstallRoot "$base\versions"
    $app = Join-Path $base 'versions\0.9.0-local\AntigravityPet.exe'
    if ($installed -ne $app -or (Get-FileHash -LiteralPath $app).Hash -ne (Get-FileHash -LiteralPath "$dir\AntigravityPet\AntigravityPet.exe").Hash) {throw 'Installed executable mismatch'}
    $p = Start-Process -FilePath $app -WorkingDirectory $base -ArgumentList '--self-test-report installed.json' -PassThru -WindowStyle Hidden
    if (!$p.WaitForExit(90000) -or $p.ExitCode -ne 0) {throw 'Installed self-test failed'}
    $test = Get-Content -LiteralPath "$base\installed.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($test.status -ne 'ok' -or $test.version -ne $check.version -or $test.tracks -ne 20 -or $test.frames -ne 2462 -or $test.canvas -ne 320 -or !$test.pose_map) {throw 'Installed asset mismatch'}
    $result.isolated_install='passed'
}
$result | ConvertTo-Json | Set-Content -LiteralPath "$base\result.json" -Encoding UTF8
[pscustomobject]$result
