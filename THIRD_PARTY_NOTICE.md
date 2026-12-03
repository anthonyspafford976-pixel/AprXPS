# AprXPS 第三方软件声明

AprXPS 自有代码采用 MIT 许可证，见仓库根目录的 LICENSE。Windows 便携版使用下列上游组件。构建时从实际安装的发行包收集许可证与版权声明，保存在 `_internal/licenses/`。轮包内随附的第三方实现、字体及数值库按各自的条款分发。

| 组件 | 用途及上游许可 |
| --- | --- |
| CPython | Python 运行时，PSF License Agreement 及随附第三方条款。[Python 许可](https://docs.python.org/3/license.html) |
| PySide6、Shiboken6、使用的 Qt 6 模块和插件 | Qt for Python 绑定、界面、绘图和图标。AprXPS 使用相应组件的 LGPL v3 开源选项。Qt 内嵌的第三方代码另有声明。[Qt for Python](https://doc.qt.io/qtforpython-6/) · [Qt 模块与第三方许可](https://doc.qt.io/qt-6/licensing.html) |
| NumPy、SciPy | 数组、积分与最小二乘求解。两者主体均使用 BSD 3-Clause。随轮包提供的 BLAS/LAPACK 实现及编译器运行库另见各版本的许可证。[NumPy](https://numpy.org/doc/stable/license.html) · [SciPy](https://github.com/scipy/scipy/blob/main/LICENSE.txt) |
| Matplotlib | QtAgg 图表以及 PNG/SVG 输出。使用 Matplotlib 自有的、基于 PSF 的许可证，并保留字体和其他随附资产的许可。[Matplotlib 许可](https://matplotlib.org/stable/project/license.html) |
| openpyxl、et_xmlfile | XLSX 读写。openpyxl 使用 MIT。et_xmlfile 的许可文件包含 MIT 与所用 Python 代码的许可条款。[openpyxl](https://openpyxl.readthedocs.io/) · [et_xmlfile](https://pypi.org/project/et-xmlfile/) |
| xlrd | BIFF/XLS 读取。主要代码采用 BSD 三条款，早期代码另有保留致谢及广告条款的许可证。This product includes software developed by David Giffin &lt;david@giffin.org&gt;。[xlrd 两份许可证](https://xlrd.readthedocs.io/en/latest/licenses.html) |
| Matplotlib 的运行依赖 | 包括 contourpy（BSD 3-Clause）、cycler（BSD 3-Clause）、fontTools（MIT 及随附声明）、kiwisolver（BSD 3-Clause）、Pillow（历史版为 HPND，当前构建所用 13.0.0 声明为 MIT-CMU）、pyparsing（MIT）、packaging（Apache 2.0 或 BSD 2-Clause）、python-dateutil（BSD 3-Clause，部分代码另可按 Apache 2.0 使用）。具体版本和原文见便携目录。 |
| 平台运行库 | Windows 构建还可能携带 Microsoft VC/UCRT 可再分发运行库、Python 使用的 OpenSSL 和 libffi、时区数据 tzdata，以及 Qt 的软件 OpenGL 渲染库。Microsoft 组件适用其运行库分发条款，OpenSSL 3 使用 Apache 2.0，libffi 使用 MIT，tzdata 包含 Apache 2.0 条款与 IANA 时区数据。 |
| PyInstaller | 构建工具和启动引导程序使用 GPL 及其分发例外。[PyInstaller 许可及例外](https://pyinstaller.org/en/stable/license.html) |

## 更换 Qt 库

便携版使用 PyInstaller 的单目录布局。退出 AprXPS 后，可备份 `_internal/PySide6/` 和 `_internal/shiboken6/`，将所需 DLL、扩展模块和插件替换为与原构建 ABI、架构和 Python 版本兼容的版本，再启动 `AprXPS.exe`。Qt 插件需要与所替换的 Qt 版本配套。用户可以修改这些 LGPL 组件，并为调试这些修改而进行逆向工程。[LGPL v3 全文](docs/licenses/LGPL-3.0.txt) · [GPL v3 全文](docs/licenses/GPL-3.0.txt)

再分发便携二进制时，保留版权声明和完整许可证，并按 LGPL/GPL 的适用条款向接收者提供与实际构建相对应的库源码（含修改与构建所需文件），或采用相应条款允许的有效书面要约。发布者应维护接收者可取得对应源码的渠道。构建排除 QtPdf、QtPdfWidgets、Qt PDF DLL、PDF 图像格式插件，以及桌面流程未使用的 Qt Virtual Keyboard DLL 和插件。[Qt 对开源分发的说明](https://www.qt.io/development/open-source-lgpl-obligations)
