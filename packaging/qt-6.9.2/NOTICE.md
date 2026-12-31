# Qt 与 Qt for Python 6.9.2

本程序动态加载 Qt Core、Gui、Network、Widgets、Svg 及相关插件，使用 PySide6-Essentials 和 shiboken6。Qt 及相关组件的版权归 The Qt Company Ltd. 和各贡献者所有。对适用 LGPL 的组件，本项目按 GNU LGPL v3 准备使用和分发材料。许可全文见本目录 LGPL-3.0-only.txt 及其引用的 GPL-3.0-only.txt。保留原轮包附带的许可文件。

用户可依许可修改、替换相应库，也可为调试这些修改进行逆向工程。关闭应用后，可在独立副本的 _internal/PySide6 和 _internal/shiboken6 下替换兼容版本的动态库，再直接运行 AntigravityPet.exe。安装校验针对原包，修改后哈希会改变。组件按许可所述不提供担保。

## 对应版本的上游源码

- [Qt Base](https://download.qt.io/archive/qt/6.9/6.9.2/submodules/qtbase-everywhere-src-6.9.2.tar.xz)
- [Qt SVG](https://download.qt.io/archive/qt/6.9/6.9.2/submodules/qtsvg-everywhere-src-6.9.2.tar.xz)
- [Qt Image Formats](https://download.qt.io/archive/qt/6.9/6.9.2/submodules/qtimageformats-everywhere-src-6.9.2.tar.xz)
- [Qt Translations](https://download.qt.io/archive/qt/6.9/6.9.2/submodules/qttranslations-everywhere-src-6.9.2.tar.xz)
- [PySide6 与 shiboken6](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.9.2-src/pyside-setup-everywhere-src-6.9.2.tar.xz)

以上为上游源码索引。本项目程序源码与完整构建说明见公开仓库 https://github.com/seemooner/antigravity-pet（详见根目录 README.md、docs/BETA-TESTING.md 及安装目录 notices 文件夹）；用户可按上文说明自行替换兼容版本的 Qt 动态库。
