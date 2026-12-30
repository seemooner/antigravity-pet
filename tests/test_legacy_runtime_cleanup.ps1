$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$script = Join-Path $repo 'packaging\CleanupLegacyRuntime.ps1'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('pet-legacy-cleanup-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null

function Assert-Throws($pattern, [scriptblock]$op) {
    try { & $op | Out-Null } catch {
        if ($_.Exception.Message -notlike $pattern) { throw }
        return
    }
    throw "Expected error matching: $pattern"
}

try {
    # 1. Refuses Python 3.12 installation
    $py312 = Join-Path $tmp 'old312'
    New-Item -ItemType Directory -Path "$py312\_internal" -Force | Out-Null
    Set-Content -LiteralPath "$py312\AntigravityPet.exe" -Value 'exe'
    @{ version = '2.0.1'; python = '3.12.9' } | ConvertTo-Json | Set-Content -LiteralPath "$py312\build.json" -Encoding UTF8
    Assert-Throws '*still on Python*' { & $script -InstallDir $py312 }

    # 2. Upgraded 2.0.2 (Python 3.13) directory with modified file + new runtime + user data
    $app = Join-Path $tmp 'app202'
    New-Item -ItemType Directory -Path "$app\_internal\lz4\block" -Force | Out-Null
    Set-Content -LiteralPath "$app\AntigravityPet.exe" -Value 'new-exe'
    Set-Content -LiteralPath "$app\_internal\python313.dll" -Value 'py313-runtime'
    Set-Content -LiteralPath "$app\custom-note.txt" -Value 'keep-me'
    @{ version = '2.0.2'; python = '3.13.3' } | ConvertTo-Json | Set-Content -LiteralPath "$app\build.json" -Encoding UTF8

    # Place a modified file at a legacy path: must be skipped, never deleted
    Set-Content -LiteralPath "$app\_internal\python312.dll" -Value 'modified-user-copy'
    $dry = & $script -InstallDir $app
    if ($dry.mode -ne 'dry-run' -or $dry.matched.Count -ne 0 -or $dry.skipped_modified -notcontains '_internal\python312.dll') {
        throw 'Dry-run did not classify modified legacy file correctly.'
    }
    $applied = & $script -InstallDir $app -Apply
    if ($applied.removed.Count -ne 0 -or -not (Test-Path -LiteralPath "$app\_internal\python312.dll")) {
        throw 'Modified file was unexpectedly deleted.'
    }

    # 3. Verify exact-hash removal using an inline copy of the script with fixture hashes
    $fixtureBytes = [Text.Encoding]::UTF8.GetBytes('fixture-legacy-python312-dll')
    [IO.File]::WriteAllBytes("$app\_internal\python312.dll", $fixtureBytes)
    $fixtureHash = (Get-FileHash -LiteralPath "$app\_internal\python312.dll" -Algorithm SHA256).Hash
    $patched = Join-Path $tmp 'CleanupLegacyRuntime-fixture.ps1'
    (Get-Content -LiteralPath $script -Raw -Encoding UTF8).Replace(
        '21700F0BAD5769A1B61EA408DC0A140FFD0A356A774C6EB0CC70E574B929D2E2', $fixtureHash
    ) | Set-Content -LiteralPath $patched -Encoding UTF8

    $dryMatch = & $patched -InstallDir $app
    if ($dryMatch.matched -notcontains '_internal\python312.dll' -or $dryMatch.removed.Count -ne 0 -or
        -not (Test-Path -LiteralPath "$app\_internal\python312.dll")) {
        throw 'Dry-run modified files on disk.'
    }
    $applyMatch = & $patched -InstallDir $app -Apply
    if ($applyMatch.removed -notcontains '_internal\python312.dll' -or
        (Test-Path -LiteralPath "$app\_internal\python312.dll")) {
        throw 'Apply did not remove exact-hash legacy file.'
    }
    if (-not (Test-Path -LiteralPath "$app\_internal\python313.dll") -or
        -not (Test-Path -LiteralPath "$app\AntigravityPet.exe") -or
        -not (Test-Path -LiteralPath "$app\custom-note.txt")) {
        throw 'Apply touched protected files.'
    }

    # 4. Refuses junction/reparse-point install root
    $junction = Join-Path $tmp 'link-root'
    cmd /c mklink /J "`"$junction`"" "`"$app`"" | Out-Null
    Assert-Throws '*redirected*' { & $script -InstallDir $junction }

    # 5. Skips redirected _internal junction inside install root
    $outside = Join-Path $tmp 'outside'
    New-Item -ItemType Directory -Path $outside | Out-Null
    [IO.File]::WriteAllBytes("$outside\python312.dll", $fixtureBytes)
    $appJunc = Join-Path $tmp 'app-junc'
    New-Item -ItemType Directory -Path $appJunc | Out-Null
    Set-Content -LiteralPath "$appJunc\AntigravityPet.exe" -Value 'new-exe'
    @{ version = '2.0.2'; python = '3.13.3' } | ConvertTo-Json | Set-Content -LiteralPath "$appJunc\build.json" -Encoding UTF8
    cmd /c mklink /J "`"$appJunc\_internal`"" "`"$outside`"" | Out-Null
    $juncRes = & $patched -InstallDir $appJunc -Apply
    if ($juncRes.skipped_redirected -notcontains '_internal\python312.dll' -or
        -not (Test-Path -LiteralPath "$outside\python312.dll")) {
        throw 'Redirected _internal junction was not skipped.'
    }

    # 6. Verify Inno Setup script stays free of legacy runtime deletion code (Route A)
    $iss = Get-Content -LiteralPath (Join-Path $repo 'installer\AntigravityPet.iss') -Raw -Encoding UTF8
    if ($iss -match 'RemoveLegacyRuntime|GetFileAttributesW|CurStepChanged') {
        throw 'Route A requires AntigravityPet.iss to stay free of custom legacy runtime deletion code.'
    }
    if ($iss -notmatch 'uninsneveruninstall') {
        throw 'AntigravityPet.iss missing uninsneveruninstall guard on startup icon.'
    }

    Write-Output 'PASS: dry-run, exact-hash cleanup, modified/protected preservation, py312 guard, junction guards, clean Route A ISS'
} finally {
    if (Test-Path -LiteralPath $tmp) {
        Get-ChildItem -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue | Where-Object {
            $_.Attributes -band [IO.FileAttributes]::ReparsePoint
        } | ForEach-Object { cmd /c rmdir "`"$($_.FullName)`"" 2>$null | Out-Null }
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
