$ErrorActionPreference = 'Stop'
$manage = Join-Path $PSScriptRoot 'Manage.ps1'
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AntigravityPet/versions'
try {
    if (!(Test-Path -LiteralPath $root)) {
        $choice = Read-Host '尚未安装。输入 1 安装当前候选，9 运行自检，其他键退出'
        if ($choice -eq '9') { & "$PSScriptRoot/Verify.ps1" -SelfTest | Out-Host; Read-Host '按回车关闭' | Out-Null; return }
        if ($choice -ne '1') { return }
        & "$PSScriptRoot/Install.ps1"
    }
    while ($true) {
        $state = & $manage
        Write-Host "当前版本 $($state.Active)    登录启动 $($state.Startup)"
        Write-Host "已安装 $($state.Installed -join '、')"
        Write-Host '1 安装本包   2 启动当前版   3 开启登录启动   4 关闭登录启动'
        Write-Host '5 回退上一版   6 切换指定版本   7 卸载指定版本   8 卸载全部已登记版本   9 本包自检   0 退出'
        switch (Read-Host '请选择') {
            '1' { & "$PSScriptRoot/Install.ps1" }
            '2' { Invoke-Item -LiteralPath $state.Launcher }
            '3' { & $manage -Action EnableStartup | Out-Null }
            '4' { & $manage -Action DisableStartup | Out-Null }
            '5' { & $manage -Action Rollback | Out-Null }
            '6' { & $manage -Action Activate -Version (Read-Host '输入完整版本号') | Out-Null }
            '7' {
                $version = Read-Host '输入要卸载的完整版本号'
                if ($version -and $version -in $state.Installed -and (Read-Host "将 $version 移入回收站并保留用户数据。输入 YES 确认") -ceq 'YES') {
                    & $manage -Action Uninstall -Version $version -ConfirmRemoval | Out-Null
                }
            }
            '8' {
                if ((Read-Host "将 $($state.Installed -join '、') 移入回收站并保留用户数据。输入 YES 确认") -ceq 'YES') {
                    & $manage -Action Uninstall -All -ConfirmRemoval | Out-Null
                }
            }
            '9' { & "$PSScriptRoot/Verify.ps1" -SelfTest | Out-Host }
            '0' { return }
        }
    }
} catch { Write-Host $_.Exception.Message; Read-Host '按回车关闭' | Out-Null }
