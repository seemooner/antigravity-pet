param([string]$Root='out/v19-final',[string]$Run='acceptance')
$ErrorActionPreference='Stop'
$base=(Resolve-Path $Root).Path
$version=(Get-Content -LiteralPath "$base/package/VERSION.txt" -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+-local$') {throw 'Invalid candidate version'}
$exe=(Resolve-Path "$base/installed/$version/AntigravityPet.exe").Path
$folder=(New-Item -ItemType Directory "$base/$Run").FullName
foreach ($style in 'sweep','original','rainbow','carbon','volt','soda') {
    $name="$style.json"
    $mode='--playback-report'
    if ($style -eq 'sweep') { $mode='--wardrobe-report' }
    else { Set-Content "$folder/$style.ini" -Value "[appearance]`ncostume=$style" -Encoding ascii }
    $process=Start-Process -FilePath $exe -WorkingDirectory $folder -WindowStyle Hidden -PassThru -ArgumentList "--demo-quota --preferences $style.ini --quota-history $style-history.json --diagnostics $style-log.jsonl $mode $name"
    $samples=while (!$process.WaitForExit(250)) {
        $process.Refresh()
        if ($process.HasExited) {break}
        [pscustomobject]@{time=(Get-Date).ToString('o');rssMiB=[math]::Round($process.WorkingSet64/1MB,2);privateMiB=[math]::Round($process.PrivateMemorySize64/1MB,2);cpu=$process.TotalProcessorTime.TotalSeconds}
        if (((Get-Date)-$process.StartTime).TotalSeconds -gt 200) {throw "Timeout $style"}
    }
    $samples | Export-Csv "$folder/$style.csv" -NoTypeInformation
    if ($process.ExitCode -ne 0 -or !(Test-Path "$folder/$name")) {throw "Failed $style $($process.ExitCode)"}
    $data=Get-Content "$folder/$name" -Raw | ConvertFrom-Json
    if ($style -eq 'sweep') {
        if ($data.rows.Count -ne 115 -or ($data.rows | Measure-Object frames -Sum).Sum -ne 14620) {throw 'Incomplete sweep'}
    }
    "$style OK"
}
