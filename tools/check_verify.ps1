param([Parameter(Mandatory)][string]$Output)
$ErrorActionPreference='Stop'
if(Test-Path -LiteralPath $Output){throw 'Choose an unused directory'}
$root=(New-Item -ItemType Directory -Path $Output).FullName
$app=(New-Item -ItemType Directory -Path "$root/AntigravityPet").FullName
$null=New-Item -ItemType Directory -Path "$app/assets"
$verify=Join-Path $PSScriptRoot '../packaging/Verify.ps1'
function Assert-Rejection($reason) {
    try { & $verify -PackageRoot $root | Out-Null }
    catch {
        if ($_.Exception.Message -notlike $reason) {throw}
        Write-Output "Rejected $reason"
        return
    }
    throw "Expected rejection $reason"
}
Set-Content "$root/VERSION.txt" '1.0.1-local' -Encoding ascii
Set-Content "$app/build.json" '{"version":"1.0.1-local"}' -Encoding ascii
foreach ($item in 'Manage.ps1','AntigravityPet.exe','assets/index.json','assets/frames.bin','assets/pose-transitions.json') {
    Set-Content "$app/$item" 'fixture' -Encoding ascii
}
Copy-Item "$app/Manage.ps1" "$root/Manage.ps1"
$manifest=@(Get-ChildItem -LiteralPath $app -File -Recurse | ForEach-Object {
    @{file=$_.FullName.Substring($app.Length+1).Replace('\','/');sha256=(Get-FileHash -LiteralPath $_.FullName).Hash}
})
function Write-Inventory($list) { $list | ConvertTo-Json | Set-Content "$root/SHA256.json" -Encoding utf8 }
Write-Inventory $manifest
$ok=& $verify -PackageRoot $root
if ($ok.verified_files -ne 6) { throw 'Unexpected count' }
Write-Inventory ($manifest+@($manifest[0]))
Assert-Rejection 'Invalid manifest entry*'
Write-Inventory ($manifest+@(@{file='../outside';sha256=$manifest[0].sha256}))
Assert-Rejection 'Invalid manifest entry*'
Write-Inventory $manifest
Set-Content "$root/VERSION.txt" '1.0.0-local' -Encoding ascii
Assert-Rejection 'Build version mismatch*'
Set-Content "$root/VERSION.txt" '1.0.1-local' -Encoding ascii
Set-Content "$root/Manage.ps1" 'modified'
Assert-Rejection 'Manager mismatch*'
Copy-Item "$app/Manage.ps1" "$root/Manage.ps1" -Force
Set-Content "$app/extra" 'unexpected'
Assert-Rejection 'Unexpected file*'
Move-Item -LiteralPath "$app/extra" -Destination $root
Move-Item -LiteralPath "$app/assets/frames.bin" -Destination $root
Assert-Rejection 'Missing file*'
Set-Content "$app/assets/frames.bin" 'changed'
Assert-Rejection 'Hash mismatch*'
Write-Output 'PASS: valid inventory and seven rejection cases'
