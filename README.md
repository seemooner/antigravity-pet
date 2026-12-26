# 白龙桌宠 · V2.0.0-local

[个人日用版说明](docs/V2.0-release.md) · [验收清单](acceptance/v2.0.0-local.json) · [上一版](docs/V1.9-release.md)

此归档仅含源码、工具与脱敏记录。安装包和角色素材保留在本机，GitHub 自动生成的源码压缩包不能直接安装。

本私有仓库保存由 Codex（V0.9 交接）与 Antigravity（V1.0 接手）持续推进的独立工程源码、测试与打包验证记录。

[V1.3.0 验收摘要](acceptance/v1.3.0-summary.json)记录了 215 项测试、双主题 WCAG 对比度、100%/125%/150% 缩放、Qt 6.9.2 多字体 QSS 内存修复、`0.9.0-local ↔ 1.3.0-local` 升级回退、冻结构建与 60 秒浸泡验证；[V1.0.1 验收摘要](acceptance/v1.0.1-summary.json)与 [RC1 验收摘要](acceptance/rc1-summary.json)保留了前序版本及跨两次开机累计 24 小时的稳定性证据。内部验证包未签名。

仓库不含第三方角色图、动画帧、安装包、账号数据或原始运行日志。历史文档中的 out/ 链接指向本地验收目录。运行完整桌宠须另备匹配的 320 像素动作包。可用 tools/build_motion_pack.py 配合 --size 320 --full 从已有授权的源素材生成 index.json 和 frames.bin。仅当 index.json 的 SHA-256 与 [动作过渡表](acceptance/pose-transitions.json)的 pack_index_sha256 相符时，才可将该表复制到动作包目录。

当前为 [V1.3.0 内部非商用候选](docs/V1.3.0.md)，前序版本见 [V1.2 统计与闲聊](docs/V1.2-stats-and-chat.md)、[V1.1 界面基础](docs/V1.1-ui-foundation.md)、[V1.0.2 基线](docs/V1.0.2-baseline.md)、[V1.0.1](docs/V1.0.1.md)、[V1.0.0](docs/V1.0.0.md) 与 [V0.9.0 RC1](docs/V0.9.0.md)。

Windows 10/11 独立桌宠，使用 Python 3.12。[V0.4 独立候选](docs/V0.4.md) 已接入星盘卡片、托盘菜单和设置，[V0.5 本机候选](docs/V0.5.md) 开始安装验证。[V0.5.1 稳定性候选](docs/V0.5.1.md) 已启动独立三天试用。实施规格以交接目录下的《Antigravity 专属猫娘桌宠独立工程与长期规划》为准。

工程从空 Git 仓库建立。角色表现以行为规格和本地成片对照，独立实现的首批代码是素材测量工具。20 段参考成片留在原目录，来源和哈希见 [素材登记](docs/materials-local.json)。其中的分发状态供后续审查。

## 本地验证

```powershell
python -m pip install -r requirements-media.txt -r requirements-window.txt
python -m unittest discover -s tests -v
python tools/measure_media.py 'C:\path\to\catgirl-candidate' 'out/media-baseline.json'
```

素材测试以原始时长解码，测量 256、320、384、480px 裁剪后的预乘 RGBA 和 LZ4 单帧块。初步帧预算按最大实测帧大小乘以缓冲帧数估计。界面层性能在 V0.1 的 Qt 实绘中另测。

## 角色署名

角色原型：ZipZipPipe（胖次狐）／Gemini 娘；本项目定妆照为 AI 辅助二创。

原型立绘见 [Pixiv《AI娘化》](https://www.pixiv.net/artworks/148186519) 第 5 张（p04）。作者要求署名、不可商用。随软件对外分发角色动画的权限尚未确认，本候选仅供内部非商业验证。
