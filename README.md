<p align="center"><img src="branding/antigravity.svg" width="104" alt="Antigravity Pet"></p>
<h1 align="center">Antigravity Pet</h1>
<p align="center">Windows 桌面伙伴 · 2.7.0 · x64</p>

把猫娘拖到屏幕边缘，她会贴边停靠。右键打开星穹衣橱，可以在虹彩气球、黑钻 Carbon、紫电工坊、星穹礼服和晴空汽水之间切换。动画、换装和专注计时可离线使用。额度统计依赖本机 AG CLI，聊天需要单独配置服务。

[更新记录](CHANGELOG.md) · [公测与反馈](docs/BETA-TESTING.md)

## 2.7 造型包拆分与选择

只用星穹礼服可下载 `AntigravityPet-2.7.0-Core-Setup-x64.exe`。需要其他四套造型时，另取 `AntigravityPet-WardrobePack-v1.zip`，按[公测说明](docs/BETA-TESTING.md)分别核对 SHA-256。安装 Core 后右键选择「外观 → 星穹衣橱 → 导入造型包…」，直接选择 ZIP。也可选内置全部造型的 `AntigravityPet-2.7.0-Setup-x64.exe`。

升级时会优先使用校验通过的内置造型。外部包在新版本仍认可该套文件哈希时可继续使用，否则请重新下载兼容包。衣橱的「移除外部造型…」只移除导入内容。卸载保留 `%LOCALAPPDATA%\AntigravityPet\wardrobe`。

## 安装与回退

1. 先从托盘退出旧版。若曾手工设置旧版登录启动，请先停用它，避免两个入口同时启动。
2. 运行 `AntigravityPet-2.7.0-Core-Setup-x64.exe`（轻量本体，约 308 MiB；如需其他四套造型可另下载 `AntigravityPet-WardrobePack-v1.zip` 在衣橱内一键导入；运行前建议按 [公测说明](docs/BETA-TESTING.md) 核对 SHA-256），按需选择桌面快捷方式和登录启动。安装器仅面向当前 Windows 用户，未做数字签名。
3. 在开始菜单中打开 **Antigravity Pet**。也可以在应用设置中更改登录启动选项。

程序位于 `%LOCALAPPDATA%\Programs\AntigravityPet`。卸载前请退出托盘程序，再从 Windows「已安装的应用」中卸载。卸载会保留 `%LOCALAPPDATA%\AntigravityPet` 中的用户设置和历史。若曾保留旧版，可在退出新版本后从原目录启动旧版。

若从 2.0.1（Python 3.12）覆盖升级至 2.0.2 及以上版本（Python 3.13），安装器不会自动删除旧运行库；可在退出托盘程序后按需执行 `powershell -File packaging/CleanupLegacyRuntime.ps1` 先预览，确认后再加 `-Apply` 仅清理经哈希校验的 6 个 2.0.1 旧运行库文件。

## 开发与验证

本仓库不包含完整角色资源、安装包、用户配置或密钥。新建 Orca 工作树时，从有权使用的本机开发副本复制以下三个资源目录，保持相对路径。请勿清空整个 `out`。

| 目录 | 内容 |
| --- | --- |
| `out/v184-final/package/AntigravityPet/assets` | 基础动作、索引与姿态过渡 |
| `out/v19-polish` | 四套扩展造型的动作包 |
| `out/v19-poses` | 关节姿态图层 |

使用 Windows x64、Python 3.13 和 Inno Setup 6。在仓库根目录执行以下 PowerShell 命令。已有虚拟环境可跳过第一行。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-window.txt -r requirements-media.txt PyInstaller==6.22.3
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe tools/build_release.py --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

构建前按顺序选择显式 `--iscc` 路径、仓库内 `out/toolchain/inno-6.7.3/ISCC.exe`、PATH 中的 ISCC.exe（仅绝对目录，排除当前目录）。脚本对选定的绝对路径执行 Authenticode 验签，要求状态为 Valid 且匹配 Pyrsys B.V. 的固定证书指纹。显式路径无效、验签失败或异常均终止构建。证书轮换时需独立核实新指纹并更新脚本。

安装包和自检报告写入 `out/release-2.7.0/split`（`--mode full` 写入 `out/release-2.7.0/full`）。修改 [图标源文件](branding/antigravity.svg) 后运行 `.\.venv\Scripts\python.exe tools/build_icon.py` 更新多尺寸 ICO。此前的候选版构建脚本仅作历史记录。

## 署名与使用范围

五套 Gemini 形象的原画作者均为 **ZipZipPipe（胖次狐）**，桌宠定妆照为 AI 辅助二次创作。感谢 Wunsch2048 的 [Codex 白龙桌宠](https://github.com/Wunsch2048/codex-bailong-desktop-pet) 以及早期贡献者。本项目程序源码采用根目录 [MIT 许可](LICENSE)；角色与动画素材单独受版权保护，不适用 MIT 许可，依据原画作者公开非商用再创作声明仅限个人非商业使用，请勿单独提取、转发或重新授权，如权利人有异议请联系维护者立即下架。

[源码许可 (MIT)](LICENSE) · [角色来源与使用范围](packaging/CHARACTER.md) · [公测安装与反馈说明](docs/BETA-TESTING.md) · [Qt 与第三方声明](packaging/qt-6.9.2/NOTICE.md) · [2.0 验收记录](docs/V2.0-release.md)
