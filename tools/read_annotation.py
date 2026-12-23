"""Portable MedAnnotator bundle reader and optional full-grid NIfTI export.

Requires Python and NumPy. No Slicer scene or patient data needed.
"""
import argparse
import gzip
import json
from pathlib import Path
import sys
import zipfile
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "MedAnnotator"))
from MedAnnotatorLib.bundle import Bundle, nifti_header
from MedAnnotatorLib.geometry import slices_for


def full_mask(reader, instance):
    """Return a 0/1 uint8 array aligned to the source in K,J,I order, or None."""
    crop = reader.mask(instance)
    if crop is None:
        return None
    start, values = crop
    out = np.zeros(reader.geometry.size[::-1], dtype=np.uint8)
    out[slices_for(start, values.shape[::-1])] = values
    return out


def write_full_mask(path, reader, instance):
    """Stream K planes to bound memory even for thin masks in large volumes."""
    crop = reader.mask(instance)
    if crop is None:
        return
    (i, j, k), values = crop
    n, m, depth = reader.geometry.size
    plane = np.zeros((m, n), dtype=np.uint8)
    height, width = values.shape[1:]
    with path.open("xb") as file, gzip.GzipFile(filename="", mode="wb", fileobj=file,
                                                compresslevel=3, mtime=0) as out:
        out.write(nifti_header(reader.geometry.size, reader.geometry.matrix))
        for z in range(depth):
            if k <= z < k+len(values):
                plane[j:j+height, i:i+width] = values[z-k]
            elif z == k+len(values):
                plane.fill(0)
            out.write(memoryview(plane).cast("B"))


def describe(reader):
    doc = reader.case
    return {"template_id": doc["template"]["id"], "status": doc["status"], "modality": doc["modality"],
            "size_ijk": doc["image"]["size_ijk"], "instances": len(doc["instances"]),
            "masks": sum(obj["mask"] is not None for obj in doc["instances"]),
            "keypoints": len(doc["points"]) + sum(len(o["points"]) for o in doc["instances"]),
            "polylines": len(doc["curves"]), "issues": len(reader.issues), "activity": reader.activity}


def main():
    parser = argparse.ArgumentParser(description="Validate a bundle or export full-size NIfTI masks. 校验标注包或导出完整 NIfTI 掩膜。")
    parser.add_argument("package", type=Path)
    parser.add_argument("--full-masks", type=Path, help="Create a new directory for binary masks. 创建目录，逐实例输出二值掩膜。")
    args = parser.parse_args()
    try:
        with Bundle(args.package) as reader:
            reader.verify()
            print(json.dumps(describe(reader), ensure_ascii=False, indent=2))
            if args.full_masks:
                args.full_masks.mkdir(parents=True, exist_ok=False)
                for obj in reader.case["instances"]:
                    if obj["mask"]:
                        write_full_mask(args.full_masks / (obj["id"] + ".nii.gz"), reader, obj)
    except (ValueError, OSError, EOFError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
