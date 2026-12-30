[CmdletBinding()]
param(
    [string] $PackageRoot = $PSScriptRoot,
    [switch] $AdoptExisting,
    [string] $InstallRoot = (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AntigravityPet/versions')
)

$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath($InstallRoot)
$source = (Resolve-Path -LiteralPath (Join-Path $PackageRoot 'AntigravityPet')).Path
$prefix = $source.TrimEnd('\') + '\'
if ($root -eq $source -or $root.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Choose an installation root outside the distributable payload.'
}
$version = (Get-Content -LiteralPath (Join-Path $PackageRoot 'VERSION.txt') -Raw).Trim()
if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+-local$') { throw 'Invalid package version.' }
$manager = Join-Path $PSScriptRoot 'Manage.ps1'
$verify = Join-Path $PSScriptRoot 'Verify.ps1'
if (!(Test-Path -LiteralPath $manager -PathType Leaf)) { throw 'Missing Manage.ps1' }
$inventory = Get-Content -LiteralPath (Join-Path $PackageRoot 'SHA256.json') -Raw -Encoding UTF8
$mutex = New-Object Threading.Mutex($false, 'Local\AntigravityPet-InstallControl')
$stage = $null
$stageOwned = $false
$promoted = $false
$receiptCreated = $false
try {
    try { $locked = $mutex.WaitOne(5000) } catch [Threading.AbandonedMutexException] { $locked = $true }
    if (!$locked) { throw 'Installation manager busy.' }

    $target = Join-Path $root $version
    $receipt = Join-Path $target '.pet-files.json'
    if (Test-Path -LiteralPath $target) {
        if (!$AdoptExisting -or (Test-Path -LiteralPath $receipt)) { throw "Version already exists: $target" }
    } elseif ($AdoptExisting) { throw 'No installation to adopt' }
    $verified = & $verify -PackageRoot $PackageRoot -InventoryJson $inventory
    if ($verified.version -ne $version) { throw 'Package version changed.' }

    New-Item -ItemType Directory -Path $root -Force | Out-Null
    $root = (Resolve-Path -LiteralPath $root).Path
    if ((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Redirected install root'
    }

    if ($AdoptExisting) {
        $payload = $target
    } else {
        $stagePath = Join-Path $root ('.install-' + [guid]::NewGuid().ToString('N'))
        $stage = (New-Item -ItemType Directory -Path $stagePath).FullName
        $stageOwned = $true
        Get-ChildItem -LiteralPath $source -Force | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination $stage -Recurse
        }
        $payload = $stage
        $receipt = Join-Path $stage '.pet-files.json'
    }
    $verified = & $verify -PackageRoot $PackageRoot -PayloadRoot $payload -InventoryJson $inventory
    if ($verified.version -ne $version) { throw 'Package version changed.' }
    $stream = [IO.File]::Open($receipt, [IO.FileMode]::CreateNew)
    $receiptCreated = $true
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($inventory)
        $stream.Write($bytes, 0, $bytes.Length)
    } finally { $stream.Dispose() }

    if (!$AdoptExisting) {
        [IO.Directory]::Move($stage, $target)
        $stageOwned = $false
        $promoted = $true
    }
    & $manager -InstallRoot $root -Action Activate -Version $version | Out-Null
    Write-Output (Join-Path $target 'AntigravityPet.exe')
} catch {
    $failure = $_
    if (!$failure.Exception.Data['PetActivationRollbackFailed']) {
        try {
            if ($promoted) {
                [IO.Directory]::Move($target, $stage)
                $stageOwned = $true
            }
            if ($AdoptExisting -and $receiptCreated) { [IO.File]::Delete($receipt) }
        } catch { Write-Warning "Install rollback could not finish: $_" }
    }
    throw $failure
} finally {
    try {
        if ($stageOwned -and (Test-Path -LiteralPath $stage)) {
            $item = Get-Item -LiteralPath $stage -Force
            if ($item.Parent.FullName.TrimEnd('\') -eq $root.TrimEnd('\') -and
                !($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                Remove-Item -LiteralPath $item.FullName -Recurse -Force
            }
        }
    } finally {
        if ($locked) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}
