# Antigravity Pet 公测安装与反馈说明

> **公测与版权说明**：本项目免费开源、仅限个人非商业使用。五款 Gemini 拟人形象的原画作者均为 **ZipZipPipe（胖次狐）**，本公测安装包（GitHub `Pre-release`）系依据作者在 [Pixiv《AI娘化》](https://www.pixiv.net/artworks/148186519)（「需要标注作者，不可商用」）及 [B 站《“亿万”身家的她们》](https://www.bilibili.com/video/BV1bARXBYEZz/)（「所以想拿去再创作什么的我也无所谓了」）的公开声明制作，未另行取得一对一书面再分发授权。角色与动画素材不适用 MIT 许可，严禁商用、单独提取或二次转发。**如原画作者或相关权利人对公开发布有任何异议，请通过 [GitHub Issues](https://github.com/seemooner/antigravity-pet/issues) 或联系仓库维护者告知，我们将立即下架并移除相关安装包与素材。**

---

## 2.7 离线造型包

在同一发布页选 Core 本体 `AntigravityPet-2.7.0-Core-Setup-x64.exe` 和可选的 `AntigravityPet-WardrobePack-v1.zip`，或直接选完整安装包 `AntigravityPet-2.7.0-Setup-x64.exe`。下载后在 PowerShell 运行以下命令，将每个文件的 SHA-256 与发布页对应值逐一核对。缺少校验值或不一致时请暂停安装和导入。

```powershell
Get-FileHash -Algorithm SHA256 .\AntigravityPet-2.7.0-Core-Setup-x64.exe
Get-FileHash -Algorithm SHA256 .\AntigravityPet-WardrobePack-v1.zip
```

退出旧版后安装。干净安装 Core 时可用星穹礼服，另外四套显示未安装。在「外观 → 星穹衣橱 → 导入造型包…」选择原 ZIP，无需解压。确认五套均可试穿，再点「应用造型」。单套 ZIP 仅更新相应造型。每套均按当前程序的哈希校验，版本不同但文件哈希一致时仍可复用。内置造型优先，损坏时自动尝试兼容的外部造型。

「移除外部造型…」会要求确认。当前使用的外部造型会切回星穹礼服。卸载仍会保留 `%LOCALAPPDATA%\AntigravityPet\wardrobe`。如需清除外部造型，请先在衣橱移除再卸载。

## 1. 安装包校验与未签名提示

正式开放公测后，Windows x64 安装包将通过 GitHub `Pre-release` 发布（文件命名形如 `AntigravityPet-<版本>-Setup-x64.exe`，仅面向当前 Windows 用户安装，不要求管理员权限）。

- **Windows SmartScreen 提示**：本个人非商用开源项目暂未采购商业代码签名证书，首次运行安装器时 Windows SmartScreen 可能显示「Windows 已保护你的电脑 / 未知发布者」。
- **下载后先核对 SHA-256**：运行安装器前，请务必在 PowerShell 中核对本地文件哈希与对应 GitHub Release 页面公布的 `SHA-256` 完全一致：

```powershell
(Get-FileHash -Path ".\AntigravityPet-2.7.0-Core-Setup-x64.exe" -Algorithm SHA256).Hash
```

确认哈希一致且下载自官方仓库 `https://github.com/seemooner/antigravity-pet/releases` 后，再点击 SmartScreen 的「更多信息 → 仍要运行」。

---

## 2. 安装、升级与卸载回退

- **程序目录**：`%LOCALAPPDATA%\Programs\AntigravityPet`
- **用户数据目录**：`%LOCALAPPDATA%\AntigravityPet`（包含设置、专注记录、陪伴状态、手记与额度历史；**绝不保存闲聊 API 密钥或对话原文**）
- **覆盖升级**：先从托盘右键退出正在运行的旧版，再直接运行新版安装器即可平滑升级并保留原有配置。
- **备份建议**：升级或测试前可在「桌宠设置 → 数据迁移 → 本机数据备份与恢复」中一键导出本机备份 JSON（严格不含密钥与聊天内容）。
- **干净卸载**：先从托盘退出桌宠，再在 Windows「已安装的应用」中卸载 **Antigravity Pet**；卸载不会删除 `%LOCALAPPDATA%\AntigravityPet` 下的用户记录。若从 2.0.1（Python 3.12）覆盖升级，可按需运行 `packaging/CleanupLegacyRuntime.ps1` 预览并用 `-Apply` 仅清理经哈希校验的 6 个旧运行库文件。

---

## 3. 开源许可与第三方声明核查清单

- **项目源码**：根目录 [LICENSE](../LICENSE) 采用 MIT License，仅适用于本项目程序源码与脚本。
- **角色与动画素材**：单独受 [角色与素材版权声明](../packaging/CHARACTER.md) 约束，**不适用 MIT 许可**；原画版权归 **ZipZipPipe（胖次狐）** 及各自权利人所有，仅限个人非商用，禁止提取、单独转发或商用。
- **随安装包附带的第三方声明（`notices/`）**：构建脚本（`tools/collect_runtime_notices.py` 与 `tools/build_release.py`）会在安装目录 `notices/` 中完整随包附带以下 12 份声明文件：
  - `CHARACTER.md`（角色原画署名与范围说明）
  - `ORIGINAL-LICENSE.txt`（项目源码 MIT 许可）
  - `Python-LICENSE.txt`（Python 3.13.3 PSF 许可）
  - `qt-6.9.2/LGPL-3.0-only.txt`、`GPL-3.0-only.txt`、`NOTICE.md`（Qt 6.9.2 / PySide6 / shiboken6 的 GNU LGPL v3 全文、上游源码索引与动态库替换说明）
  - `PySide6-Essentials/.../LicenseRef-Qt-Commercial.txt`、`shiboken6/.../LicenseRef-Qt-Commercial.txt`
  - `lz4/.../LICENSE`、`pyinstaller/.../COPYING.txt`、`tzdata/.../LICENSE` 与 `LICENSE_APACHE`
- **从源码自行构建与 LGPLv3 动态库替换**：详见 [README.md](../README.md) 与 [Qt 6.9.2 声明](../packaging/qt-6.9.2/NOTICE.md)。

---

## 4. 公测问题反馈模板

2.5.0 起已内置**只读脱敏诊断摘要**（严格仅含版本号、屏幕分辨率与缩放比、窗口状态、本地存储健康计数与热键数字错误码，不包含用户名、文件路径、服务地址、密钥或聊天正文）。

遇到问题时，请打开 **桌宠设置 → 数据迁移 → 查看诊断摘要… → 复制脱敏摘要**，按以下格式提交 GitHub Issue：

```markdown
### 复现步骤
1. ...
2. ...

### 预期行为与实际行为
- 预期：
- 实际：

### 脱敏诊断摘要（来自「桌宠设置 → 数据迁移 → 查看诊断摘要…」）
（在此粘贴复制内容）
```
