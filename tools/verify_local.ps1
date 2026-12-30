param([switch]$IncludeNative, [string]$Python)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
if (!$Python) {
    $Python = Join-Path $repo '.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $Python)) {
        $common = & git -C $repo rev-parse --path-format=absolute --git-common-dir
        if ($LASTEXITCODE -ne 0) { throw 'Specify -Python for this checkout' }
        $Python = Join-Path (Split-Path $common -Parent) '.venv\Scripts\python.exe'
    }
}
$Python = (Resolve-Path -LiteralPath $Python).Path
$passed = @()
$skipped = @()
if (!$IncludeNative) { $skipped = @('playback', 'wardrobe') }
$old = @{}
foreach ($name in 'QT_QPA_PLATFORM','QT_SCALE_FACTOR','PYTHONDONTWRITEBYTECODE','LOCALAPPDATA','APPDATA','TEMP','TMP','PET_VERIFY_ROOT') {
    $old[$name] = [Environment]::GetEnvironmentVariable($name)
}
$work = Join-Path $repo ('out\verify-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
Push-Location $repo
try {
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PET_VERIFY_ROOT = $work
    $env:LOCALAPPDATA = $env:APPDATA = $env:TEMP = $env:TMP = $work
    $env:QT_QPA_PLATFORM = 'offscreen'
    foreach ($scale in 'all','1.0','1.25','1.5','2.0') {
        $env:QT_SCALE_FACTOR = '1.0'
        $pattern = 'test*.py'
        if ($scale -ne 'all') {
            $env:QT_SCALE_FACTOR = $scale
            $pattern = 'test_phase2_rendering.py'
        }
        $log = Join-Path $work "$scale.log"
        $ErrorActionPreference = 'Continue'
        & $Python -m unittest discover -s tests -p $pattern 2>&1 | ForEach-Object { $_.ToString() } | Tee-Object -FilePath $log
        $code = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        $result = Get-Content -LiteralPath $log -Raw
        if ($code -ne 0 -or $result -notmatch 'Ran [1-9]\d* tests?' -or $result -notmatch '(?m)^OK\b') {
            throw "unittest $scale failed ($code)"
        }
        $passed += "unittest $scale"
    }
    foreach ($test in 'test_phase1_packaging','test_legacy_runtime_cleanup') {
        $log = Join-Path $work "$test.log"
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "tests\$test.ps1" | Tee-Object -FilePath $log
        if ($LASTEXITCODE -ne 0 -or !(Select-String -LiteralPath $log -Pattern '^PASS:')) {
            throw "$test failed"
        }
        $passed += $test
    }
    if ($IncludeNative) {
        $expectedVersion = (& $Python -c "import diagnostics; print(diagnostics.VERSION)").Trim()
        if ($LASTEXITCODE -ne 0 -or !$expectedVersion) { throw 'Failed to read expected VERSION' }
        $expectedCostumes = 'carbon,original,rainbow,soda,volt'
        $env:QT_QPA_PLATFORM = 'windows'
        $env:QT_SCALE_FACTOR = $null
        foreach ($check in 'playback','wardrobe') {
            $dir = (New-Item -ItemType Directory -Path (Join-Path $work $check)).FullName
            $report = Join-Path $dir 'report.json'
            & $Python pet_v01.py out/v184-final/package/AntigravityPet/assets --demo-quota "--$check-report" $report --preferences "$dir\prefs.ini" --diagnostics "$dir\diagnostics.jsonl" --quota-history "$dir\quota.json"
            if ($LASTEXITCODE -ne 0) {
                $failJson = [IO.Path]::ChangeExtension($report, '.failure.json')
                if (Test-Path -LiteralPath $failJson) {
                    Write-Output "Failure detail ($check): $(Get-Content -LiteralPath $failJson -Raw)"
                }
                throw "$check failed ($LASTEXITCODE)"
            }
            $data = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($data.backend -ne 'windows' -or $data.version -ne $expectedVersion) {
                throw "Invalid $check report (backend=$($data.backend), version=$($data.version), expected=$expectedVersion)"
            }
            if ($check -eq 'playback' -and !$data.screens) { throw 'Missing screens' }
            if ($check -eq 'wardrobe') {
                $got = (@($data.rows.costume | Sort-Object -Unique) -join ',')
                if ($got -ne $expectedCostumes) {
                    throw "Incomplete wardrobe report (got=$got, expected=$expectedCostumes)"
                }
            }
            $passed += $check
        }
    }
} catch {
    Write-Output "Verification failed: $($_.Exception.Message)"
    Get-ChildItem -LiteralPath $work -Filter '*.log' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1 | ForEach-Object {
        Write-Output "--- Tail of $($_.Name) ---"
        Get-Content -LiteralPath $_.FullName -Tail 20
    }
    throw
} finally {
    Pop-Location
    foreach ($name in $old.Keys) { [Environment]::SetEnvironmentVariable($name, $old[$name]) }
    Write-Output "Passed: $($passed -join ', ')"
    Write-Output "Skipped: $($skipped -join ', ')"
    Remove-Item -LiteralPath $work -Recurse -Force
}
