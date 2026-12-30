[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\AntigravityPet'),
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'

# Known Python 3.12 runtime files shipped by Antigravity Pet 2.0.1 (Windows x64).
$LegacyFiles = [ordered]@{
    '_internal\api-ms-win-core-fibers-l1-1-1.dll'          = '5EF70308BCCA628CE6B0E2856B15B1C7AE340C3F9BBBC4C1071D8C191A34A5C3'
    '_internal\api-ms-win-core-kernel32-legacy-l1-1-1.dll' = '5200B16CB2DDC61CFC07373A9A84AA85A3AB50806CA96C879C883275832944C1'
    '_internal\api-ms-win-core-sysinfo-l1-2-0.dll'         = '8A0900788859D0EB51C2F48F50CC6ED376A120B518100FA20E11D7702CCDE260'
    '_internal\python312.dll'                              = '21700F0BAD5769A1B61EA408DC0A140FFD0A356A774C6EB0CC70E574B929D2E2'
    '_internal\lz4\_version.cp312-win_amd64.pyd'           = 'A1D8664EFED26257B07ACFE77640DB0A35389D17A5A70D7C623CAE0DB74DABC7'
    '_internal\lz4\block\_block.cp312-win_amd64.pyd'       = 'D8C5D519E80EC7B517A1A6FA4B6CF905CFD9332DDC311B8F82ADAAF0B9982372'
}

function Test-PlainPathUnderRoot([string]$Path, [string]$Root) {
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    $current = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $rootFull = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    while ($current) {
        $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { return $false }
        if ([string]::Equals($current, $rootFull, [StringComparison]::OrdinalIgnoreCase)) { return $true }
        $parent = Split-Path -Path $current -Parent
        if (-not $parent -or [string]::Equals($parent, $current, [StringComparison]::OrdinalIgnoreCase)) { return $false }
        $current = $parent.TrimEnd('\')
    }
    return $false
}

if (-not (Test-Path -LiteralPath $InstallDir -PathType Container)) {
    throw "Install directory not found: $InstallDir"
}
$rootItem = Get-Item -LiteralPath $InstallDir -Force
if ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw "Refusing to inspect redirected install directory: $InstallDir"
}
$root = [IO.Path]::GetFullPath($InstallDir).TrimEnd('\')

$exe = Join-Path $root 'AntigravityPet.exe'
$manifestPath = Join-Path $root 'build.json'
if (-not (Test-PlainPathUnderRoot $exe $root) -or -not (Test-PlainPathUnderRoot $manifestPath $root)) {
    throw "Valid Antigravity Pet installation not found in: $root"
}

$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$pyVersion = [string]$manifest.python
if (-not $pyVersion -or $pyVersion -like '3.12.*') {
    throw "Current installation is still on Python '$pyVersion'; refusing to remove 3.12 runtime files."
}

if ($Apply) {
    foreach ($proc in Get-Process -Name 'AntigravityPet' -ErrorAction SilentlyContinue) {
        if ($proc.Path -and [string]::Equals([IO.Path]::GetFullPath($proc.Path), $exe, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Exit the installed Antigravity Pet before running cleanup with -Apply.'
        }
    }
}

$matched = @()
$removed = @()
$skippedModified = @()
$skippedRedirected = @()
$missing = @()

foreach ($entry in $LegacyFiles.GetEnumerator()) {
    $rel = $entry.Key
    $expectedHash = $entry.Value
    $full = Join-Path $root $rel
    if (-not (Test-Path -LiteralPath $full)) {
        $missing += $rel
        continue
    }
    if (-not (Test-PlainPathUnderRoot $full $root)) {
        $skippedRedirected += $rel
        continue
    }
    $actualHash = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
    if (-not [string]::Equals($actualHash, $expectedHash, [StringComparison]::OrdinalIgnoreCase)) {
        $skippedModified += $rel
        continue
    }
    $matched += $rel
    if ($Apply) {
        if (-not (Test-PlainPathUnderRoot $full $root)) {
            $skippedRedirected += $rel
            continue
        }
        Remove-Item -LiteralPath $full -Force
        $removed += $rel
    }
}

[pscustomobject]@{
    mode               = if ($Apply) { 'apply' } else { 'dry-run' }
    install_dir        = $root
    version            = [string]$manifest.version
    python             = $pyVersion
    matched            = $matched
    removed            = $removed
    skipped_modified   = $skippedModified
    skipped_redirected = $skippedRedirected
    missing            = $missing
}
