[CmdletBinding()]
param([Parameter(Mandatory)] [string]$Package, [Parameter(Mandatory)] [string]$Root, [ValidateSet('0.7.1-local','0.7.3-local','0.7.4-local','0.8.0-local','0.9.0-local','1.0.0-local','1.0.1-local')] [string]$OldVersion='1.0.1-local')
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $Root).Path
$out=(Resolve-Path (Join-Path $PSScriptRoot '../out')).Path
if (!$root.StartsWith($out+'\',[StringComparison]::OrdinalIgnoreCase)) {throw 'Use an isolated fixture in out'}
$pkg=(Resolve-Path $Package).Path
$manage=Join-Path $pkg 'Manage.ps1'
$installer=Join-Path $pkg 'Install.ps1'
$old=$OldVersion
$new=(Get-Content -LiteralPath (Join-Path $pkg 'VERSION.txt') -Raw).Trim()
function Assert-PetState([string]$active,[string]$startup,[int]$count) {
    $s=& $manage -InstallRoot $root
    if (!$s.Isolated -or $s.Active -ne $active -or $s.Startup -ne $startup -or $s.Installed.Count -ne $count) {
        throw "Mismatch: $($s | ConvertTo-Json -Compress)"
    }
    Write-Output "Verified active=$active login=$startup installed=$count"
}
function Assert-Rejected([scriptblock]$operation,[string]$pattern) {
    try { & $operation | Out-Null }
    catch {
        if ($_.Exception.Message -notlike $pattern) { throw }
        Write-Output "Blocked: $pattern"
        return
    }
    throw "Expected rejection: $pattern"
}
Assert-PetState $old $old 1
$sentinel = Join-Path $root 'settings-protected.ini'
if (Test-Path $sentinel) {throw 'Choose a clean fixture'}
Set-Content $sentinel 'test preferences only'
$hash=(Get-FileHash $sentinel).Hash
$exe=& $installer -InstallRoot $root
Assert-PetState $new $new 2
Assert-Rejected {& $manage -InstallRoot $root -Action DisableStartup -ExpectedVersion $old} 'Active version changed*'
& $manage -InstallRoot $root -Action DisableStartup -ExpectedVersion $new | Out-Null
Assert-PetState $new '' 2
& $manage -InstallRoot $root -Action EnableStartup -ExpectedVersion $new | Out-Null
Assert-PetState $new $new 2
$proc=Start-Process -FilePath $exe -ArgumentList @('--demo-quota','--preferences','fixture.ini') -WorkingDirectory $root -PassThru -WindowStyle Hidden
try {
    Start-Sleep -Seconds 2
    if ($proc.HasExited) { throw 'Test pet exited prematurely' }
    Assert-Rejected {& $manage -InstallRoot $root -Action Rollback} 'Exit the installed pet*'
    Assert-Rejected {& $manage -InstallRoot $root -Action Uninstall -All -ConfirmRemoval} 'Exit the installed pet*'
} finally {
    if (!$proc.HasExited) {
        $null=$proc.CloseMainWindow()
        if (!$proc.WaitForExit(8000)) {throw 'Test pet did not exit'}
    }
}
Assert-Rejected {& $manage -InstallRoot $root -Action Uninstall -All} 'Confirm with*'
Assert-Rejected {& $manage -InstallRoot $root -Action Activate -Version '..\bad'} 'Version not installed*'
$extra=Join-Path $root "$old/foreign-test.txt"
Set-Content $extra 'do not uninstall with unrelated files'
Assert-Rejected {& $manage -InstallRoot $root -Action Rollback} 'Unknown or modified file*'
Assert-Rejected {& $manage -InstallRoot $root -Action Uninstall -Version $old -ConfirmRemoval} 'Unknown or modified file*'
Move-Item -LiteralPath $extra -Destination $root
Assert-PetState $new $new 2
& $manage -InstallRoot $root -Action Rollback | Out-Null
Assert-PetState $old $old 2
$sc=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $root 'AntigravityPet.lnk'))
$report=Join-Path $root 'rollback-self-test.json'
$p=Start-Process -FilePath $sc.TargetPath -ArgumentList @('--self-test-report','rollback-self-test.json') -WorkingDirectory $root -PassThru -WindowStyle Hidden
if (!$p.WaitForExit(60000) -or $p.ExitCode -ne 0 -or (Get-Content $report -Raw|ConvertFrom-Json).version -ne $old) {throw 'Rollback self-test failed'}
Write-Output 'Old EXE self-test passed'
Assert-Rejected {& $manage -InstallRoot $root -Action Rollback} 'No matching earlier*'
& $manage -InstallRoot $root -Action Activate -Version $new | Out-Null
Assert-PetState $new $new 2
& $manage -InstallRoot $root -Action Uninstall -Version $new -ConfirmRemoval | Out-Null
Assert-PetState $old $old 1
& $manage -InstallRoot $root -Action Uninstall -All -ConfirmRemoval | Out-Null
Assert-PetState '' '' 0
if ((Get-FileHash $sentinel).Hash -ne $hash -or !(Test-Path "$root/foreign-test.txt")) {throw 'Unrelated file changed'}
Write-Output 'PASS: data retained, no managed links left'

