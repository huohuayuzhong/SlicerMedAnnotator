# 标注包格式 v1 与算法解析

建议先运行 **Python 读取器**。一份标注包记录标签、图像几何信息、模板和可选的实例掩膜。原始灰度影像需另行保管。不要从空框列表推断阴性，也不要把草稿直接当作完成标签。

<a id="run"></a>
## 在命令行检查标注包

在解压后的项目根目录运行下列命令。解析只需 Python 和 NumPy，可脱离 Slicer 使用。最后一条命令要求输出目录尚不存在，会逐层写入每个实例的全尺寸二值 NIfTI。

```shell
python tools/parse_examples.py
python tools/read_annotation.py MedAnnotator/Resources/Examples/CT.medanno.zip
python tools/read_annotation.py MedAnnotator/Resources/Examples/CT.medanno.zip --full-masks masks-out
```

`python tools/parse_examples.py path.medanno.zip` 可打印包含自由文本、类别名称、已连接的边、框中心和掩膜路径的派生 JSON。请妥善保管输出。派生 JSON 和包内清单的字段有区别。在 Slicer 里打开示例时，请用[练习](quickstart.md)生成与之匹配的影像。

<a id="contents"></a>
## 压缩包与清单

**.medanno.zip** 是未加密的 ZIP。根目录的 `annotations.json` 使用 UTF-8 编码。每个非空掩膜对应 `masks/<实例ID>.nii.gz`。包里没有源图像像素和 DICOM 头。自由文本、几何信息和指纹仍可能敏感。只读预期条目，拒绝额外、重复、损坏或超限的文件。

| 根字段 | 解释 |
| --- | --- |
| format | 固定为 `medannotator.case/v1`。遇到未知版本应停止解析。 |
| status | `draft` 允许缺项，`complete` 通过了结构和完整性检查。`issues` 由读取器在加载时计算。 |
| modality | `CT`、`MR`、平片对应的 `DX` 或 `ANY`。 |
| template | 标注当时的 `medannotator.template/v1` 模板完整快照。不要直接替换成同名的新版本。 |
| image | 含 `size_ijk`、`ijk_to_ras` 和 `sha256`，三者共同校验影像配对。 |
| image_values | 全图字段 ID 到所填值的映射。 |
| instances | 实例数组，每个实例各有类别、属性、框、掩膜和关键点。 |
| points | 全图关键点 ID 到连续坐标 [i, j, k] 的映射。 |
| curves | 全图自由折线，每条含 `id`、`name` 和按顺序排列的 `points_ijk` 顶点。 |

### 取自合成 CT 示例的完整实例

```json
{
  "id": "110ce3775d6b5102a5d70af0fd025afc",
  "number": 1,
  "class_id": "nodule",
  "name": "",
  "values": {"lobe": "unsure", "density": "unsure"},
  "box": {
    "min_ijk": [219, 140, 26],
    "max_ijk_exclusive": [253, 173, 35],
    "slice_axis": null
  },
  "points": {},
  "mask": {
    "start_ijk": [226, 146, 27],
    "size_ijk": [21, 17, 7],
    "voxel_count": 1623,
    "sha256": "078c4376976efcb7d5fd399a9644a0b8a40901e19083284c7ba530591c03f968"
  }
}
```

在同一个标注包内，用唯一的 32 位小写十六进制 `id` 关联实例与掩膜。`number` 是界面中的正整数编号，`name` 允许为空。用 `class_id` 在 `template.classes` 中查类别。无框或无掩膜时，相应字段为 JSON `null`。完成稿中的每个实例至少有一种空间标注。实例之间允许重叠。

<a id="templates"></a>
## 字段值和连线关系

- `image_values` 对应 `template.image_fields`，`instances[].values` 对应 `template.instance_fields`。字段中的可选 `classes` 可限定适用的类别 ID。未填字段没有对应键，不能默认当作 0 或假。
- `choice` 保存一个选项 ID。`multi` 保存非空、不重复的选项 ID 列表。`text` 保存最多 500 个字符。`number` 保存有限数值，单位见字段定义，可设 `min` 和 `max`。字段默认选填。
- 全图关键点查 `template.landmarks.points`。实例关键点查可选的 `template.instance_landmarks.points`。点默认必标。分别读取每个范围内的 `edges` 点 ID 对，只连接两端都存在的点。不能跨实例连接同名点。
- 自由线与模板点 ID 独立，包含 2 至 10,000 个顶点。请保留原始顺序。中英文界面都用相同的 ID 解析标签。类别颜色和窗宽窗位预设仅用于显示。

**可选的点位状态约定（1.4 起）**　仍使用 v1。仅当点的 `required` 为 `false`，且同一范围存在必填单选字段 `status_<点ID>`，选项 ID 恰为以下四项时启用。全图读取 `image_values`，实例读取对应 `values`。点位本身允许无坐标，每个状态字段占用同组 48 个属性名额中的一个。点 ID 最长 57 个字符。旧版显示普通字段，需手动设置并另行核查。

| 状态值 | 同范围 points 中的坐标 | 含义 |
| --- | --- | --- |
| `visible` | 必须有 | 清楚，可直接定位 |
| `estimated` | 必须有 | 根据可见线索估计 |
| `out_of_fov` | 键须省略 | 确认目标在视野外 |
| `unlocalizable` | 键须省略 | 缺少可靠定位依据 |

草稿可以缺少状态。完成时逐点核对状态和坐标。无坐标时省略整个键，禁止填零或边界点。未启用的点仍按原 `required` 规则校验。

<a id="geometry"></a>
## 坐标、数组顺序与框的边界

**IJK 从 0 开始，整数坐标表示体素中心。NumPy 的数组顺序为 [K, J, I]。** 单帧图像也保留长度为 1 的 K 维。使用包含方向、原点和间距的完整 4×4 矩阵。将 `image.ijk_to_ras` 左乘齐次列向量 `[i,j,k,1]`，得到单位为毫米的 RAS 坐标。转换为 LPS 时把 R、A 两个坐标取负。点坐标允许小数，范围可到体素边界，即 −0.5 至该轴长度减 0.5。长度为 1 的轴取 0。

**框使用整数左闭右开区间** `[min_ijk, max_ijk_exclusive)`。NumPy 切片写作 `array[k0:k1, j0:j1, i0:i1]`。体素尺寸为 `hi − lo`，中心为 `(lo + hi − 1) / 2`。物理外边界取 `lo − 0.5` 和 `hi − 0.5`。求世界坐标下的外接框前须先变换全部八个角点。调框界面从 1 起算且包含终点，对应的起点为 `lo + 1`，终点为 `hi`。

三维框的 `slice_axis` 为 `null`。二维框取 0、1、2，分别表示沿 I、J、K 轴只占一层。单帧 DR 固定为 2，K 轴范围是 [0, 1)。不能假设所有二维框都在解剖轴位。

以上 CT 实例对应的切片是 `[26:35,140:173,219:253]`，形状为 (9, 33, 34)，中心 IJK 为 (235.5, 156, 30)，RAS 为 (64.175, 23.8, 0) 毫米。

<a id="masks"></a>
## 将裁剪掩膜还原到原图

掩膜是紧贴前景裁剪的 gzip 压缩 NIfTI-1，小端 `uint8`，值为 0 或 1。解压后数据从第 352 字节偏移处开始。头部 sform 编码为 1，qform 编码为 0，单位为毫米。掩膜仿射矩阵等于原图矩阵右乘以 `start_ijk` 为位移的体素平移矩阵。SHA-256 只计算按 KJI 连续排列的二值数据，I 变化最快。用非零体素数核对 `voxel_count`。

还原时用掩膜自己的 `start_ijk` 和 `size_ijk`。检测框的范围可能与掩膜不同。CT 示例的掩膜起点为 (226, 146, 27)，NumPy 形状为 (7, 17, 21)，前景为 1,623 个体素。逐实例保留重叠掩膜。NiBabel 等库通常按 IJK 返回数组，转置前先确认维度顺序。

```python
from pathlib import Path
from tools.read_annotation import Bundle, full_mask
from tools.parse_examples import box_info, connected

file = Path("MedAnnotator/Resources/Examples/CT.medanno.zip")
with Bundle(file) as reader:
    doc = reader.verify()
    if doc["status"] != "complete":
        raise ValueError(reader.issues)
    template = doc["template"]
    image_edges = connected(template["landmarks"], doc["points"])
    for obj in doc["instances"]:
        box = box_info(obj["box"], reader.geometry)
        edges = connected(template.get("instance_landmarks", {}), obj["points"])
        crop = reader.mask(obj)
        if crop is not None:
            (i, j, k), data = crop
            print(obj["id"], (i, j, k), data.shape, int(data.sum()))
        mask = full_mask(reader, obj)
        if mask is not None:
            assert mask.shape == tuple(doc["image"]["size_ijk"][::-1])
            assert int(mask.sum()) == obj["mask"]["voxel_count"]
```

`Bundle.verify()` 校验整个包，并读取全部掩膜。`reader.mask(obj)` 返回起点和裁剪后的 KJI 数组，或返回 `None`。`full_mask` 会分配整幅图大小的数组。大数据可直接使用裁剪块，或用命令行逐层导出。

<a id="pairing"></a>
## 校验原影像是否匹配

影像摘要按顺序将 NumPy 的 `dtype.str` 编为 ASCII，再把按 C 顺序逐层排列的未压缩像素字节送入同一个 SHA-256。使用与 Slicer 实际加载值一致的标量数组，不要事先调窗或转换数据类型。原文件的哈希不能代替像素摘要。维度必须完全一致，矩阵各元素的绝对误差上限为 1e−5。用过校正副本的标注请配对已保存的校正影像。

```python
from tools.read_annotation import Bundle
from MedAnnotatorLib.geometry import Geometry

def validate_pair(path, pixels_kji, ijk_to_ras):
    geometry = Geometry(pixels_kji.shape[::-1], ijk_to_ras)
    with Bundle(path, expected=geometry.describe(pixels_kji)) as reader:
        return reader.verify()
```

未传入 `expected` 时只校验包内一致性。制作数据集时请显式筛选完成稿。完整性检查无法判断医学标注是否准确。清单上限 16 MiB，独立模板上限 1 MiB，单个掩膜裁剪块上限 512 MiB，全部掩膜解压后的数据上限 2 GiB。每个任务最多 2,048 个实例、512 条自由线。

<a id="fixtures"></a>
## 七份示例的预期解析结果

| 示例 | 状态 | 框 | 掩膜 | 关键点 | 连线 | 自由线 | 缺项 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| MR | complete | 0 | 0 | 0 | 0 | 0 | 0 |
| CTBoxes | complete | 2 | 0 | 0 | 0 | 0 | 0 |
| DRBox | complete | 1 | 0 | 0 | 0 | 0 | 0 |
| CT | complete | 2 | 1 | 0 | 0 | 0 | 0 |
| DR | complete | 0 | 0 | 6 | 4 | 0 | 0 |
| Axes | complete | 2 | 0 | 8 | 4 | 1 | 0 |
| DRDraft | draft | 0 | 0 | 5 | 3 | 0 | 1 |

[读取器源码](../../tools/read_annotation.py) · [派生 JSON 示例](../../tools/parse_examples.py) · [字段校验](../../MedAnnotator/MedAnnotatorLib/model.py) · [完整功能列表](reference.md)
