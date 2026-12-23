# MedAnnotator 1.6.1 测试说明

[English](../en/testing.md) · [安装方法](../../README.zh-CN.md) · [贡献说明](../../CONTRIBUTING.md#中文)

## 1.6.1 Windows 回归测试

在 Slicer 5.10.0、5.12.4 上分别运行下列测试。默认套件覆盖影像进度、落点与拖动调窗、工具栏切换、黑白反色、批量配对和草稿恢复。主窗口用例还覆盖离开模块后返回、切换 DICOM 布局和复核中切换语言。请只在单独的测试进程中使用合成数据。

独立测试的开发环境需要 NumPy、pydicom 3。压缩影像测试还要安装支持无损 JPEG 编码的 imagecodecs。请在 Slicer 外部用新目录生成样本，保留 Slicer 自带 Python 环境。在 PowerShell 中将下列路径替换为待测版本，后两组用例在无主窗口模式下运行。

```powershell
$exe = "$env:ProgramData\slicer.org\3D Slicer 5.12.4\Slicer.exe"
python tests/make_dr_compressed.py .work/codec-fixtures
try {
    $env:MA_SUITE = 'slicer_*.py'
    .\tests\Run-SlicerTests.ps1 -Slicer $exe
    $env:MA_SUITE = 'native_feedback.py'
    .\tests\Run-SlicerTests.ps1 -Slicer $exe -Headless
    $env:MA_SUITE = 'dr_compressed.py'
    .\tests\Run-SlicerTests.ps1 -Slicer $exe -Headless
} finally {
    Remove-Item Env:MA_SUITE -ErrorAction SilentlyContinue
}
```

## 1.5.0 操作统计

Windows x64 独立测试 47 项通过。Slicer 5.12.4 和 5.10.0 在无主窗口的临时测试进程中各通过 20 项合成数据测试，包括连续画笔、真实分割编辑器撤销重做、任务切换、失焦、标注包和场景恢复。另测了模拟休眠和系统时间回拨、随机掩膜差分、旧包、离线报告和 CSV。未使用真实患者数据，未在可见桌面重复旧版的全部界面测试。

运行 `python -m unittest discover -s tests -p "test_*.py"` 可验证独立部分。以独立 Slicer 测试进程选择 `slicer_activity.py` 可验证原生交互。统计定义见[操作统计](format.md#activity)。

## 1.4.0 Windows 实测范围

下表记录 Windows x64 上的本地测试。独立测试使用 Python 3.13 和 NumPy，界面测试在专用的 Slicer 进程中使用合成体模。

| 环境 | 结果 | 范围 |
| --- | --- | --- |
| Python 3.13 | 37 项通过 | 几何、模板、掩膜、逐点状态、标注包、影像配对、异常输入、双语数据隔离、文档与 Windows 启动器 |
| Slicer 5.10.0 | 39 项通过，1 项可选跳过 | 脚本模块、原生工具、离屏交互 |
| Slicer 5.12.4 | 39 项通过，1 项可选跳过 | 推荐的稳定版，同一套回归 |
| Slicer 5.13.0 预览版，2026-12-13 | 39 项通过，1 项可选跳过 | Qt 6 和 PythonQt，同一套回归，仅代表该次构建 |

跳过的项目需要自行指定本地影像，公开测试无需提供实际病例。平片测试会生成单帧 DICOM。插件也包含可在 Slicer 中运行的模块自测。上述测试无法判断标注质量或临床准确性。macOS、Linux、其他版本、不同真实设备数据及低配置电脑性能均未在本机验证。

## Windows 启动器

运行 `Start-MedAnnotator.cmd --locate` 仅显示将使用的程序，`--choose` 可重新选择。启动器依次检查拖入的文件、已有的 `SLICER_EXECUTABLE` 和当前账户记住的路径。删除 `%LOCALAPPDATA%\MedAnnotator\slicer-path.txt` 即可清除手选记录。路径失效时自动检查 Windows 安装记录、常见目录、PATH、桌面和开始菜单快捷方式。自动查找优先稳定版，并检查 Slicer 启动所需的文件。快捷方式的附带参数会被忽略。电脑无法运行 PowerShell 时，可直接拖入 Slicer.exe 或按 README 的方法手动添加模块。

启动器测试覆盖路径失效、手动指定路径、快捷方式、误选其他程序和版本号排序。常驻测试须在独立测试进程中进行。在源码根目录运行以下命令。第二次启动复用 Slicer 的临时测试设置，不传模块路径。不要同时运行使用同一临时设置的其他 Slicer 测试。

```powershell
$exe = "$env:ProgramData\slicer.org\3D Slicer 5.12.4\Slicer.exe"
Start-Process $exe -Wait -WindowStyle Hidden -ArgumentList '--testing --no-splash --additional-module-paths MedAnnotator --python-script tests/slicer_registration.py'
$env:MA_TEST_REOPEN = '1'
try {
    Start-Process $exe -Wait -WindowStyle Hidden -ArgumentList '--testing --keep-temporary-settings --no-splash --python-script tests/slicer_registration.py'
} finally { Remove-Item Env:MA_TEST_REOPEN }
```

检查 `register-result.txt` 和 `reopen-result.txt` 是否以 `PASS` 结束。测试直接操作 Slicer 确认框，覆盖取消、保留原有路径、识别另一副本、重复添加和重新打开。上表预览版结果来自模块测试。新版启动器实测版本为 5.10.0 和 5.12.4。

## 独立测试

在项目根目录执行。需要 Python 和 NumPy。只有生成网页或检查网页是否与源文档一致时才需要 `markdown-it-py`。

```shell
python -m unittest discover -s tests -p "test_*.py"
python tools/parse_examples.py
python tools/build_docs.py --check
```

运行 `python tools/make_examples.py` 可主动重建合成影像和标注示例，会覆盖 `MedAnnotator/Resources/Examples` 里的练习文件。常规测试仅在临时目录重建并对照，不会覆盖原练习。不要把本地数据放进练习目录。

## Slicer 内测试

Windows 上可在 PowerShell 执行。装有多个版本时请明确指定程序路径。

```powershell
.\tests\Run-SlicerTests.ps1 -Slicer "$env:ProgramData\slicer.org\3D Slicer 5.12.4\Slicer.exe"
.\Start-MedAnnotator.cmd --check
```

第一条命令将日志写入 `.work/slicer-results.txt`，可加 `-Headless` 跳过界面测试。第二条命令验证解压后的发行目录，写入 `MedAnnotator-check.txt`。其他平台可在项目根目录用 Slicer 可执行文件加 `--testing --no-splash --disable-settings --ignore-slicerrc --additional-module-paths MedAnnotator --python-script tests/run_slicer.py`。有主窗口的离屏测试仍可能需要显示环境。

**务必使用单独的测试进程。** 场景测试可能清空数据，不要把脚本粘贴到正在标注的会话中。将测试入口换成 `tools/capture_guides.py` 可从练习生成界面截图，检查文件在 `.work/screens`。

## 打包验证

- 在项目根目录运行 `python tools/package.py`，校验合成练习，再按文件清单在 `dist` 下生成 ZIP 和 SHA-256。解压到新目录验证启动脚本，并测试路径中的空格和中文。
- 按 [Slicer 扩展构建流程](https://slicer.readthedocs.io/en/latest/developer_guide/extensions.html)使用根目录的 `CMakeLists.txt`。扩展名为 `MedAnnotator`，仅依赖内置模块。纯 Python 扩展的 CMake 打包不涵盖从源码完整编译 Slicer。
- 验证可信的 Windows 扩展 ZIP 时，新建临时工作目录，把 `MEDANNOTATOR_TEST_PACKAGE` 设为包的绝对路径。用 `--testing --disable-settings --ignore-slicerrc --python-script <tests/install_extension.py 的绝对路径>` 启动独立 Slicer。脚本指定临时设置和安装目录，检查模块注册。查看 `extension-result.txt`。
- 将 `module-path.txt` 中的路径写入 `MEDANNOTATOR_INSTALLED_DIR`，在另一个独立测试进程中将该路径传给 `--additional-module-paths`，脚本指定 `tests/check_installed.py`，查看 `installed-result.txt`。这样可以核对未加载源码目录时，安装后的代码、帮助页和练习能否正常使用。

## 人工验收

在模板编辑器里为全图或实例点组启用逐点状态。分别记录四种状态，确认估点后的下一点恢复正常模式。把有坐标的点改为无坐标时，先取消再确认，撤销并核对标签。保存完成包并回读。检查待标点能否阻止完成、视野外点是否省略坐标，以及两个实例上的同名点能否各自保存状态。

在两种语言下尝试[六类任务](quickstart.md)。重点核对重叠框选择、移动与缩放，三个切片窗的定位、控件与联动，分割撤销，关键点漏标，草稿回读和完成导出。确认原图未变，且不能在另一份影像上误读标注包。示例统计见[标注包解析](format.md#fixtures)。
