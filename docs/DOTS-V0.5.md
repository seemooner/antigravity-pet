# Dots V0.5 · 异机安装验证

收包后在云电脑的新工作目录解压。若有交互式 Windows 10/11，优先用 Windows；若只有 Linux，交付可复跑源码测试及环境限制。材料包只含独立工程源码、测试、打包脚本和几何夹具，无角色原画、真实安装包、用户设置、额度历史或登录信息。

## Windows 任务

用普通用户和独立 Python 3.12 虚拟环境，在构建机运行以下命令。构建机需要从包索引安装依赖。安装验证时使用普通 Windows 真窗口；尽量在另一干净 Windows 实例上测冻结程序。若只有同一环境，在解压后的独立目录测试，并注明该机已有 Python。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-media.txt -r requirements-window.txt PyInstaller==6.22.3
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools/build_install_fixture.py out/dots-assets
pwsh -NoProfile -File tools/build_v05.ps1 -AssetPack out/dots-assets -Output out/dots-package
pwsh -NoProfile -File tools/check_installer_v05.ps1 -Package out/dots-package/AntigravityPet-0.5.0-local.zip -TestDirectory out/dots-install
```

- 确认安装器报告校验通过、20 条轨和 2462 帧可读、相同版本拒绝覆盖，并保存自检报告。记录 OS 构建号、权限、DPI、是否独立于构建机及是否需要预装 Python。
- 启动测试目录里已安装的程序，传入 `--demo-quota`、独立 `--preferences` 和 `--quota-history`。看到几何桌宠后，用真鼠标验证透明窗口、拖放、托盘隐藏与找回、打开模拟额度卡及设置保存后的重启。记录屏幕截图和失败复现步骤。没有图形桌面即注明该部分未测。
- 可验证拒绝重复安装后现有程序仍可启动。临时安装目录按离线测试环境处置。无需登录 AG、设置真实账户或改动系统安全设置。
- 此包用于异机的安装器、冻结运行库和交互入口验证。真实美术安装包、AG 在线刷新、双屏和七天日用由本机另验。

## 回传

把两份测试日志、自检 JSON、必要截图和 `WIN-INSTALL.md` 放到 `02-待复核/V0.5`。写明通过、失败、未测及复现条件。只回传验证材料，勿放入云机账号或个人目录内容。
