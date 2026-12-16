"""Inspect the built-in examples or a local v1 case. Requires Python + NumPy only.

This is an example of derived training inputs. It never writes to the input, and
does not infer negative labels, skip drafts silently or combine instance masks.
"""
import argparse
import json
from pathlib import Path
import sys
import zipfile

if __package__:
    from .read_annotation import Bundle
else:
    from read_annotation import Bundle
from MedAnnotatorLib.demo import CASES

EXAMPLES = Path(__file__).resolve().parents[1] / "MedAnnotator" / "Resources" / "Examples"


def connected(spec, points):
    """Edges contain point IDs. Run separately for each image or instance."""
    return [[a, b] for a, b in spec.get("edges", []) if a in points and b in points]


def box_info(box, geometry):
    if box is None:
        return None
    lo, hi = box["min_ijk"], box["max_ijk_exclusive"]
    center = [(a + b - 1) / 2 for a, b in zip(lo, hi)]
    return {**box, "shape_kji": [b - a for a, b in zip(lo[::-1], hi[::-1])],
            "center_ijk": center, "center_ras_mm": geometry.ras(center)}


def parse_case(path, expected=None):
    """Return JSON-friendly annotations and derived geometry, without dense masks.

    Pass an independently computed source descriptor as expected to require an
    exact grid/pixel match. The caller chooses whether drafts enter its dataset.
    """
    with Bundle(path, expected=expected) as reader:
        case = reader.verify()
        t = case["template"]
        classes = {item["id"]: item["name"] for item in t["classes"]}
        instances = []
        for obj in case["instances"]:
            mask = obj["mask"]
            if mask is not None:
                mask = {**mask, "file": f'masks/{obj["id"]}.nii.gz',
                        "shape_kji": mask["size_ijk"][::-1]}
            instances.append({
                **obj, "class_name": classes[obj["class_id"]],
                "box": box_info(obj["box"], reader.geometry), "mask": mask,
                "edges": connected(t.get("instance_landmarks", {}), obj["points"]),
            })
        return {"template_id": t["id"], "status": case["status"], "issues": reader.issues,
                "modality": case["modality"], "image": case["image"],
                "image_values": case["image_values"], "instances": instances,
                "points": case["points"], "edges": connected(t["landmarks"], case["points"]),
                "curves": case["curves"]}


def counts(data):
    instances = data["instances"]
    return (len(instances),
            sum(o["box"] is not None for o in instances),
            sum(o["mask"] is not None for o in instances),
            len(data["points"]) + sum(len(o["points"]) for o in instances),
            len(data["edges"]) + sum(len(o["edges"]) for o in instances),
            len(data["curves"]), len(data["issues"]))


def main():
    parser = argparse.ArgumentParser(description="Check seven synthetic cases or parse a bundle. 校验七份合成示例或解析指定标注包。")
    parser.add_argument("package", nargs="?", type=Path, help="Print JSON, including any user-entered text. 输出 JSON，可能包含自定义文本。")
    args = parser.parse_args()
    try:
        if args.package:
            detail = json.dumps(parse_case(args.package), ensure_ascii=False, indent=2)
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            print(detail)
        else:
            print("case\tstatus\tinstances\tboxes\tmasks\tpoints\tedges\tcurves\tissues")
            for key in CASES:
                data = parse_case(EXAMPLES / (key + ".medanno.zip"))
                print(key, data["status"], *counts(data), sep="\t")
    except (ValueError, OSError, EOFError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
