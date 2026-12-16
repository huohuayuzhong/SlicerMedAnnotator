"""Run outside Slicer with python -m unittest discover -s tests -p test_*.py."""
import gzip
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile

import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "MedAnnotator"))
sys.path.insert(0, str(ROOT / "tools"))
from MedAnnotatorLib import model, bundle
from MedAnnotatorLib.geometry import (Geometry, align_document, threshold_in_box, tight_crop, slices_for,
                                      box_extents, box_grip, outside_position, projected_boxes, toolbar_position)
import read_annotation

TEMPLATES = ROOT / "MedAnnotator" / "Resources" / "Templates"


def template(key):
    return model.read_template(next(TEMPLATES.glob(f"*_{key}.json")))


def sample(single=False):
    matrix = [[0.48, -0.72, 0, 33.1], [0.36, 0.96, 0, -50], [0, 0, -2.5, 25.5], [0, 0, 0, 1]]
    g = Geometry([80, 66, 1 if single else 20], matrix)
    data = np.arange(math.prod(g.size), dtype=np.int16).reshape(g.size[::-1])
    return g, data


class TemplateTests(unittest.TestCase):
    def test_all_templates_import_export(self):
        names = set()
        with tempfile.TemporaryDirectory() as temp:
            for p in TEMPLATES.glob("*.json"):
                t = model.read_template(p)
                self.assertNotIn(t["id"], names)
                names.add(t["id"])
                out = Path(temp) / "含中文 空格.json"
                bundle.write_template(out, t)
                self.assertEqual(model.read_template(out), t)
        self.assertEqual(names, {"general", "lung", "dx", "mr", "leg", "spine", "axes"})

    def test_duplicate_keys_nonfinite_invalid_json(self):
        for text in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":-Infinity}', '{"a":', b'\xFF'):
            with self.subTest(text=text), self.assertRaises(model.ValidationError):
                model.decode(text)

    def test_corrupt_edge_options_windows(self):
        for mutate in (
            lambda t: t["landmarks"]["edges"].append(["missing", "other"]),
            lambda t: t["classes"].append(t["classes"][0]),
            lambda t: t["windows"][0].update(width=0),
            lambda t: t["classes"][0].update(color="#fff"),
            lambda t: t["instance_fields"][0]["options"].clear(),
            lambda t: t["instance_fields"][0].update(classes=["unknown"]),
            lambda t: t["instance_fields"][0].update(required="true"),
            lambda t: t.update(typo="bad"),
            lambda t: t.update(id="../unsafe")
        ):
            t = template("lung")
            mutate(t)
            with self.assertRaises(model.ValidationError):
                model.validate_template(t)

    def test_classes_and_multiselect(self):
        g, a = sample()
        t = template("lung")
        doc = model.new_case(t, g.describe(a))
        inst = model.new_instance(doc, "nodule", g.box_from_drag([8, 6, 4], [23, 24, 4], 2))
        doc["instances"].append(inst)
        self.assertEqual(len(model.review(doc)), 3)
        doc["image_values"]["finding"] = "positive"
        inst["values"].update(lobe="lul", density="solid", features=["calcification", "cavity"])
        self.assertFalse(model.review(doc))
        model.change_class(t, inst, "mass")
        self.assertNotIn("density", inst["values"])
        self.assertEqual(len(inst["values"]["features"]), 2)
        inst["values"]["features"] = ["cavity", "cavity"]
        with self.assertRaises(model.ValidationError):
            model.review(doc)

    def test_instance_required_points(self):
        g, a = sample()
        doc = model.new_case(template("axes"), g.describe(a))
        doc["image_values"]["finding"] = "positive"
        for _ in range(2):
            inst = model.new_instance(doc, "lesion")
            doc["instances"].append(inst)
            inst["points"].update({key: [i, i, 3] for i, key in enumerate("abcd")})
        self.assertFalse(model.review(doc))
        inst["points"].pop("d")
        self.assertIn("#02", model.review(doc)[0])
        self.assertIn("Short axis end", model.review(doc)[0])
        inst["values"]["rating"] = 101
        with self.assertRaises(model.ValidationError):
            model.review(doc)

    def test_optional_point_and_oblique_points(self):
        g, a = sample()
        doc = model.new_case(template("spine"), g.describe(a))
        doc["points"] = {"L"+str(i): [0.3, 0.2, float(i)] for i in range(1, 6)}
        self.assertFalse(model.review(doc))
        doc["points"]["L5"] = [1, 2, float("nan")]
        with self.assertRaises(model.ValidationError):
            model.review(doc)


class GeometryTests(unittest.TestCase):
    def test_toolbar_avoids_the_selected_roi(self):
        view, size = (500, 350), (170, 31)
        docked = (322, 311)
        self.assertEqual(toolbar_position(view, size), docked)
        self.assertEqual(toolbar_position(view, size, (24, 15, 301, 295)), docked)
        self.assertEqual(toolbar_position(view, size, (300, 300, 498, 349)), (322, 259))
        self.assertEqual(toolbar_position(view, size, (460, 5, 500, 349)), (280, 311))
        self.assertIsNone(toolbar_position((112, 250), size))
        for width in (170, 250, 500):
            for height in (31, 180, 324):
                for rect in ((0, 0, 500, 349), (25, 35, 480, 310), (-8, -5, 500, 350)):
                    x, y = toolbar_position((width, height), size, rect)
                    self.assertTrue(0 <= x <= width - size[0] and 0 <= y <= height - size[1])

    def test_box_grips_in_all_planes_and_limits(self):
        g, _ = sample()
        box = g.box_from_drag([10, 14, 8], [48, 30, 8], 2, 20)
        lo = np.array(box["min_ijk"])
        hi = np.array(box["max_ijk_exclusive"])
        center = (lo + hi - 1)*0.5
        for axis in range(3):
            u, v = (axis+1) % 3, (axis+2) % 3
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    sides = np.zeros(3, dtype=int)
                    sides[u], sides[v] = a, b
                    point = center + (hi-lo)*sides*0.5
                    result = box_grip(box, point, axis, g.spacing*4)
                    self.assertEqual(result, tuple(sides))
                    out = g.resized_box(box, sides*1000, result)
                    np.testing.assert_array_equal(out["min_ijk"], np.where(sides < 0, 0, lo))
                    np.testing.assert_array_equal(out["max_ijk_exclusive"], np.where(sides > 0, g.size, hi))
                    compact = g.resized_box(box, sides*(-1000), result)
                    np.testing.assert_array_equal(np.subtract(compact["max_ijk_exclusive"], compact["min_ijk"]),
                                                  np.where(sides == 0, hi-lo, 1))
            self.assertIsNone(box_grip(box, center+np.eye(3)[axis]*100, axis, g.spacing))
        small = g.box_from_drag([4, 4, 2], [5, 5, 2], 2)
        self.assertEqual(box_grip(small, [4.5, 4.5, 2], 2, np.ones(3)), (0, 0, 0))
        self.assertEqual(g.resized_box(small, [-2, 1, 5], [-1, 1, 1])["max_ijk_exclusive"], [6, 7, 3])

    def test_box_translation_stops_without_shrinking(self):
        g, _ = sample()
        original = g.box_from_drag([10, 14, 8], [48, 30, 8], 2, 10)
        for axis in range(3):
            for delta in ([350, -440, 31], [4.2, 2.8, -0.3], [-350, 440, -31]):
                b = g.translated_box(original, delta, axis)
                lo, hi = np.array(b["min_ijk"]), np.array(b["max_ijk_exclusive"])
                self.assertTrue(np.all(lo >= 0) and np.all(hi <= g.size))
                self.assertEqual(lo[axis], original["min_ijk"][axis])
                np.testing.assert_array_equal(hi-lo, [39, 17, 4])
        self.assertEqual(original["min_ijk"], [10, 14, 7])
        single = g.box_from_drag([10, 14, 8], [48, 30, 8], 2)
        self.assertEqual(g.translated_box(single, [4, 5, 6], 1)["min_ijk"], [14, 14, 8])
        self.assertEqual(g.translated_box(single, [-500, 500, 6], 2)["min_ijk"], [0, 49, 8])

    def test_roi_projection_hidpi_and_slice_intersection(self):
        g, _ = sample()
        box = g.box_from_drag([10, 14, 8], [48, 30, 8], 2)
        matrix = np.diag([4., -2., 1., 1.])
        matrix[:3, 3] = [40, 256, -8]
        dims, view = (800, 600, 1), (400, 300)
        adjacent = g.translated_box(box, [12, 5, 0], 2)
        other_layer = g.box_from_drag([10, 14, 6], [48, 30, 6], 2)
        extents = box_extents([box, other_layer, adjacent])
        rect, obstacles = projected_boxes(extents, matrix, dims, view)
        np.testing.assert_allclose(rect, [39, 185.5, 117, 202.5])
        np.testing.assert_allclose(obstacles, [[63, 190.5, 141, 207.5]])
        matrix[2, 3] = -9
        self.assertIsNone(projected_boxes(extents, matrix, dims, view)[0])
        matrix[2, 3] = -8.5
        self.assertIsNotNone(projected_boxes(extents, matrix, dims, view)[0])
        self.assertIsNone(projected_boxes(extents, matrix, dims, (0, 0))[0])

    def test_locate_tag_never_covers_boxes_or_leaves_viewport(self):
        view, size = (200, 160), (60, 22)
        rect = (40, 40, 150, 90)
        self.assertEqual(outside_position(rect, view, size), (40, 9))
        self.assertEqual(outside_position(rect, view, size, [(0, 0, 190, 36)]), (40, 99))
        self.assertIsNone(outside_position(rect, view, size, [(0, 0, 200, 160)]))
        for invisible in (None, (-80, 45, -1, 60), (0, 0, 200, 160)):
            self.assertIsNone(outside_position(invisible, view, size))
        for x in range(-60, 201, 13):
            for y in range(-90, 171, 11):
                pos = outside_position((x, y, x+90, y+114), view, size)
                if pos is not None:
                    a, b = pos
                    self.assertTrue(4 <= a <= 136 and 4 <= b <= 134)
                    self.assertTrue(a+60 < x or b+22 < y or a > x+90 or b > y+114)

    def test_drag_all_views_and_voxel_round_trip(self):
        g, _ = sample()
        rng = np.random.default_rng(14)
        for _ in range(80):
            a, b = rng.uniform(0, np.array(g.size)-1, size=(2,3))
            np.testing.assert_allclose(g.ijk(g.ras(a)), a, atol=1e-8)
            for axis in range(3):
                self.assertEqual(g.normal_axis(-g.axes[:, axis]), axis)
                for depth in (None, 10):
                    box = g.box_from_drag(a, b, axis, depth)
                    if depth is None:
                        self.assertEqual(box["max_ijk_exclusive"][axis] - box["min_ijk"][axis], 1)
                    pose, length = g.pose(box)
                    self.assertAlmostEqual(np.linalg.det(pose[:3,:3]), 1)
                    self.assertEqual(g.box_from_pose(pose[:3,3], length, box), box)

    def test_bounds_and_2d_plane(self):
        g, _ = sample(True)
        self.assertEqual(g.point([2.3, 3.8, 0.4]), [2.3, 3.8, 0])
        b = g.box_from_drag([12, 11, 0], [-35, -12, 0], 2, 40)
        self.assertEqual(b, {"min_ijk":[0, 0, 0],"max_ijk_exclusive":[13, 12, 1],"slice_axis":2})
        with self.assertRaises(model.ValidationError):
            g.box_from_drag([-5, 0, 0], [40, 22, 0], 2)
        with self.assertRaises(model.ValidationError):
            model.validate_position([5, 3, 0.4], g.size)
        with self.assertRaises(model.ValidationError):
            g.normal_axis([0.5, 0.5, 0.707])
        with self.assertRaises(model.ValidationError):
            Geometry([32, 32, 10], [[1,0,0,0],[0,1,.5,0],[0,0,1,0],[0,0,0,1]])

    def test_reversed_k_needs_matching_pixels_and_pose(self):
        g, a = sample()
        doc = model.new_case(template("spine"), g.describe(a))
        doc["points"]["L1"] = [20, 31, 8.8]
        doc["instances"].append(model.new_instance(doc, "body", g.box_from_drag([1, 2, 1], [4, 6, 1], 2)))
        rev = np.diag([1.,1.,-1.,1.])
        rev[2,3] = g.size[2]-1
        other = Geometry(g.size, g.matrix @ rev)
        mapped, swapped = align_document(doc, other.describe(a[::-1]), a[::-1])
        self.assertTrue(swapped)
        np.testing.assert_allclose(other.ras(mapped["points"]["L1"]),g.ras(doc["points"]["L1"]))
        self.assertEqual(mapped["instances"][0]["box"]["min_ijk"][2], 18)
        with self.assertRaises(model.ValidationError):
            align_document(doc, other.describe(a), a)
        with self.assertRaises(model.ValidationError):
            align_document(doc, g.describe(a[::-1]), a[::-1])

    def test_threshold_limited_and_tight_crop(self):
        g, data = sample()
        b = g.box_from_drag([5, 6, 2], [12, 17, 2], 2)
        data.fill(-500)
        data[2, 7:11, 8:10] = 120
        data[4,:,:] = 120
        start, a = threshold_in_box(data, b, 110, 120)
        self.assertEqual(start, [8,7,2])
        self.assertEqual(a.shape, (1,4,2))
        self.assertIsNone(tight_crop([0,0,0], np.zeros((1,5,3), np.uint8)))
        with self.assertRaises(model.ValidationError):
            threshold_in_box(data,b,999,9999)


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "标注 样例.medanno.zip"
        self.g, self.array = sample()
        self.doc = model.new_case(template("general"), self.g.describe(self.array), "CT")
        self.doc["image_values"]["finding"] = "positive"
        self.masks = {}
        for i in range(2):
            inst = model.new_instance(self.doc, "lesion")
            inst["name"] = "目标 " + str(i+1)
            self.doc["instances"].append(inst)
            a = np.ones((5, 12, 8), np.uint8)
            a[1, 3:8, 2:6] = 0
            self.masks[inst["id"]] = ([5+i, 10+i, 2], a)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self):
        return bundle.write_bundle(self.path, self.doc, self.masks.get, True)

    def test_native_profile_and_expanded_nifti(self):
        expected = self.write()
        with bundle.Bundle(self.path, self.doc["image"]) as reader:
            self.assertEqual(reader.verify(), expected)
            self.assertEqual(len(reader.zip.infolist()), 3)
            for inst in reader.case["instances"]:
                name = bundle.mask_path(inst)
                payload = gzip.decompress(reader.zip.read(name))
                self.assertEqual(payload[344:348], b"n+1\0")
                origin = np.array(struct.unpack_from("<12f", payload, 280)).reshape(3,4)[:,3]
                start, a = self.masks[inst["id"]]
                np.testing.assert_allclose(origin, self.g.ras(start), atol=1e-5)
                out = self.path.parent / (inst["id"]+".nii.gz")
                read_annotation.write_full_mask(out, reader, inst)
                full = read_annotation.full_mask(reader, inst)
                raw = gzip.decompress(out.read_bytes())
                self.assertEqual(struct.unpack_from("<3h", raw, 42), self.g.size)
                np.testing.assert_array_equal(np.frombuffer(raw, np.uint8, offset=352).reshape(full.shape), full)
                np.testing.assert_array_equal(full[slices_for(start, a.shape[::-1])], a)
                self.assertEqual(int(full.sum()), int(a.sum()))
                with self.assertRaises(FileExistsError):
                    read_annotation.write_full_mask(out, reader, inst)

    def test_draft_partial_and_complete_atomicity(self):
        self.write()
        original = self.path.read_bytes()
        self.doc["image_values"].clear()
        with self.assertRaises(model.ValidationError):
            self.write()
        self.assertEqual(self.path.read_bytes(), original)
        def interrupted(_):
            raise OSError("simulated disk error")
        with self.assertRaises(OSError):
            bundle.write_bundle(self.path, self.doc, interrupted)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(len(list(self.path.parent.iterdir())), 1)
        bundle.write_bundle(self.path, self.doc, self.masks.get)
        with bundle.Bundle(self.path) as reader:
            self.assertEqual(reader.case["status"], "draft")
            self.assertTrue(reader.issues)

    def test_wrong_image_and_duplicate_ids(self):
        self.write()
        b = self.array.copy()
        b[-1,-1,-1] ^= 1
        with self.assertRaises(model.ValidationError), bundle.Bundle(self.path, self.g.describe(b)):
            pass
        self.doc["instances"][1]["id"] = self.doc["instances"][0]["id"]
        with self.assertRaises(model.ValidationError):
            self.write()

    def test_reject_missing_extra_corrupt_payloads(self):
        doc = self.write()
        target = bundle.mask_path(doc["instances"][0])
        with zipfile.ZipFile(self.path) as z:
            original = {key:z.read(key) for key in z.namelist()}
        def mutate(items, mode):
            payload = bytearray(gzip.decompress(items[target]))
            if mode == "missing":
                del items[target]
            elif mode == "extra":
                items["../extra"] = b"x"
            elif mode == "corrupt":
                payload[-2] ^= 1
                items[target] = gzip.compress(payload)
            elif mode == "pose":
                payload[288] ^= 1
                items[target] = gzip.compress(payload)
            elif mode == "overlong":
                items[target] = gzip.compress(payload + b"x")
        for mode in ("missing","extra","corrupt","pose","overlong"):
            items = dict(original)
            mutate(items, mode)
            with zipfile.ZipFile(self.path,"w") as z:
                for key, data in items.items():
                    z.writestr(key, data)
            with self.subTest(mode=mode), self.assertRaises(model.ValidationError):
                with bundle.Bundle(self.path) as reader:
                    reader.verify()

    def test_invalid_boxes_and_masks(self):
        self.doc["instances"][0]["box"] = {"min_ijk":[3, 4, 0],"max_ijk_exclusive":[5,7,2],"slice_axis":2}
        with self.assertRaises(model.ValidationError):
            self.write()
        self.doc["instances"][0]["box"] = None
        self.masks[self.doc["instances"][0]["id"]] = ([0,0,20],np.ones((1,1,1),np.uint8))
        with self.assertRaises(model.ValidationError):
            self.write()
        self.assertFalse(self.path.exists())

    def test_reject_collapsed_polyline(self):
        curve = {"id": "c"*32, "name": "折线", "points_ijk": [[3, 6, 1], [3, 6, 1]]}
        self.doc["curves"].append(curve)
        with self.assertRaisesRegex(model.ValidationError, "distinct"):
            self.write()
        self.assertFalse(self.path.exists())
        curve["points_ijk"][1][0] = 4
        self.assertEqual(self.write()["curves"],[curve])

    def test_synthetic_examples(self):
        import make_examples
        make_examples.verify_examples()
        with bundle.Bundle(make_examples.DEST / "CT.medanno.zip") as ct:
            self.assertEqual(ct.case["status"], "complete")
            self.assertEqual(len(ct.case["instances"]),2)
            self.assertEqual(int(ct.mask(ct.case["instances"][0])[1].sum()),1623)
        with bundle.Bundle(make_examples.DEST / "DR.medanno.zip") as dr:
            self.assertEqual(dr.case["status"], "complete")
            self.assertEqual(len(dr.case["points"]),6)
            self.assertEqual(len(dr.case["template"]["landmarks"]["edges"]),4)


class PointStatusTests(unittest.TestCase):
    def make_case(self):
        t = template("leg")
        t["image_fields"] = []
        for p in t["landmarks"]["points"]:
            p["required"] = False
            t["image_fields"].append(model.status_field(p))
        a = np.zeros((1, 10, 12), dtype=np.uint16)
        image = Geometry([12, 10, 1], np.eye(4)).describe(a)
        return model.new_case(t, image)

    def test_status_coordinate_contract(self):
        c = self.make_case()
        self.assertTrue(model.review(c))
        for f in c["template"]["image_fields"]:
            c["image_values"][f["id"]] = "unlocalizable"
        self.assertFalse(model.review(c))
        for state in model.POINT_STATES:
            c["image_values"]["status_lh"] = state
            c["points"].clear()
            self.assertEqual(bool(model.review(c)), state in model.LOCATED)
            c["points"]["lh"] = [0, 0, 0]
            self.assertEqual(bool(model.review(c)), state not in model.LOCATED)
        c["image_values"].pop("status_lh")
        self.assertTrue(model.review(c))

    def test_draft_and_final_bundle(self):
        c = self.make_case()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "points.medanno.zip"
            bundle.write_bundle(path, c, None)
            with self.assertRaises(model.ValidationError):
                bundle.write_bundle(path, c, None, True)
            with bundle.Bundle(path) as reader:
                self.assertEqual(reader.case, c)
                self.assertTrue(reader.issues)
            for f in c["template"]["image_fields"]:
                c["image_values"][f["id"]] = "out_of_fov"
            c["image_values"]["status_rk"] = "estimated"
            c["points"]["rk"] = [2, 3, 0]
            bundle.write_bundle(path, c, None, True)
            with bundle.Bundle(path) as reader:
                self.assertFalse(reader.issues)
                self.assertEqual(reader.case["points"], c["points"])
                self.assertEqual(reader.case["image_values"], c["image_values"])

    def test_convention_is_opt_in_and_scoped(self):
        c = self.make_case()
        t = c["template"]
        t["image_fields"][0]["required"] = False
        t["image_fields"][1]["options"].pop()
        t["landmarks"]["points"][2]["required"] = True
        linked = model.status_fields(t["landmarks"], t["image_fields"])
        self.assertEqual(len(linked), 3)
        t["instance_fields"] = t.pop("image_fields")
        t["instance_landmarks"] = t.pop("landmarks")
        t["image_fields"], t["landmarks"] = [], {"points": [], "edges": []}
        obj = model.new_instance(c, t["classes"][0]["id"],
                                 {"min_ijk": [0,0,0], "max_ijk_exclusive": [3,3,1], "slice_axis": 2})
        c["instances"].append(obj)
        self.assertTrue(model.review(c))
        obj["points"]["la"] = [5, 5, 0]
        obj["values"].update({f["id"]: "visible" for f in t["instance_fields"][:3]})
        obj["values"].update({f["id"]: "out_of_fov" for f in t["instance_fields"][3:]})
        self.assertFalse(model.review(c))
        obj["points"]["ra"] = [1, 2, 0]
        self.assertTrue(model.review(c))


if __name__ == "__main__":
    unittest.main()
