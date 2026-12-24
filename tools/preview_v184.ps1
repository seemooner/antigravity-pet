[CmdletBinding()]
param([switch]$CheckStartup)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$build = Join-Path $project 'out/v184-final/package'
$exe = (Resolve-Path (Join-Path $build 'AntigravityPet/AntigravityPet.exe')).Path
if ((Get-Content (Join-Path $build 'VERSION.txt') -Raw).Trim() -ne '1.8.4-local') {
    throw 'Unexpected build. This shortcut is only for V1.8.4 preview.'
}
$folder = if ($CheckStartup) { 'out/review/startup-' + [guid]::NewGuid().ToString('N') } else { 'out/preview184-profile' }
$root = [IO.Directory]::CreateDirectory((Join-Path $project $folder)).FullName
$arguments = @('--demo-quota', '--preferences', ('"' + $root + '\settings.ini"'),
               '--quota-history', ('"' + $root + '\quota-history.json"'))
if ($CheckStartup) {
    $report = Join-Path $root 'ready.json'
    $arguments += @('--startup-report', ('"' + $report + '"'))
    $proc = Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList $arguments -WindowStyle Hidden -PassThru
    if (!$proc.WaitForExit(30000) -or $proc.ExitCode -ne 0) { throw 'Startup check failed' }
    $ready = Get-Content $report -Raw | ConvertFrom-Json
    if ($ready.version -ne '1.8.4-local' -or $ready.track -ne 'idle') { throw 'Unexpected first frame' }
    $ready
} else {
    Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList $arguments
}





