"""Generate the task walkthroughs and their matching synthetic v1 annotations."""
import copy
import gzip
from pathlib import Path
import sys
import tempfile
import uuid
import zipfile
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "MedAnnotator"))
from MedAnnotatorLib import bundle, demo, model
from MedAnnotatorLib.geometry import Geometry, threshold_in_box

RES = ROOT / "MedAnnotator" / "Resources"
DEST = RES / "Examples"
CASES = demo.CASES
IMAGES = ("MR",)


def phantom(key):
    """Small orthogonal test grids, with contrasting geometric markers only."""
    z, y, x = np.ogrid[-12:13, -96:96, -112:112]
    r = (x/81)**2 + (y/86)**2 + (z/16)**2
    matrix = np.diag([0.9, 0.9, 3, 1])
    matrix[:3, 3] = [-100.8, -86.4, -36]
    if key == "MR":
        a = np.zeros(r.shape, dtype="<i2")
        a[r < 1] = 208
        a[(r < .96) & (r > .85)] = 460
        a[(x/67)**2 + (y/69)**2 + (z/12)**2 < 1] = 305
        a[((np.abs(x)-16)/10)**2 + ((y-4)/22)**2 + (z/6)**2 < 1] = 655
        a[((x+43)/9)**2 + ((y+17)/10)**2 + (z/3)**2 < 1] = 872
    else:
        raise KeyError(key)
    return a, matrix


def nrrd(key):
    a, matrix = phantom(key)
    def vec(col):
        return "(" + ",".join(f"{v:g}" for v in col) + ")"
    header = "\n".join([
        "NRRD0005", "type: short", "dimension: 3", "space: right-anterior-superior",
        "sizes: " + " ".join(str(n) for n in a.shape[::-1]),
        "space directions: " + " ".join(vec(col) for col in matrix[:3, :3].T),
        "endian: little", "encoding: gzip", "space origin: " + vec(matrix[:3, 3]), "", ""
    ]).encode("ascii")
    return header + gzip.compress(a.tobytes(), mtime=0)


def specimen(three):
    a, affine = demo.chest_data() if three else demo.leg_data()
    geo = Geometry(a.shape[::-1], affine)
    template = model.read_template(RES / "Templates" / ("02_lung.json" if three else "05_leg.json"))
    doc = model.new_case(template, geo.describe(a))
    masks = {}
    if three:
        doc["image_values"] = {"finding": "positive", "note": "Synthetic, two targets"}
        for kind, low, high, depth in (("nodule", [219,140,30], [252,172,30], 20),
                                       ("mass", [55,79,30], [81,105,30], None)):
            obj = model.new_instance(doc, kind, geo.box_from_drag(low, high, 2, depth))
            obj["id"] = uuid.uuid5(uuid.NAMESPACE_OID, "MedAnnotator.example.v1." + kind).hex
            obj["values"] = {"lobe": "unsure"}
            if kind == "nodule":
                obj["values"]["density"] = "unsure"
                masks[obj["id"]] = threshold_in_box(a, obj["box"], 0, 240)
            doc["instances"].append(obj)
    else:
        doc["image_values"] = {"note": "Synthetic, six landmarks"}
        doc["points"] = dict(zip(("lh", "lk", "la", "rh", "rk", "ra"),
                                  ([162,760,0], [180,440,0], [170,105,0],
                                   [398,760,0], [380,440,0], [390,105,0])))
    return doc, masks


def walkthroughs():
    ct, masks = specimen(True)
    dr, _ = specimen(False)
    def case(key, source, modality):
        template = model.read_template(next((RES / "Templates").glob("??_" + key + ".json")))
        if isinstance(source, str):
            a, matrix = phantom(source)
            image = Geometry(a.shape[::-1], matrix).describe(a)
        else:
            image = source["image"]
        return model.new_case(template, image, modality)

    def add(doc, kind, box, **values):
        obj = model.new_instance(doc, kind, copy.deepcopy(box))
        tag = f"MedAnnotator.guide.v1.{doc['template']['id']}.{obj['number']}"
        obj["id"] = uuid.uuid5(uuid.NAMESPACE_OID, tag).hex
        obj["values"] = values
        doc["instances"].append(obj)
        return obj

    yield "CT", ct, masks, True
    yield "DR", dr, {}, True
    draft = copy.deepcopy(dr)
    del draft["points"]["ra"]
    yield "DRDraft", draft, {}, False
    mr = case("mr", "MR", "MR")
    mr["image_values"] = {"finding":"unsure", "sequence":"t2", "region":["brain"], "quality":"ok"}
    yield "MR", mr, {}, True
    first, second = [obj["box"] for obj in ct["instances"]]
    yield "CTBoxes", copy.deepcopy(ct), {}, True
    dx = case("dx", dr, "DX")
    dx["image_values"] = {"finding":"positive", "region":["limbs"]}
    add(dx, "anatomy", {"min_ijk":[146,406,0], "max_ijk_exclusive":[215,475,1], "slice_axis":2})
    yield "DRBox", dx, {}, True
    axes = case("axes", ct, "CT")
    axes["image_values"] = {"finding":"positive"}
    for box, i, j, u, v, score in [(first,236,154,11,9,80), (second,68,93,7,6,60)]:
        obj = add(axes, "lesion", box, rating=score)
        obj["points"] = {"a":[i-u,j,30], "b":[i+u,j,30], "c":[i,j-v,30], "d":[i,j+v,30]}
    axes["curves"] = [{"id":uuid.uuid5(uuid.NAMESPACE_OID, "MedAnnotator.guide.curve").hex,
                       "name":"Path 1", "points_ijk":[[224.5,147,29],[236,154,30],[244,162.5,31]]}]
    yield "Axes", axes, {}, True


def create(destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for key in IMAGES:
        (destination / (key + ".nrrd")).write_bytes(nrrd(key))
    for key, doc, masks, complete in walkthroughs():
        name = key + ".medanno.zip"
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / name
            expected = bundle.write_bundle(raw, doc, masks.get, complete=complete)
            with bundle.Bundle(raw) as reader:
                if reader.verify() != expected:
                    raise ValueError("Synthetic example did not round-trip")
            with zipfile.ZipFile(raw) as src, bundle.atomic_target(destination / name) as buf, \
                    zipfile.ZipFile(buf, "w") as out:
                for key in sorted(src.namelist()):
                    info = zipfile.ZipInfo(key, (2026, 12, 14, 0, 0, 0))
                    info.compress_type = src.getinfo(key).compress_type
                    out.writestr(info, src.read(key))


def verify_examples():
    """No local annotation may replace a distributable synthetic example."""
    with tempfile.TemporaryDirectory() as tmp:
        create(tmp)
        if {p.name for p in Path(tmp).glob("*.medanno.zip")} != {key+".medanno.zip" for key in CASES}:
            raise ValueError("Missing walkthrough")
        for key in IMAGES:
            image = key + ".nrrd"
            def decoded(path):
                header, payload = path.read_bytes().split(b"\n\n", 1)
                return header, gzip.decompress(payload)
            if decoded(Path(tmp) / image) != decoded(DEST / image):
                raise ValueError("Unexpected synthetic volume " + image)
        for expected in Path(tmp).glob("*.medanno.zip"):
            with bundle.Bundle(expected) as reference, bundle.Bundle(DEST / expected.name) as example:
                if reference.verify() != example.verify():
                    raise ValueError("Expected the built-in synthetic data for " + expected.name)


if __name__ == "__main__":
    create(DEST)
    verify_examples()
    print("Verified", len(CASES), "synthetic annotation packages and", len(IMAGES), "volumes.")
