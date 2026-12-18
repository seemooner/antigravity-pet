[CmdletBinding()]
param(
    [string] $PackageRoot = $PSScriptRoot,
    [switch] $AdoptExisting,
    [string] $InstallRoot = (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AntigravityPet/versions')
)

$ErrorActionPreference = 'Stop'
$root = [System.IO.Path]::GetFullPath($InstallRoot)
$source = Join-Path $PackageRoot 'AntigravityPet'
$version = (Get-Content -LiteralPath (Join-Path $PackageRoot 'VERSION.txt') -Raw).Trim()
if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+-local$') { throw 'Invalid package version.' }

New-Item -ItemType Directory -Path $root -Force | Out-Null
$root = (Resolve-Path -LiteralPath $root).Path
$target = Join-Path $root $version
$manager = Join-Path $PSScriptRoot 'Manage.ps1'
if (!(Test-Path -LiteralPath $manager)) { throw 'Missing Manage.ps1' }
if (Test-Path -LiteralPath $target) {
    if (!$AdoptExisting -or (Test-Path -LiteralPath "$target/.pet-files.json")) { throw "Version already exists: $target" }
} elseif ($AdoptExisting) { throw 'No installation to adopt' }
foreach ($proc in Get-Process AntigravityPet -ErrorAction SilentlyContinue) {
    if ($proc.Path -and $proc.Path.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) {
        throw 'Exit the installed pet before upgrading.'
    }
}
& "$PSScriptRoot/Verify.ps1" -PackageRoot $PackageRoot | Out-Null
$stage = Join-Path $root ('.install-' + [guid]::NewGuid().ToString('N'))
$source = (Resolve-Path -LiteralPath $source).Path
if ($stage.StartsWith($source + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Choose an installation root outside the distributable payload.'
}

if ($AdoptExisting) {
    $stage = $target
    if ((Get-Item -LiteralPath $stage).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected version' }
} else {
    Copy-Item -LiteralPath $source -Destination $stage -Recurse
}
$stage = (Resolve-Path -LiteralPath $stage).Path
$stagePrefix = $stage + [IO.Path]::DirectorySeparatorChar
$manifest = Get-Content -LiteralPath (Join-Path $PackageRoot 'SHA256.json') -Raw | ConvertFrom-Json
foreach ($entry in $manifest) {
    $file = [IO.Path]::GetFullPath((Join-Path $stage $entry.file))
    if (-not $file.StartsWith($stagePrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Manifest entry is outside the staging directory.'
    }
    if ((Get-FileHash -LiteralPath $file).Hash -ne $entry.sha256) {
        throw "Package verification failed: $($entry.file)"
    }
}
$prefix = $root.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not $stage.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -or
    -not $target.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The staging and destination directories must stay inside the install root.'
}
if ('AntigravityPet.exe' -notin $manifest.file -or 'build.json' -notin $manifest.file -or
    (Get-Content -LiteralPath "$stage/build.json" -Raw -Encoding UTF8 | ConvertFrom-Json).version -ne $version) {
    throw 'Invalid product manifest'
}
Copy-Item -LiteralPath (Join-Path $PackageRoot 'SHA256.json') -Destination (Join-Path $stage '.pet-files.json')
if (!$AdoptExisting) { [IO.Directory]::Move($stage, $target) }
& $manager -InstallRoot $root -Action Activate -Version $version | Out-Null
Write-Output (Join-Path $target 'AntigravityPet.exe')
