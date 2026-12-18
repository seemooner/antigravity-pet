[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $RunRoot,
    [string] $Candidate,
    [string] $Package,
    [switch] $DemoQuota,
    [switch] $Resume,
    [ValidateRange(1, 30)] [int] $Days = 7,
    [string] $PythonPath = (Join-Path $PSScriptRoot '../.venv/Scripts/python.exe')
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $RunRoot).Path
$configPath = Join-Path $root 'trial.json'
$now = [DateTimeOffset]::UtcNow
function Add-Row($file, $record) {
    $line = $record | ConvertTo-Json -Depth 5 -Compress
    Add-Content -LiteralPath (Join-Path $root $file) -Value $line -Encoding utf8
}

$cumulative = Test-Path (Join-Path $root 'cumulative.enabled')
$report = Join-Path $root 'final-summary.json'
function Stop-TrialSchedule {
    $name = (Get-Content (Join-Path $root 'cumulative.enabled') -Raw).Trim()
    if ($name -match '^AntigravityPet-(?:V073|V090RC1)-Trial-[0-9]{8}$') {
        Disable-ScheduledTask -TaskName "$name-Resume" | Out-Null
        Disable-ScheduledTask -TaskName $name | Out-Null
    }
}
if ($cumulative -and (Test-Path $report)) {
    if (!$Resume) { Stop-TrialSchedule }
    return
}
if ($Resume) {
    if (!$cumulative -or !$Package) { throw 'Missing cumulative trial or package' }
    $saved = Get-Content $configPath -Raw | ConvertFrom-Json
    $Candidate = $saved.exe
    $existing = Get-Process -Id $saved.pid -ErrorAction SilentlyContinue
    if ($existing -and $existing.Path -eq $Candidate -and
        $existing.StartTime.ToUniversalTime().Ticks -eq $saved.process_start_ticks) { return }
}
if ($Candidate) {
    $exe = (Resolve-Path -LiteralPath $Candidate).Path
    if ($Package) {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $archiveHash = (Get-FileHash -LiteralPath $Package).Hash
        $zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Package).Path)
        try {
            $reader = [IO.StreamReader]::new($zip.GetEntry('SHA256.json').Open())
            try { $files = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
            $base = Split-Path $exe
            foreach ($file in $files) {
                if ((Get-FileHash -LiteralPath (Join-Path $base $file.file)).Hash -ne $file.sha256) {
                    throw "Installed payload differs from archive: $($file.file)"
                }
            }
            $build = Get-Content -LiteralPath (Join-Path $base 'build.json') -Raw | ConvertFrom-Json
            if ($exe -ne (Join-Path $base 'AntigravityPet.exe') -or
                'AntigravityPet.exe' -notin $files.file -or 'build.json' -notin $files.file) {
                throw 'Missing candidate identity.'
            }
        } finally { $zip.Dispose() }
    }
    if (Test-Path -LiteralPath $configPath) {
        $previous = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
        if ($previous.package_sha256 -ne $archiveHash -or [bool]$previous.demo -ne [bool]$DemoQuota) {
            throw 'Package or quota mode differs from baseline.'
        }
        $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
        if ($exe -ne $config.exe -or (Get-FileHash -LiteralPath $exe).Hash -ne $config.exe_sha256) {
            throw 'The executable differs from the trial baseline.'
        }
        if (!$cumulative -and $now -ge [DateTimeOffset]::Parse($config.ends_at)) { throw 'The trial window has ended.' }
        $active = Get-Process -Id $config.pid -ErrorAction SilentlyContinue
        if ($active -and $active.Path -eq $exe -and
            $active.StartTime.ToUniversalTime().Ticks -eq $config.process_start_ticks) {
            throw 'The trial candidate is already running.'
        }
    } else {
        $config = [pscustomobject]@{
            started_at = $now.ToString('o')
            ends_at = $now.AddDays($Days).ToString('o')
            exe = $exe
            exe_sha256 = (Get-FileHash -LiteralPath $exe).Hash
            trace = ''
            pid = 0
            process_start_ticks = 0
        }
    }
    if ($Package) {
        $config | Add-Member -Force NoteProperty package_sha256 $archiveHash
        $config | Add-Member -Force NoteProperty version $build.version
        $config | Add-Member -Force NoteProperty demo ([bool]$DemoQuota)
    }
    $now = [DateTimeOffset]::UtcNow
    $trace = Join-Path $root ('window-' + $now.ToString('yyyyMMdd-HHmmss-fff') + '.jsonl')
    $prefs = Join-Path $root 'settings.ini'
    $history = Join-Path $root 'quota-history.json'
    $arguments = @('--trace', ('"' + $trace + '"'), '--preferences', ('"' + $prefs + '"'),
                   '--quota-history', ('"' + $history + '"'))
    if ($Package) { $arguments[0] = '--diagnostics' }
    if ($DemoQuota) { $arguments += '--demo-quota' }
    $app = Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $root -PassThru
    $config.pid = $app.Id
    $config.trace = $trace
    $config.process_start_ticks = $app.StartTime.ToUniversalTime().Ticks
    $temp = Join-Path $root ('.trial-' + [guid]::NewGuid().ToString('N'))
    $config | ConvertTo-Json | Set-Content -LiteralPath $temp -Encoding utf8
    if (Test-Path -LiteralPath $configPath) {
        [IO.File]::Replace($temp, $configPath, ($temp + ".bak"))
    } else {
        [IO.File]::Move($temp, $configPath)
    }
    Add-Row 'starts.jsonl' ([ordered]@{ utc = $now.ToString('o'); pid = $app.Id; trace = Split-Path $trace -Leaf
        version = $config.version; package_sha256 = $config.package_sha256 })
    if ($Package) {
        # Hold the original process handle even if a PID is later reused.
        $app.WaitForExit()
        Add-Row 'exits.jsonl' ([ordered]@{ utc = [DateTimeOffset]::UtcNow.ToString('o')
            pid = $app.Id; trace = Split-Path $trace -Leaf; code = $app.ExitCode })
        return
    }
}

$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
# Record liveness before any slow Windows event log query.
if ($cumulative -or $now -lt [DateTimeOffset]::Parse($config.ends_at)) {
    $app = Get-Process -Id $config.pid -ErrorAction SilentlyContinue
    $alive = $app -and $app.Path -eq $config.exe -and
        $app.StartTime.ToUniversalTime().Ticks -eq $config.process_start_ticks
    $event = [ordered]@{
        utc = $now.ToString('o')
        pid = $config.pid
        alive = [bool]$alive
    }
    if ($alive) {
        $event['working_set_bytes'] = $app.WorkingSet64
        $event['private_bytes'] = $app.PrivateMemorySize64
        $event['cpu_seconds'] = $app.TotalProcessorTime.TotalSeconds
        $event['handles'] = $app.HandleCount
        $event['responding'] = $app.Responding
        $event['has_main_window'] = $app.MainWindowHandle -ne [IntPtr]::Zero
    }
    Add-Row 'samples.jsonl' $event
}
if ($config.package_sha256) {
    $cursor = Join-Path $root 'events-since.txt'
    $since = if (Test-Path $cursor) { Get-Content $cursor -Raw } else { $config.started_at }
    $until = [DateTimeOffset]::Parse($config.ends_at)
    if ($cumulative -or $now -lt $until) { $until = $now }
    $from = [DateTimeOffset]::Parse($since)
    if ($until -gt $from) {
        try {
            $query = [System.Diagnostics.Eventing.Reader.EventLogQuery]::new(
                'System', [System.Diagnostics.Eventing.Reader.PathType]::LogName, '*')
            $query.ReverseDirection = $true
            $reader = [System.Diagnostics.Eventing.Reader.EventLogReader]::new($query)
            try {
                while ($null -ne ($entry = $reader.ReadEvent())) {
                    try {
                        $stamp = $entry.TimeCreated.ToUniversalTime()
                        if ($stamp -le $from.UtcDateTime) { break }
                        if ($stamp -gt $until.UtcDateTime -or $entry.Id -notin 1,42,107,506,507,1074,6005,6006,6008,7001,7002) { continue }
                        if ($entry.ProviderName -in 'Microsoft-Windows-Kernel-Power','Microsoft-Windows-Power-Troubleshooter','User32','EventLog','Microsoft-Windows-Winlogon') {
                            Add-Row 'system.jsonl' ([ordered]@{ utc=$stamp.ToString('o')
                                provider=$entry.ProviderName; id=$entry.Id; record=$entry.RecordId })
                        }
                    } finally { $entry.Dispose() }
                }
            } finally { $reader.Dispose() }
            Set-Content $cursor $until.ToString('o')
        } catch {
            Add-Row 'system.jsonl' @{utc=$now.ToString('o'); event='query_failed'}
        }
    }
}
if ($cumulative) {
    $seconds = & $PythonPath (Join-Path $PSScriptRoot 'trial_clock.py') $root
    if ($LASTEXITCODE -or !$seconds) { throw 'Trial clock failed' }
    $progress = Get-Content (Join-Path $root 'progress.json') -Raw | ConvertFrom-Json
    if ($progress.remaining_seconds -gt 0) { return }
}
if ($cumulative -or $now -ge [DateTimeOffset]::Parse($config.ends_at)) {
    $report = Join-Path $root 'final-summary.json'
    if (-not (Test-Path -LiteralPath $report)) {
        $python = (Resolve-Path -LiteralPath $PythonPath).Path
        $summary = & $python (Join-Path $PSScriptRoot 'summarize_v05_trial.py') $root
        if ($LASTEXITCODE) { throw 'Failed to summarize the completed trial.' }
        $temp = Join-Path $root ('.summary-' + [guid]::NewGuid().ToString('N'))
        $summary | Set-Content -LiteralPath $temp -Encoding utf8
        [IO.File]::Move($temp, $report)
        if ($cumulative) { Stop-TrialSchedule }
    }
    return
}
