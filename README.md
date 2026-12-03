# <img src="assets/brand/aprxps-brand.png" width="52" alt="晶体猫"> AprXPS

AprXPS 是一个 Windows 小工具，可以给一组 XPS 谱做结合能校准，叠起来比较，也可以拖动峰位给单张谱做分峰。

**[直接下载 Windows 便携版](https://github.com/anthonyspafford976-pixel/AprXPS/releases/latest)** · 选文件名以 `win64-portable.zip` 结尾的压缩包。无需安装 Python 或 Excel。

![AprXPS 界面](docs/screenshot.png)

## 三步上手

1. **解压整个 ZIP。** 打开解压后的 `AprXPS` 文件夹，里面的 `AprXPS.exe` 和 `_internal` 放在一起。
2. **双击 `AprXPS.exe`，拿示例练手。** 点「载入通用合成示例」，再点「C 1s 校准」，逐个看过三个样品的参考峰后确认校准。切到「单谱分峰」，左右拖峰顶圆点调峰位，上下拖调初始峰高，点「自动拟合」就能看到上图的参数表。
3. **拖入自己的谱。** 支持 `.xls`、`.xlsx`、`.csv` 和 `.txt`，可以一次选多个文件。常用的峰位、劈裂能和面积比可以在「元素组与模板」里存成自己的模板。保存一次，下回打开还在。

## 常见问题

**把 exe 单独拎到桌面，怎么打不开了？**

它要用的 Qt 和数值库都在旁边的 `_internal` 里。把整个文件夹放在一起，想从桌面打开，给 exe 建个快捷方式就行。

**为什么一上来就看 C 1s？**

样品荷电会让峰位整体偏移。比较两张谱之前，先复核它们用的能量参照，免得把荷电造成的位移也算进化学位移。若这批样品适合用 C–C/C–H 作参考，可在图上选中对应峰，统一校准到 284.8 eV。平台已经校过的数据，选「数据已校准，直接进入」就好。

**第一次打开，SmartScreen 弹了蓝框，怎么办？**

Windows 会检查下载程序的信誉，新发布的程序也可能收到提示。先确认 ZIP 来自本项目的 Releases 页，再用 PowerShell 运行 `Get-FileHash .\AprXPS-v1.2.0-win64-portable.zip`，与同页 `.sha256` 文件核对。来源可信、校验一致后，再决定是否运行。组里的公用电脑按管理员设置处理。[微软的 SmartScreen 说明](https://support.microsoft.com/en-us/windows/security/windows-security/app-browser-control-in-the-windows-security-app)

## 反馈与交流

使用中遇到 bug、数据格式不兼容，或者有想加的小功能，欢迎在 GitHub 提 Issue，也可以直接加 QQ 群交流反馈：1138662773（Apr答疑反馈）。

<details>
<summary>支持格式与拟合说明</summary>

- **导入。** 一个文件对应一个样品。Thermo Avantage 的 XLS / XLSX 按工作表读取谱区，并保留已有的背底、包络和分峰曲线。通用表格或文本可放两列或多列数据。没有表头时，第一列放结合能（eV），后面放强度。文件或工作表取名如 `A1_C1s`，方便自动识别谱区。
- **系列对比。** 选一个样品作对照，表中的 ΔBE 是各样品实测主峰相对对照的位移。归一化和纵向错开只改变画法，各样品保留原始能量网格。
- **分峰。** 拖两条竖虚线选窗口，再拖峰顶圆点给初值。拟合使用 Shirley 背底和 GL(30) 峰形。双峰同宽，劈裂能和积分面积比按模板固定。表中占比以同元素各选中化学态的完整拟合面积之和为分母。比较不同元素的原子含量还需灵敏度因子。
- **导出。** 「导出」可存 PNG、SVG 和整个系列的 Excel 工作簿，也可把当前视图的 TSV 复制到 Origin。改过拟合窗口或峰顶后，再点一次「自动拟合」，导出的数值才会更新。

</details>

<details>
<summary>开发者从源码运行</summary>

在项目根目录打开 PowerShell，运行以下命令。

```powershell
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -X utf8 app.py
```

</details>

<details>
<summary>许可证与第三方组件</summary>

AprXPS 自有代码采用 [MIT 许可证](LICENSE)。便携版中 Python、Qt 和数值库等组件的许可及 Qt 库替换方式见 [第三方软件声明](THIRD_PARTY_NOTICE.md)。

</details>
