[CmdletBinding()]
param([switch]$Rehearse)
$ErrorActionPreference='Stop'
$project=(Resolve-Path "$PSScriptRoot/..").Path
Set-Location $project
$trial='out/v09-rc1/trial'
$task='AntigravityPet-V090RC1-Review-20261217'
$dir='out/v09-rc1/review'
if ($Rehearse) { $dir+='-rehearsal' }
New-Item -ItemType Directory -Path $dir -Force | Out-Null
function Write-ReviewState($message) {
    Add-Content "$dir/checks.log" -Encoding UTF8 -Value ("{0:o} {1}" -f (Get-Date),$message)
}
try {
    if (!$Rehearse -and (Test-Path "$dir/result.md")) {
        Disable-ScheduledTask -TaskName $task | Out-Null
        return
    }
    $progress=Get-Content "$trial/progress.json" -Raw | ConvertFrom-Json
    Write-ReviewState "active_seconds=$($progress.active_seconds)"
    $python=(Resolve-Path '../antigravity-pet/.venv/Scripts/python.exe').Path
    if ($Rehearse) {
        $s=(& $python tools/summarize_v05_trial.py $trial | ConvertFrom-Json)
        if ($LASTEXITCODE) {throw 'Summary failed'}
    } else {
        if ($progress.active_seconds -lt 86400 -or !(Test-Path "$trial/final-summary.json")) {return}
        $s=Get-Content "$trial/final-summary.json" -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($s.active_seconds -lt 86400 -or $s.target_seconds -ne 86400 -or $s.remaining_seconds -ne 0) {throw 'Incomplete report'}
    }
    $hash='74A19178F00F38D7FFFFE912516EDD281A965C72C2F2358019AD80F23CE1EC97'
    if ($s.package_sha256 -ne $hash -or (Get-FileHash 'out/v09-rc1/AntigravityPet-0.9.0-local.zip').Hash -ne $hash) {throw 'RC1 mismatch'}
    $warnings=@()
    $fresh=0; $timeout=0; $failed=0
    foreach ($session in $s.sessions) {
        $fresh+=[int]$session.read_states.fresh
        $timeout+=[int]$session.read_states.timeout
        $failed+=[int]$session.read_states.read_failed
        if ($session.lifecycle.exception -or $session.timeout_open -or $session.timeouts_with_new_history -or
            ($session.outcome -eq 'undetermined' -and !$session.lifecycle.session_end_request)) {$warnings+='需核对会话退出或额度异常'}
    }
    if ($s.not_responding_samples -or $s.unknown_or_missing_samples) {$warnings+='采样异常'}
    $first=$s.resource_medians.first_hour
    $last=$s.resource_medians.last_hour
    $env:PSModulePath="$env:SystemRoot\System32\WindowsPowerShell\v1.0\Modules"
    $log=(Resolve-Path $dir).Path
    $p=Start-Process -FilePath $python -ArgumentList '-m unittest discover -s tests' -WindowStyle Hidden -WorkingDirectory $project -Wait -PassThru -RedirectStandardError "$log/tests.log" -RedirectStandardOutput "$log/tests-out.log"
    if ($p.ExitCode -ne 0) {$warnings+='回归测试失败'}
    $verify='未通过'
    try {
        $v=& ./out/v09-rc1/package/Verify.ps1 -SelfTest
        if ($v.self_test -eq 'passed' -and $v.verified_files -eq 832 -and $v.version -eq $s.version) {$verify='通过'}
    } catch {Write-ReviewState $_.Exception.Message}
    if ($verify -ne '通过') {$warnings+='自检异常'}
    $status=if ($warnings.Count) {$warnings -join '，'} else {'自动检查未发现阻断项，待人工复核'}
    $heading=if ($Rehearse) {'流程预演，非最终结论'} else {'累计测试结束，进入内部验收'}
    @(
        "# RC1 $heading"
        "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') 北京时间。$status。"
        "有效 $($s.active_seconds) 秒。存活 $($s.alive_samples)/$($s.samples)，无响应 $($s.not_responding_samples)，超过七分钟的空档 $($s.sampling_gaps_over_7min) 处。"
        "首尾小时私有内存中位数 $($first.private_mib) → $($last.private_mib) MiB，工作集 $($first.working_set_mib) → $($last.working_set_mib) MiB，句柄 $($first.handles) → $($last.handles)。"
        "额度成功 $fresh 次，超时 $timeout 次，读取失败 $failed 次。"
        "回归测试退出码 $($p.ExitCode)，见 [测试日志](tests.log)。RC1 自检$verify。"
        "请结合系统事件核对空档、退出和额度恢复。累计时长不代表连续运行。异机验收暂缓，不自动发布或切换日用版。"
    ) | Set-Content "$dir/result.tmp" -Encoding utf8
    Move-Item -LiteralPath "$dir/result.tmp" -Destination "$dir/result.md" -Force
    Write-ReviewState $status
    if (!$Rehearse) {Disable-ScheduledTask -TaskName $task | Out-Null}
} catch {Write-ReviewState $_.Exception.Message; throw}
