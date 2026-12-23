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

<a id="batch-input"></a>
## Batch inputs and saved results

- Use one single-frame grayscale CR, DX or DR DICOM per `.dcm` file. The batch reader accepts 8 or 16 allocated bits, MONOCHROME1 or MONOCHROME2 and positive Pixel Spacing or Imager Pixel Spacing. It uses identity axes and zero origin when orientation and position are absent. Check orientation against the original image.
- Use unique case IDs of 1–128 letters, digits, underscores, hyphens or dots. Avoid leading or trailing dots. Matching ignores case. Place masks next to the image. The reader checks for an exact name first, then a unique ID followed by an underscore and a group name. It reports ambiguous matches. Each input file is limited to 128 MiB.
- A `.seg.nrrd` must hold an embedded 3D scalar label map with one slice on the full image grid, LPS space and raw or gzip data. Use unsigned 8-bit or 16-bit labels. Specify the endianness for 16-bit labels. Size, spacing, origin and orientation must match. Export groups with overlaps to separate files. The reader never resizes masks to force a match.
- Set each `SegmentN_Name` to a template class ID, or to a unique original class name in the JSON. The display translation may differ. Use a distinct positive `SegmentN_LabelValue` per segment in the file and layer 0. Background is 0.
- [Review the batch](reference.md#batch) and save one `<case>_<template-id>.medanno.zip` per case and template. A matched pre-annotation still needs review. Use the status inside the saved bundle to identify completed tasks. Display inversion and the mask filter leave the source image and mask values intact.

<a id="activity"></a>
## Local activity summaries

Select **Help → Activity** and drop the original `.medanno.zip` bundles into the offline page. Click a file name for its save history. Switch between task totals and the latest session. On-screen times are local. CSV contains both scopes, UTC timestamps and durations in milliseconds. You can omit file names from the CSV.

Since 1.5.0, saving a draft or exporting a completed task stores an optional UTF-8 JSON object in the ZIP archive comment (`ZipFile.comment`). The schema is `medannotator.activity/v1`. The nine manifest fields and archive member list are unchanged. Inside `with Bundle(path) as reader`, `reader.activity` is a validated dictionary or `None` for missing or invalid metadata. Original examples and legacy bundles have no activity history. Keep the original archive. Repacking or resaving with an older version may strip the comment.

### Offline export

```shell
python tools/export_activity.py result.medanno.zip
python tools/export_activity.py results -o activity.csv
python tools/export_activity.py results --all-saves -o snapshots.csv
```

The exporter uses the Python standard library. It accepts files or directories, searches directories recursively and prints a JSON array if no new CSV file is specified. By default it keeps the latest `saved_at` per `task_id` and breaks ties by `save_count`. Use `--all-saves` to inspect divergent copies of a shared draft. Do not sum cumulative values from multiple snapshots of the same task.

### Top-level fields

| Field | Meaning |
| --- | --- |
| `task_id` | Random ID for the task, retained across saves and reloads. It does not identify a person. |
| `first_opened_at`, `opened_at`, `saved_at` | First known opening, most recent opening and snapshot time immediately before writing. UTC strings with millisecond precision and a trailing Z. |
| `open_count`, `save_count` | Number of opens and successful saves through this snapshot. Selecting an already open task does not reopen it. Cancelled or failed saves do not increment the count. |
| `recent_saves` | Last 64 successful saves, oldest first. Each stores `opened_at`, `saved_at` and `status` (`draft` or `complete`). Older saves still contribute to totals. |
| `idle_timeout_ms` | 60000. A foreground action starts or renews a 60-second interval. Leaving the foreground ends it immediately. |
| `net_changed_voxels` | Symmetric difference between each opening and current instance mask, summed over instances in the latest session. |

### Counters in totals and session

`totals` covers all tracked sessions. `session` begins at task creation or import. Saving again does not reset the session. Time between closing and reopening is excluded. CSV uses unprefixed totals and `session_` columns.

| Counter | Meaning |
| --- | --- |
| `elapsed_ms` | Elapsed monotonic time while open, including background and idle time. On Windows the clock normally excludes standby and hibernation. |
| `window_active_ms` | Time with the task selected, the workbench open and the Slicer main window in front. Switching tasks, leaving the module or opening the DICOM browser pauses this clock. |
| `active_ms` | Estimated active time within foreground intervals. Excludes time before the first action, after 60 idle seconds and while focus is lost. Quiet reading can be underestimated. |
| `total_steps` | Recognized edits and interactions, including tool and tab selection, navigation, windowing and view clicks or drags. A stroke or drag counts once. Consecutive wheel events in a view merge within 250 ms. Automatic refresh, loading, saving and pointer hover add no steps. |
| `effective_steps` | Changes to labels, properties, boxes, points, paths, instances or masks, including successful undo and redo. Changes to the display and unchanged edits are excluded. |
| `undo_steps`, `redo_steps` | Subsets of effective steps recorded through workbench history commands. |
| `added_voxels`, `removed_voxels` | Foreground additions and removals per instance at each committed change. Deleting an instance removes its foreground. |
| `changed_voxels` | Cumulative sum of additions and removals. Repeated edits count each time. Overlapping instances are independent. |

Adding 100 voxels, erasing 20 and undoing the erasure yields 120 added, 20 removed, 140 cumulative changes and 100 net changes. Reloading and saving without edits starts a session with zero changes but preserves the 140 cumulative changes.

Only local counts are saved. The summary omits identities, raw input events, pointer paths and image paths. There is no upload. File names, timestamps and annotations may still be sensitive. Edits made in other modules may be reconciled as a single change. The counters are estimates for workflow analysis, not quality scores or tamper-proof audit logs.

The exporter reports `ok`, `no_activity`, `invalid_activity` or `invalid_bundle` in `result`. Unknown counts stay blank. To verify annotation content and masks use `tools/read_annotation.py` separately.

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
