[CmdletBinding()]
param(
    [ValidateSet('Status','Activate','Rollback','EnableStartup','DisableStartup','Uninstall')]
    [string] $Action = 'Status',
    [string] $InstallRoot = (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AntigravityPet/versions'),
    [string] $Version,
    [string] $ExpectedVersion,
    [switch] $All,
    [switch] $ConfirmRemoval
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $InstallRoot).Path.TrimEnd('\')
$default = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AntigravityPet\versions'
$standard = $root -eq $default
$pattern = '^[0-9]+\.[0-9]+\.[0-9]+-local$'
$link = Join-Path $root 'AntigravityPet.lnk'
# Nonstandard roots are isolated test/portable installations.
$startup = if ($standard) { Join-Path ([Environment]::GetFolderPath('Startup')) 'AntigravityPet.lnk' }
           else { Join-Path $root 'TestStartup.lnk' }
$shell = New-Object -ComObject WScript.Shell
function Assert-PlainPath($path) {
    if ((Get-Item -Force -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing redirected path: $path"
    }
}
function Get-PetExe($v) {
    if ($v -notmatch $pattern) { throw 'Invalid version' }
    Join-Path (Join-Path $root $v) 'AntigravityPet.exe'
}
function Get-LinkedVersion($path) {
    if (!(Test-Path -LiteralPath $path)) { return '' }
    Assert-PlainPath $path
    $shortcut = $shell.CreateShortcut($path)
    $target = $shortcut.TargetPath
    if (!$target -or $shortcut.Arguments) { throw "Unrecognized shortcut: $path" }
    $v = Split-Path (Split-Path $target) -Leaf
    if ($target -ne (Get-PetExe $v) -or !(Test-Path -LiteralPath "$root\$v\.pet-files.json")) {
        throw "Foreign shortcut: $path"
    }
    return $v
}
function Set-PetLink($path,$v) {
    if (!$v) {
        if (Get-LinkedVersion $path) { Remove-Item -LiteralPath $path }
        return
    }
    $exe = Get-PetExe $v
    $tmp = Join-Path (Split-Path $path) ('.AntigravityPet-' + [guid]::NewGuid().ToString('N') + '.lnk')
    $sc = $shell.CreateShortcut($tmp)
    $sc.TargetPath = $exe
    $sc.WorkingDirectory = Split-Path $exe
    $sc.Description = "Antigravity Pet $v"
    try {
        $sc.Save()
        if ((Get-LinkedVersion $tmp) -ne $v) { throw 'Shortcut verification failed.' }
        if (Test-Path -LiteralPath $path) {
            [IO.File]::Replace($tmp,$path,[NullString]::Value)
        } else { [IO.File]::Move($tmp,$path) }
    } finally {
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -ErrorAction SilentlyContinue }
    }
}
function Test-PetFiles($v) {
    $exe = Get-PetExe $v
    $dir = Split-Path $exe
    Assert-PlainPath $dir
    $receipt = Join-Path $dir '.pet-files.json'
    Assert-PlainPath $receipt
    $entries = Get-Content -LiteralPath $receipt -Raw -Encoding UTF8 | ConvertFrom-Json
    $known = @{}
    foreach ($item in $entries) {
        $file = [IO.Path]::GetFullPath((Join-Path $dir $item.file))
        if (!$file.StartsWith($dir+'\',[StringComparison]::OrdinalIgnoreCase) -or $known.ContainsKey($file)) {
            throw 'Invalid inventory path'
        }
        $known[$file] = $item.sha256
    }
    if (!$known.ContainsKey($exe) -or !$known.ContainsKey("$dir\build.json")) { throw 'Missing program inventory' }
    $queue = New-Object System.Collections.Queue
    $queue.Enqueue($dir)
    while ($queue.Count) {
        foreach ($f in Get-ChildItem -LiteralPath $queue.Dequeue() -Force) {
            if ($f.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected file: $($f.FullName)" }
            if ($f.PSIsContainer) { $queue.Enqueue($f.FullName); continue }
            if ($f.FullName -eq $receipt) { continue }
            if (!$known.ContainsKey($f.FullName) -or (Get-FileHash -LiteralPath $f.FullName).Hash -ne $known[$f.FullName]) {
                throw "Unknown or modified file: $($f.FullName)"
            }
            $known.Remove($f.FullName)
        }
    }
    if ($known.Count) { throw "Missing installation files: $v" }
    if ((Get-Content -LiteralPath "$dir\build.json" -Raw -Encoding UTF8 | ConvertFrom-Json).version -ne $v) { throw 'Version mismatch' }
}
function Set-ActiveVersion($v) {
    if ($v) { Test-PetFiles $v }
    try {
        Set-PetLink $link $v
        if ($auto) { Set-PetLink $startup $v }
    } catch {
        $failure = $_
        try {
            if ((Get-LinkedVersion $link) -ne $current) { Set-PetLink $link $current }
            if ($auto -and (Get-LinkedVersion $startup) -ne $auto) { Set-PetLink $startup $auto }
        } catch {
            $failure.Exception.Data['PetActivationRollbackFailed'] = $true
            Write-Warning "Shortcut rollback could not finish: $_"
        }
        throw $failure
    }
}
Assert-PlainPath $root
$mutex = New-Object Threading.Mutex($false, 'Local\AntigravityPet-InstallControl')
try {
    try { $locked=$mutex.WaitOne(5000) } catch [Threading.AbandonedMutexException] { $locked=$true }
    if (!$locked) { throw 'Installation manager busy.' }
    $current = Get-LinkedVersion $link
    $auto = Get-LinkedVersion $startup
    if ($ExpectedVersion -and $ExpectedVersion -ne $current) { throw 'Active version changed.' }
    $versions = @(Get-ChildItem -LiteralPath $root -Directory | Where-Object {
        $_.Name -match $pattern -and (Test-Path -LiteralPath (Join-Path $_.FullName '.pet-files.json'))
    } | Sort-Object {[version]($_.Name.Split('-')[0])} -Descending | Select-Object -ExpandProperty Name)
    if ($Action -in 'Activate','Rollback','Uninstall') {
        foreach ($proc in Get-Process AntigravityPet -ErrorAction SilentlyContinue) {
            if ($proc.Path -and $proc.Path.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) {
                throw 'Exit the installed pet before changing versions.'
            }
        }
    }
    switch ($Action) {
        'EnableStartup' {
            if (!$current -or !(Test-Path -LiteralPath (Get-PetExe $current))) { throw 'No active version' }
            Set-PetLink $startup $current
        }
        'DisableStartup' { Set-PetLink $startup '' }
        'Activate' {
            if ($Version -notin $versions) { throw 'Version not installed' }
            Set-ActiveVersion $Version
        }
        'Rollback' {
            if (!$current) { throw 'No active version' }
            $older = @($versions | Where-Object { [version]($_.Split('-')[0]) -lt [version]($current.Split('-')[0]) })
            if (!$Version) { $Version = $older | Select-Object -First 1 }
            if (!$Version -or $Version -notin $older) { throw 'No matching earlier version installed' }
            Set-ActiveVersion $Version
        }
        'Uninstall' {
            if ($All -and $Version) { throw 'Choose -All or -Version' }
            if (!$All -and !$Version) { $Version = $current }
            if (!$All -and $Version -notin $versions) { throw 'Version not installed' }
            $remove = @($versions | Where-Object { $All -or $_ -eq $Version })
            if (!$remove.Count) { throw 'No managed installations' }
            if (!$ConfirmRemoval) { throw "Confirm with -ConfirmRemoval to uninstall: $remove. Settings and history stay." }
            foreach ($v in $remove) { Test-PetFiles $v }
            $next = $versions | Where-Object { $_ -notin $remove } | Select-Object -First 1
            if ($current -in $remove) { Set-ActiveVersion $next }
            elseif ($auto -in $remove) { Set-PetLink $startup $current }
            foreach ($v in $remove) {
                $dir = Split-Path (Get-PetExe $v)
                if ($standard) {
                    Add-Type -AssemblyName Microsoft.VisualBasic
                    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($dir,'OnlyErrorDialogs','SendToRecycleBin','ThrowException')
                } else {
                    [IO.Directory]::Move($dir,(Join-Path $root ('.recovered-'+$v+'-'+[guid]::NewGuid().ToString('N'))))
                }
            }
        }
    }
    [pscustomobject]@{Active=Get-LinkedVersion $link; Startup=Get-LinkedVersion $startup
        Installed=@($versions | Where-Object {Test-Path -LiteralPath (Get-PetExe $_)})
        Isolated=(!$standard); Launcher=$link}
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
