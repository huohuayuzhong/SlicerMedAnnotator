# MedAnnotator 影像标注插件

[English](README.md) · [六类任务快速上手](docs/zh/quickstart.md) · [完整功能列表](docs/zh/reference.md) · [标注包解析](docs/zh/format.md) · [中英文打印指南](docs/MedAnnotator-Guide.docx)

在 [3D Slicer](https://www.slicer.org/) 中为 CT、MR 和 DR 影像做全图分类、检测框、分割和关键点连线。中英文工作区可以逐个编辑实例属性，检查漏标，并将任务和模板一同导出。

模板可为每个点启用状态。直接单击记为正常，估点保留坐标，视野外和无法定位只保留状态。详见[状态与坐标规则](docs/zh/format.md)。

![在合成 CT 上编辑两个检测框和各自的属性](MedAnnotator/Resources/Help/zh/box.png)

*练习 02。选中不同的框，左侧会显示各自的类别和属性。切片窗右下角可以定位、隐藏控件，或在拖动时联动其他切面。*

## 启动插件

**Windows 推荐方式**　先安装 [3D Slicer](https://download.slicer.org/)，推荐已实测的 **5.12.4**。

1. [下载项目 ZIP](https://github.com/huohuayuzhong/SlicerMedAnnotator/archive/refs/heads/main.zip)，将整个文件夹解压到可写目录。
2. 双击解压目录中的 **Start-MedAnnotator.cmd**。如果 Slicer 装在其他目录，可以把 **Slicer.exe** 拖到启动脚本上。无须另装 Python 或其他 Slicer 插件。
3. 点 **练习 → 02 → 查看示例**，切换 #01 和 #02，观察属性变化。再用 **开始练习** 自己画框。若显示英文，点 **中文** 即可切换。

**作为常驻模块加载**　Windows、macOS 和 Linux 均可按 Slicer 的模块方式加载。解压项目后进入 Slicer 的应用设置，在 **Modules → Additional module paths** 添加内层的 `MedAnnotator` 文件夹，该文件夹里有 `MedAnnotator.py`。重启 Slicer，选择 **Segmentation → MedAnnotator**。移除该路径并重启可停用。请避免同时加载多份同名模块。

Windows 启动脚本仅为本次运行添加模块路径。两种方式都可以在扩展目录收录前使用。各版本实测情况与限制见[测试说明](docs/zh/testing.md)。

## 插件功能

扩展包含一个 **MedAnnotator** 模块。它将 Slicer 的 Markups 和 Segment Editor 与全图、实例属性表单放在同一工作区。

| 标注任务 | 练习和功能 |
| --- | --- |
| 全图分类 | [MR 序列分类](docs/zh/quickstart.md#mr)，可配置单选、多选、数值和可选备注。 |
| 实例检测 | [CT 三视图画框](docs/zh/quickstart.md#box)或[单帧 DR 检测](docs/zh/quickstart.md#drbox)，可逐框设置类别和专属属性。 |
| 实例分割 | [框内阈值与点选种子](docs/zh/quickstart.md#mask)，用原生工具修正，可分别保留重叠掩膜。 |
| 关键点与骨架线 | [漏标提醒和补标](docs/zh/quickstart.md#points)、自动连线、[逐实例标长短轴](docs/zh/quickstart.md#axes)与自由线。 |
| 模板配置 | [编辑和分享 JSON 模板](docs/zh/reference.md#templates)。七种内置模板在两种界面中使用相同 ID。 |

![合成 CT 上的实例掩膜与按需开启的三维预览](MedAnnotator/Resources/Help/zh/mask.png)

## 保存、质检和交付

- 点 **打开** 或 **DICOM** 载入灰度影像，核对当前模板后开始标注。**存草稿** 允许缺项，**质检** 会提示漏标，**完成导出** 写出完成稿。
- 将配对影像和 `.medanno.zip` 放在一起保管。续标时先打开原影像，再点 **读标注**。如果创建了校正副本，要单独保存该副本。清空场景或退出前请先保存。
- 标注包内含模板快照、图像几何和像素指纹、分类与空间标注以及裁剪后的 NIfTI 掩膜。原始像素另行保存。可使用[独立 Python 读取器](tools/read_annotation.py)和 NumPy 做验证并导出全尺寸掩膜。

```shell
python tools/parse_examples.py
python tools/read_annotation.py MedAnnotator/Resources/Examples/CT.medanno.zip
```

## 隐私和使用范围

MedAnnotator 用于本地研究标注，未加入遥测、在线推理、自动上传或运行时下载依赖。教程全部使用合成体模。显示预设和完整性检查无法确认医学标注是否准确。请妥善保管真实标注包、截图及备注。

[反馈问题](https://github.com/huohuayuzhong/SlicerMedAnnotator/issues)时，请尽量用 **练习** 中的体模复现，并提供操作系统、Slicer 版本与步骤。公开问题和代码提交中请勿附带患者信息。详见[贡献说明](CONTRIBUTING.md#中文)。

**联系邮箱**　huangyechong@sensecare.com

**开源协议**　[Apache License 2.0](LICENSE.txt) · MedAnnotator 1.4.0
