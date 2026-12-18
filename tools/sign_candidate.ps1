[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Thumbprint,
    [Parameter(Mandatory)][uri]$TimestampUrl,
    [string]$PackageRoot,
    [switch]$CheckOnly
)
$ErrorActionPreference='Stop'
if ($Thumbprint -notmatch '^[0-9a-f]{40}$') { throw 'Invalid certificate thumbprint' }
if (!$TimestampUrl.IsAbsoluteUri -or $TimestampUrl.Scheme -ne 'https' -or $TimestampUrl.UserInfo) { throw 'Use a trusted HTTPS RFC3161 timestamp URL' }
$tool=Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
    Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1
if (!$tool -or (Get-AuthenticodeSignature $tool.FullName).Status -ne 'Valid') { throw 'Trusted Windows SDK SignTool required' }
$cert=Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert | Where-Object {
    $_.Thumbprint -eq $Thumbprint -and $_.HasPrivateKey -and $_.NotBefore -le (Get-Date) -and $_.NotAfter -gt (Get-Date)
}
if (!$cert -or !$cert.Verify()) { throw 'Valid trusted signing certificate with private key required' }
if ($CheckOnly) { return }
if (!$PackageRoot -or (Test-Path "$PackageRoot/SHA256.json")) { throw 'Use a fresh unsigned staging directory' }
$root=(Resolve-Path -LiteralPath $PackageRoot).Path
$files=@('AntigravityPet/AntigravityPet.exe','Install.ps1','Menu.ps1','Verify.ps1','Manage.ps1')
$copy="$root/AntigravityPet/Manage.ps1"
if ((Get-FileHash $copy).Hash -ne (Get-FileHash "$root/Manage.ps1").Hash) { throw 'Manager mismatch' }
foreach ($file in $files) {
    if ((Get-AuthenticodeSignature -LiteralPath "$root/$file").Status -ne 'NotSigned') { throw "Unexpected initial signature: $file" }
}
foreach ($file in $files) {
    & $tool.FullName sign /sha1 $Thumbprint /fd SHA256 /tr $TimestampUrl.AbsoluteUri /td SHA256 "$root/$file"
    if ($LASTEXITCODE) { throw "Signing failed: $file" }
}
Copy-Item -LiteralPath "$root/Manage.ps1" -Destination $copy -Force
foreach ($file in ($files + 'AntigravityPet/Manage.ps1')) {
    & $tool.FullName verify /pa /tw "$root/$file"
    if ($LASTEXITCODE) { throw "Signature verification failed: $file" }
    $sig=Get-AuthenticodeSignature -LiteralPath "$root/$file"
    if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignerCertificate.Thumbprint -ne $Thumbprint) { throw "Unexpected signer or timestamp: $file" }
}
