[CmdletBinding()]
param([switch]$CheckOnly, [switch]$Rehearse)
$ErrorActionPreference='Stop'
$taskName='AntigravityPet-V073-to-V074-20261215'
$base=(Resolve-Path "$PSScriptRoot/..").Path
$oldBase=(Resolve-Path "$base/../antigravity-pet-v07/out/v073").Path
$trial="$oldBase/trial"
$oldExe="$oldBase/install/installed/0.7.3-local/AntigravityPet.exe"
$exe="$base/out/v074/install/installed/0.7.4-local/AntigravityPet.exe"
$run="$base/out/v074/targeted"
if ($Rehearse) { $run="$base/out/v074/rehearsal"; $trial="$run/mock-trial" }
$null=New-Item -ItemType Directory -Force -Path $run
$log="$run/events.jsonl"
$history="$run/quota-history.json"
$oldHash='1276D53558BA6A3116F6051C3DEEE6AF2CC5D507FC53ECA3A730200B5AB5A7E5'
function Read-Data($path) { Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json }
function Save-Status($phase,$detail) {
    $record=[ordered]@{time=(Get-Date).ToString('o');phase=$phase;detail=$detail}
    $record | ConvertTo-Json -Depth 6 | Set-Content "$run/status.json" -Encoding UTF8
    $record | ConvertTo-Json -Depth 6 -Compress | Add-Content "$run/checks.jsonl" -Encoding UTF8
    Write-Output $phase
}
function Test-Complete($progress,$summary) {
    return ($progress.target_seconds -eq 86400 -and $progress.active_seconds -ge 86400 -and
        $progress.remaining_seconds -eq 0 -and $summary.version -eq '0.7.3-local' -and
        $summary.package_sha256 -eq $oldHash -and $summary.target_seconds -eq 86400 -and
        $summary.active_seconds -eq $progress.active_seconds -and $summary.remaining_seconds -eq 0)
}
function Assert-Payload {
    $zip="$base/out/v074/AntigravityPet-0.7.4-local.zip"
    if ((Get-FileHash $zip).Hash -ne '260E74FBBC78D3F698A5D8D0BEB7DB992D32E9B09554EC769F561EBE2ECF1A8B') { throw 'Package hash mismatch' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $z=[IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $r=[IO.StreamReader]::new($z.GetEntry('SHA256.json').Open())
        try { $files=$r.ReadToEnd() | ConvertFrom-Json } finally { $r.Dispose() }
        if ('AntigravityPet.exe' -notin $files.file) { throw 'Missing executable' }
        foreach($file in $files) {
            if ((Get-FileHash -LiteralPath (Join-Path (Split-Path $exe) $file.file)).Hash -ne $file.sha256) {throw 'Installed payload changed'}
        }
    } finally { $z.Dispose() }
}
function Get-TrialProcess($record,$path) {
    $p=Get-Process -Id $record.pid -ErrorAction SilentlyContinue
    if ($p -and $p.Path -eq [IO.Path]::GetFullPath($path) -and $p.StartTime.ToUniversalTime().Ticks -eq $record.process_start_ticks) {return $p}
}
function Close-OldTrial {
    $cfg=Read-Data "$trial/trial.json"
    $p=Get-TrialProcess $cfg $oldExe
    if (!$p) {return}
    $cmd=(Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)").CommandLine
    if (!$cmd.Contains("$trial\settings.ini") -or $cmd -notmatch '--preferences') {throw 'Unexpected old profile'}
    Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class TrialWindow {
    public delegate bool Visit(IntPtr h, IntPtr arg);
    [DllImport("user32.dll")] public static extern bool EnumWindows(Visit fn, IntPtr arg);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint owner);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s,int cap);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h,uint m,IntPtr w,IntPtr l);
    public static void Close(uint pid) {
        EnumWindows(delegate(IntPtr h,IntPtr arg) {
            uint owner; GetWindowThreadProcessId(h,out owner);
            if (owner==pid) {
                var title=new StringBuilder(128); GetWindowText(h,title,128);
                if(title.ToString()=="Antigravity 猫娘桌宠 V0.7.3-local")
                    PostMessage(h,16,IntPtr.Zero,IntPtr.Zero);
            }
            return true;
        },IntPtr.Zero);
    }
}
"@
    [TrialWindow]::Close($p.Id)
    if (!$p.WaitForExit(10000)) {throw 'Old trial did not close normally'}
}
$trial=[IO.Path]::GetFullPath($trial)
$run=[IO.Path]::GetFullPath($run)
try {
    $progress=Read-Data "$trial/progress.json"
    $summary=$null
    if (Test-Path "$trial/final-summary.json") { $summary=Read-Data "$trial/final-summary.json" }
    $ready=Test-Complete $progress $summary
    if ($CheckOnly) {Assert-Payload; Write-Output "Package verified. Ready=$ready. Active=$($progress.active_seconds)"; return}
    if (!$ready) {Save-Status 'waiting' $progress; return}
    if (Test-Path "$run/complete.json") {
        if (!$Rehearse) {Disable-ScheduledTask -TaskName $taskName | Out-Null}
        return
    }
    if (!(Test-Path "$run/process.json")) {
        Assert-Payload
        if (Test-Path $log) {throw 'Prior launch needs inspection'}
        $arguments=@('--preferences',('"' + $run + '\settings.ini"'),'--quota-history',('"' + $history + '"'),'--diagnostics',('"' + $log + '"'))
        $p=Start-Process -FilePath $exe -WorkingDirectory $run -ArgumentList $arguments -PassThru
        @{pid=$p.Id;process_start_ticks=$p.StartTime.ToUniversalTime().Ticks} | ConvertTo-Json | Set-Content "$run/process.json" -Encoding UTF8
        $limit=(Get-Date).AddSeconds(55)
        while ((Get-Date) -lt $limit -and !$p.HasExited) {
            if ((Test-Path $log) -and (Select-String -Path $log -Pattern 'quota_read' -Quiet)) {break}
            Start-Sleep -Milliseconds 500
        }
    }
    $p=Get-TrialProcess (Read-Data "$run/process.json") $exe
    if (!$p) {throw 'New test instance exited. No automatic duplicate launch.'}
    $events=@(Get-Content $log -Encoding UTF8 | Where-Object { $_ -match '}$' } | ConvertFrom-Json)
    if ($events[0].version -ne '0.7.4-local' -or $events[0].pid -ne $p.Id -or 'window_ready' -notin $events.event) {throw 'New instance identity failed'}
    $reads=@($events | Where-Object event -eq 'quota_read')
    $valid=@($reads | Where-Object {$_.status -eq 'fresh' -and $_.group_count -gt 0 -and $_.history_count -gt 0})
    $result=@{pid=$p.Id;reads=$reads.Count;fresh=$valid.Count;responding=$p.Responding;private_bytes=$p.PrivateMemorySize64;handles=$p.HandleCount}
    if (!$p.Responding -or !$reads.Count -or $reads[-1].status -ne 'fresh' -or !$valid.Count -or !(Test-Path $history)) {
        Save-Status 'awaiting-fresh-quota' $result; return
    }
    $snapshots=(Read-Data $history).snapshots
    if ($snapshots.Count -ne $valid[-1].history_count) {throw 'History count mismatch'}
    if (!(Test-Path "$run/switched.json")) {
        Close-OldTrial
        $result | ConvertTo-Json | Set-Content "$run/switched.json" -Encoding UTF8
    }
    if ($reads.Count -ge 3 -and $valid.Count -ge 3 -and $reads[-3].status -eq 'fresh' -and $reads[-2].status -eq 'fresh' -and
        $reads[-1].history_count -gt $reads[-2].history_count -and $reads[-2].history_count -gt $reads[-3].history_count) {
        Save-Status 'three-consecutive-refreshes' $result
        $result | ConvertTo-Json | Set-Content "$run/complete.json" -Encoding UTF8
        if (!$Rehearse) {Disable-ScheduledTask -TaskName $taskName | Out-Null}
    } else {Save-Status 'observing' $result}
} catch {
    Save-Status 'error' $_.Exception.Message
    if (!$Rehearse -and !$CheckOnly) {
        $tail=@(Get-Content "$run/checks.jsonl" -Tail 3 -Encoding UTF8 | ConvertFrom-Json)
        if (@($tail | Where-Object phase -eq 'error').Count -eq 3) {
            Disable-ScheduledTask -TaskName $taskName | Out-Null
        }
    }
    throw
}

