[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Package,
    [Parameter(Mandatory)] [string] $TestDirectory
)

$ErrorActionPreference = 'Stop'
$archive = (Resolve-Path -LiteralPath $Package).Path
if (Test-Path -LiteralPath $TestDirectory) { throw 'Use a new test directory.' }
$test = (New-Item -ItemType Directory -Path $TestDirectory).FullName
$expanded = Join-Path $test 'expanded'
$installRoot = Join-Path $test 'installed'
Expand-Archive -LiteralPath $archive -DestinationPath $expanded
$installer = Join-Path $expanded 'Install.ps1'
$exe = & $installer -InstallRoot $installRoot
$report = Join-Path $test 'self-test.json'
$proc = Start-Process -FilePath $exe -ArgumentList @('--self-test-report', ('"' + $report + '"')) `
    -WorkingDirectory $test -WindowStyle Hidden -PassThru
if (-not $proc.WaitForExit(40000)) {
    $proc.Kill()
    throw 'The candidate self-test timed out.'
}
if ($proc.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $report)) {
    throw "The candidate self-test failed with exit code $($proc.ExitCode)."
}
$result = Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
$expectedVersion = (Get-Content (Join-Path $expanded 'VERSION.txt') -Raw).Trim()
$tracks, $frames = if ($expectedVersion -in '1.6.1-local','1.7.0-local','1.7.1-local','1.7.2-local','1.8.0-local','1.8.1-local','1.8.2-local','1.8.3-local','1.8.4-local','1.9.0-local','1.9.1-local','2.0.0-local') { 23,2924 } elseif ($expectedVersion -like '1.6.*') { 24,2930 } else { 20,2462 }
if ($result.version -ne $expectedVersion -or $result.status -ne 'ok' -or $result.tracks -ne $tracks -or $result.frames -ne $frames -or
    $result.canvas -ne 320 -or -not $result.pose_map) {
    throw 'The candidate did not validate the expected full motion pack.'
}
$before = (Get-FileHash -LiteralPath $exe).Hash
$protected = $false
try {
    & $installer -InstallRoot $installRoot
} catch {
    if ($_.Exception.Message -notlike 'Version already exists:*') { throw }
    $protected = $true
}
if (-not $protected -or (Get-FileHash -LiteralPath $exe).Hash -ne $before) {
    throw 'The existing candidate version was not protected.'
}
Write-Output "Installed from the archive: $exe"
Write-Output "Decoded $($result.tracks) tracks, $($result.frames) frames at $($result.canvas) px."
Write-Output 'Reinstall refused to overwrite the existing version.'
