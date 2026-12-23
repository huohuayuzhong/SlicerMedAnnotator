# MedAnnotator 影像标注插件

[English](README.md) · [启动插件](#启动插件) · [六类任务快速上手](docs/zh/quickstart.md) · [完整功能列表](docs/zh/reference.md) · [标注包解析](docs/zh/format.md) · [中英文打印指南](docs/MedAnnotator-Guide.docx)

在 [3D Slicer](https://www.slicer.org/) 中为 CT、MR 和 DR 影像做全图分类、检测框、分割和关键点连线。中英文工作区可以逐个编辑实例属性，检查漏标，并将任务和模板一同导出。

## 为什么开发 MedAnnotator

我们希望医生在阅片时就能把判断记在对应的影像、框或关键点上。这样，团队在复核标注或整理训练集时，就不用再拿着表格逐个核对目标编号。

**一张 CT 上有两个肺结节，哪个有毛刺？** 全图标了「可见目标」，还得记录每个结节的特征。用内置的[肺部 CT 模板](MedAnnotator/Resources/Templates/02_lung.json)，可以给右上叶的实性结节同时勾选「分叶」和「毛刺」，再把另一个标为左下叶磨玻璃结节。[切换选中的框](docs/zh/quickstart.md#box)，就能分别查看和修改各自的肺叶、密度、形态和备注。

**胸片既模糊又没拍全，为什么还要保留？** 做图像质控时，这些缺陷本身就是模型要学的内容。可以在[自定义模板](docs/zh/reference.md#templates)中单独记录投照方向（AP 或 PA），再同时勾选「运动模糊」和「范围不全」。启用[逐点状态](docs/zh/reference.md#landmarks)后，肋膈角被截掉就选「视野外」，在视野内却被遮挡、连位置也无法估计时选「无法定位」。这两种情况[只记状态](docs/zh/format.md#templates)，清楚的点和估点都保留坐标。质检时，漏标的点仍会触发提醒。

**一张片子没有框，就能当阴性样本吗？** 医生可能已经看完整张片子，也可能还没来得及画框。确认没发现目标时，在[全图分类](docs/zh/reference.md#classify)里选「未见目标」，拿不准时选「不确定」，没标完就存草稿。整理训练集时就能区分已确认的阴性样本和未完成的任务。

**十个目标都要画框，只有两个需要精细分割，怎么办？** 先画好十个框，再选中其中两个，分别在[原框内做分割](docs/zh/quickstart.md#mask)。掩膜、框和属性保存在同一个实例里，其余八个目标仍可用于检测训练。

![在合成 CT 上编辑两个检测框和各自的属性](MedAnnotator/Resources/Help/zh/box.png)

*练习 02。选中不同的框，左侧会显示各自的类别和属性。切片窗右下角可以定位、隐藏控件，或在拖动时联动其他切面。*

## 启动插件

**Windows 推荐方式**　先安装 [3D Slicer](https://download.slicer.org/)，推荐已实测的 **5.12.4**。

1. [下载项目 ZIP](https://github.com/huohuayuzhong/SlicerMedAnnotator/archive/refs/heads/main.zip)，将整个文件夹解压到可写目录。
2. 双击 **Start-MedAnnotator.cmd**。若出现选择窗口，选 3D Slicer 的桌面快捷方式或安装目录里的 **Slicer.exe**。打开成功后会记住手选路径。换版本时，把想用的快捷方式或程序拖到启动脚本上。无需设置环境变量或另装 Python。
3. 点 **练习 → 02 → 查看示例**，切换 #01 和 #02，观察属性变化。再用 **开始练习** 自己画框。若显示英文，点 **中文** 即可切换。

**以后从 Slicer 直接打开**　Windows 下将整个解压目录放在固定位置，双击 **Add-to-Slicer.cmd**。核对版本和目录，点 **是** 将模块加入当前 Slicer 版本的附加模块路径。选 **否** 仅本次加载。以后直接打开同一版本的 Slicer，搜索 **MedAnnotator**。请保留完整解压目录，升级 Slicer 后若找不到模块，可重新添加。

**也可以完全不用脚本**　Windows、macOS 和 Linux 均可按照 [Slicer 官方说明](https://slicer.readthedocs.io/en/latest/developer_guide/extensions.html#run-slicer-with-your-custom-modules)，把内层的 `MedAnnotator/MedAnnotator.py` 拖入 Slicer 窗口，选择 **Add Python scripted modules to the application → OK**，勾选 **Additional module paths**，如有 **Enable developer mode** 可取消勾选，再点 **Yes**。也可在 **Edit → Application Settings → Modules → Additional module paths** 手工添加内层的 `MedAnnotator` 文件夹并重启。移除手工添加的路径并重启可停用。避免同时加载多份同名模块。

**Start-MedAnnotator.cmd** 仅为本次启动添加模块路径。以上方式均可在扩展目录收录前使用。自动查找顺序和实测限制见[测试说明](docs/zh/testing.md)。

## 插件功能

扩展包含一个 **MedAnnotator** 模块。它将 Slicer 的 Markups 和 Segment Editor 与全图、实例属性表单放在同一工作区。

**1.6.1 新增**　影像列表可看哪些文件已打开、未保存、已存草稿或已完成。标关键点时，单击落点，左键拖动调窗。用 Slicer 工具栏调窗时会暂停标注，点“返回标注”继续。单帧影像可点“反色”切换黑白显示。[查看调窗与反色](docs/zh/reference.md#display)

| 标注任务 | 练习和功能 |
| --- | --- |
| 全图分类 | [MR 序列分类](docs/zh/quickstart.md#mr)，可配置单选、多选、数值和可选备注。 |
| 实例检测 | [CT 三视图画框](docs/zh/quickstart.md#box)或[单帧 DR 检测](docs/zh/quickstart.md#drbox)，可逐框设置类别和专属属性。 |
| 批量复核 | [从文件夹或 ZIP 配对单帧平片与预标注](docs/zh/reference.md#batch)，逐例检查并从原结果目录续标。 |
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

保存草稿或完成导出时，插件会在标注包中附带本地统计。进入 **帮助 → 操作统计**，拖入原始标注包，查看打开与保存时间、前台与操作时长、总步数、有效步数和分割改动，或导出 CSV。[查看统计口径](docs/zh/format.md#activity)。

MedAnnotator 用于本地研究标注。操作统计不包含操作者身份、鼠标轨迹和键盘内容。插件不会自动上传数据，也不依赖在线推理或运行时下载。教程全部使用合成体模。显示预设和完整性检查无法确认医学标注是否准确。请妥善保管真实标注包、截图及备注。

[反馈问题](https://github.com/huohuayuzhong/SlicerMedAnnotator/issues)时，请尽量用 **练习** 中的体模复现，并提供操作系统、Slicer 版本与步骤。公开问题和代码提交中请勿附带患者信息。详见[贡献说明](CONTRIBUTING.md#中文)。

**联系邮箱**　huangyechong@sensecare.com

**开源协议**　[Apache License 2.0](LICENSE.txt) · MedAnnotator 1.6.1
