# Annotation bundle format v1

Use the **Python reader** first. A bundle records labels, geometry, a template and optional instance masks. Keep the scalar source image separately. Do not use an empty box list to infer a negative class or use a draft as a finished label.

<a id="run"></a>
## Validate a bundle in a terminal

Run these commands from the extracted repository root with Python and NumPy. Slicer is optional for parsing. The last command requires a new output directory and streams one full-grid binary NIfTI per mask.

```shell
python tools/parse_examples.py
python tools/read_annotation.py MedAnnotator/Resources/Examples/CT.medanno.zip
python tools/read_annotation.py MedAnnotator/Resources/Examples/CT.medanno.zip --full-masks masks-out
```

`tools/parse_examples.py path.medanno.zip` prints derived JSON including free text, class names, connected edges, box centers and mask paths. Keep that output private. The derived JSON has different keys from the original manifest. To open a sample in Slicer use [Practice](quickstart.md) to generate its matching image.

<a id="contents"></a>
## Archive and manifest

A **.medanno.zip** is an unencrypted ZIP with `annotations.json` in UTF-8 at the root and one `masks/<instance-id>.nii.gz` for each non-null mask. There are no source pixels or DICOM headers. Free text, geometry and fingerprints can still be sensitive. Read only expected entries. Reject unexpected, duplicate, corrupt or oversized members.

| Root field | Interpretation |
| --- | --- |
| format | Literal `medannotator.case/v1`. Reject unknown versions. |
| status | `draft` permits omissions. `complete` must pass structural and completeness checks. The reader computes `issues` at load time. |
| modality | `CT`, `MR`, `DX` for radiographs, or `ANY`. |
| template | Embedded `medannotator.template/v1` definition as used for this case. Do not substitute a newer definition with the same name. |
| image | `size_ijk`, `ijk_to_ras` and `sha256`. Use all three to check the paired volume. |
| image_values | Map from image field ID to the recorded value. |
| instances | Array of objects with independent classes, attributes, boxes, masks and landmark sets. |
| points | Map from image landmark ID to continuous [i, j, k] coordinates. |
| curves | Image-level polylines, each with `id`, `name` and ordered `points_ijk` vertices. |

### A real instance from the synthetic CT example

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

Use `id`, a unique 32-character lowercase hexadecimal string, to join annotations to masks within a case. `number` is the positive display number. `name` can be empty. Resolve `class_id` in `template.classes`. For an instance without a box or mask the corresponding field is JSON `null`. A completed instance requires at least one spatial annotation. Different instances can overlap.

<a id="templates"></a>
## Labels and connections

- Match `image_values` to `template.image_fields` and `instances[].values` to `template.instance_fields`. Optional `classes` restricts a field to listed class IDs. Missing fields have no key. An omitted field does not mean zero or false.
- A `choice` stores one option ID. A `multi` stores a nonempty list of distinct option IDs. A `text` stores a string of up to 500 characters. A `number` stores a finite number in the declared unit with optional `min` and `max`. Fields default to optional.
- Image points refer to `template.landmarks.points`. Instance points use `template.instance_landmarks.points` when present. Points default to required. Use each scope’s `edges` array of ID pairs, retaining only pairs whose endpoints exist in that scope. Do not connect landmarks across instances.
- Polylines are independent of landmark IDs and contain 2–10,000 vertices. Preserve order. Resolve display labels using IDs, independently of the current interface language. Class colors and window presets are presentation settings.

**Optional landmark status convention (1.4+)** uses the existing v1 format. A point opts in only when `required` is `false` and its scope has a required single-choice field named `status_<point ID>` with exactly these four option IDs. Read `image_values` for image points and the instance’s `values` for instance points. Each status occupies one of the 48 fields per scope. The point ID can contain up to 57 characters. Older clients expose ordinary fields and require manual cross-checks.

| Status | Coordinate in the same scope’s points map | Meaning |
| --- | --- | --- |
| `visible` | Required | Directly localized |
| `estimated` | Required | Inferred from visible cues |
| `out_of_fov` | Omit key | Confirmed outside the field of view |
| `unlocalizable` | Omit key | Insufficient evidence to place the point |

A missing status is pending and allowed in a draft. Completion checks every decision against coordinate presence. Omit the coordinate key entirely for unplaced landmarks. Avoid zero or border placeholders. Other landmarks keep their existing `required` rules.

<a id="geometry"></a>
## Coordinates and box math

**IJK uses zero-based voxel centers. NumPy uses [K, J, I].** Single-frame data retains a K dimension of one. Use the full 4×4 matrix, including orientation, origin and spacing. Multiply the homogeneous column vector `[i,j,k,1]` by `image.ijk_to_ras` to obtain RAS in mm. For LPS, negate the first two RAS components. Coordinates can be fractional and extend to the voxel edges from −0.5 through size − 0.5. A singleton axis uses 0.

**Boxes use integer half-open intervals** `[min_ijk, max_ijk_exclusive)` on each axis. In NumPy use `array[k0:k1, j0:j1, i0:i1]`. Size is `hi − lo`, center is `(lo + hi − 1) / 2`. Physical corners use `lo − 0.5` and `hi − 0.5`. Transform all eight corners before computing world bounds. The editor uses inclusive one-based bounds, so its start is `lo + 1` and its end is `hi`.

`slice_axis` is `null` for 3D, or 0, 1, 2 for a 2D box whose extent is one voxel along I, J or K respectively. For single-frame DR use 2 with K bounds [0, 1). Never assume that a 2D box always lies in an axial anatomical plane.

For the CT instance above the array slice is `[26:35,140:173,219:253]`, shape (9, 33, 34), center IJK (235.5, 156, 30) and RAS (64.175, 23.8, 0) mm.

<a id="masks"></a>
## Restore cropped masks

Each mask is a tightly cropped, gzip-compressed NIfTI-1 file, little-endian `uint8` with values 0/1. Data begins at byte 352 after decompression. The header uses sform code 1, qform code 0 and mm. Its affine is the source matrix times a voxel translation by `start_ijk`. The SHA-256 covers the contiguous binary payload only, ordered KJI with I varying fastest. Check `voxel_count` against the number of nonzero voxels.

Paste the crop at its own `start_ijk`, using its own `size_ijk`. The box can differ from the mask. The CT example starts at (226, 146, 27), has NumPy shape (7, 17, 21) and contains 1,623 foreground voxels. Preserve overlapping masks independently. Libraries such as NiBabel normally expose IJK arrays, so check axis order before transposing.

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

`Bundle.verify()` validates the archive and reads all masks. `reader.mask(obj)` returns a start and a cropped KJI array or `None`. `full_mask` allocates the full grid. For large data operate on crops or use the streaming CLI.

<a id="pairing"></a>
## Verify the image pair

The image digest is SHA-256 over the ASCII NumPy `dtype.str` immediately followed by the uncompressed pixel bytes in C order, slice by slice. Hash the same scalar values Slicer loaded, before windowing or casting. A file hash is different. Match all three dimensions exactly and each matrix element within absolute tolerance 1e−5. If a transformed copy was used, pair against the saved corrected image.

```python
from tools.read_annotation import Bundle
from MedAnnotatorLib.geometry import Geometry

def validate_pair(path, pixels_kji, ijk_to_ras):
    geometry = Geometry(pixels_kji.shape[::-1], ijk_to_ras)
    with Bundle(path, expected=geometry.describe(pixels_kji)) as reader:
        return reader.verify()
```

Without `expected` the reader checks internal integrity only. Select complete cases explicitly in dataset code. Integrity checks cannot establish clinical correctness. The manifest limit is 16 MiB, standalone template limit 1 MiB, per-crop limit 512 MiB and aggregate uncompressed mask limit 2 GiB. Cases support up to 2,048 instances and 512 free paths.

<a id="fixtures"></a>
## Expected reader results

| Case | Status | Boxes | Masks | Points | Edges | Paths | Issues |
| --- | --- | --- | --- | --- | --- | --- | --- |
| MR | complete | 0 | 0 | 0 | 0 | 0 | 0 |
| CTBoxes | complete | 2 | 0 | 0 | 0 | 0 | 0 |
| DRBox | complete | 1 | 0 | 0 | 0 | 0 | 0 |
| CT | complete | 2 | 1 | 0 | 0 | 0 | 0 |
| DR | complete | 0 | 0 | 6 | 4 | 0 | 0 |
| Axes | complete | 2 | 0 | 8 | 4 | 1 | 0 |
| DRDraft | draft | 0 | 0 | 5 | 3 | 0 | 1 |

[Source reader](../../tools/read_annotation.py) · [Derived JSON example](../../tools/parse_examples.py) · [Field validation](../../MedAnnotator/MedAnnotatorLib/model.py) · [Feature reference](reference.md)
