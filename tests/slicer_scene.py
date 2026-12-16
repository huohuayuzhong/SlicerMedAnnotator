import tempfile
import unittest
from pathlib import Path
import numpy as np
import slicer
from MedAnnotatorLib import model, bundle
from MedAnnotatorLib.scene import Session

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "MedAnnotator" / "Resources" / "Templates"


def template(name):
    return model.read_template(next(TEMPLATES.glob(f"*_{name}.json")))


def synthetic(single=False):
    matrix = np.array([[0.48, -0.72, 0, 33.1],
                       [0.36,  0.96, 0, -50],
                       [0, 0, -2.5, 25.5],
                       [0, 0, 0, 1]], dtype=float)
    a = np.zeros((1 if single else 14, 96, 128), np.int16)
    a[:, 16:36, 24:54] = 90
    a[:, 0, 0] = np.arange(len(a))
    return slicer.util.addVolumeFromArray(a, matrix, "QA")


class SceneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "测试.medanno.zip"
        self.sessions = []
        self.volumes = []

    def make(self, t="general", single=False):
        v = synthetic(single)
        self.volumes.append(v)
        s = Session(v, template(t))
        self.sessions.append(s)
        return s

    def teardown_session(self, session):
        session.dispose()
        self.sessions.remove(session)

    def tearDown(self):
        for s in self.sessions:
            s.dispose()
        for v in self.volumes:
            slicer.mrmlScene.RemoveNode(v)
        self.temp.cleanup()

    def test_overlapping_masks_and_box_round_trip(self):
        s = self.make()
        box = s.geometry.box_from_drag([20, 12, 5], [64, 41, 5], 2, 15)
        a = s.add_instance("lesion", box)
        sid = a["id"]
        s.set_value(None, "finding", "positive")
        s.set_value(sid, "side", "left")
        self.assertEqual(s.threshold(sid, 75, 95, True), 30*20*6)
        first = s.mask(sid)
        b = s.add_instance("anatomy")
        s.set_mask(b["id"], [26, 18, 4], np.ones((2, 5, 7), np.uint8))
        s.box_from_mask(b["id"])
        self.assertEqual(b["box"]["min_ijk"], [26, 18, 4])
        self.assertEqual(b["box"]["max_ijk_exclusive"], [33, 23, 6])
        self.assertEqual(s.hit([28, 19, 5]), sid)
        np.testing.assert_array_equal(s.mask(sid)[1], first[1])
        self.assertEqual(s.issues(), [])
        saved = s.save(self.path, complete=True)
        self.assertEqual(saved["instances"][0]["box"], box)
        v = s.volume
        self.teardown_session(s)
        loaded = Session.load(v, self.path)
        self.sessions.append(loaded)
        self.assertEqual(loaded.issues(), [])
        self.assertEqual(loaded.case, saved)
        self.assertEqual(first[0], loaded.mask(sid)[0])
        np.testing.assert_array_equal(first[1], loaded.mask(sid)[1])
        self.assertEqual(int(loaded.mask(b["id"])[1].sum()), 70)
        import SimpleITK as sitk
        import zipfile
        with zipfile.ZipFile(self.path) as z:
            f = Path(self.temp.name) / "test.nii.gz"
            f.write_bytes(z.read(bundle.mask_path(a)))
            img = sitk.ReadImage(str(f))
            np.testing.assert_allclose(img.GetOrigin(),
                                       np.array(loaded.geometry.ras(first[0]))*[-1, -1, 1], atol=1e-4)
            np.testing.assert_array_equal(sitk.GetArrayFromImage(img), first[1])

    def test_drag_update_and_undo(self):
        s = self.make()
        b = s.geometry.box_from_drag([12, 13, 4], [37, 25, 4], 2)
        obj = s.add_instance("lesion", b)
        n = s.nodes["box:"+obj["id"]]
        n.SetCenter(s.geometry.ras([48, 32, 10]))
        n.SetSize(12, 12, 10)
        n.InvokeEvent(n.PointEndInteractionEvent)
        self.assertEqual(obj["box"]["min_ijk"][2], 4)
        self.assertEqual(obj["box"]["max_ijk_exclusive"][2], 5)
        self.assertNotEqual(obj["box"]["min_ijk"][0], 12)
        s.undo()
        self.assertEqual(s.current["box"], b)
        s.set_class(s.selected, "anatomy")
        s.rename(s.selected, "待复查")
        s.delete_instance(s.selected)
        self.assertEqual(s.items, [])
        s.undo()
        self.assertEqual(s.current["name"], "待复查")

    def test_seed_grows_only_connected_component(self):
        s = self.make()
        a = slicer.util.arrayFromVolume(s.volume)
        a[5:7, 38:40, 56:59] = 90
        sid = s.add_instance("lesion", s.geometry.box_from_drag([20, 12, 5], [64, 41, 5], 2, 15))["id"]
        self.assertEqual(s.threshold(sid, 70, 100, seed_ijk=[57, 39, 5]), 12)
        self.assertEqual(s.mask(sid)[0], [56, 38, 5])
        with self.assertRaises(model.ValidationError):
            s.threshold(sid, 70, 100, seed_ijk=[5, 5, 1])
        with self.assertRaises(model.ValidationError):
            s.threshold(sid, 70, 100, seed_ijk=[37, 37, 5])
        self.assertEqual(int(s.mask(sid)[1].sum()), 12)

    def test_single_slice_points_and_curve(self):
        s = self.make("leg", True)
        pts = s.template["landmarks"]["points"]
        for idx, item in enumerate(pts[:-1]):
            s.set_point(None, item["id"], [10+idx*8, 12+idx*3, 0])
        self.assertIn("右踝中心", str(s.issues()))
        with self.assertRaises(model.ValidationError):
            s.save(self.path, True)
        self.assertFalse(self.path.exists())
        s.save(self.path, False)
        self.assertTrue(self.path.is_file())
        s.set_point(None, "ra", [50, 70, 0])
        self.assertEqual(len([r for r in s.nodes if r.startswith("edge:")]), 4)
        n = s.nodes["points:image"]
        n.SetNthControlPointPositionWorld(0, s.geometry.ras([20.25, 30, 0]))
        n.InvokeEvent(n.PointEndInteractionEvent)
        self.assertEqual(s.case["points"]["lh"], [20.25, 30, 0])
        curve = s.add_curve("线 A", [[10, 20, 0], [21, 32, 0], [28, 36, 0]])
        n = s.nodes["curve:"+curve["id"]]
        n.SetNthControlPointPositionWorld(1, s.geometry.ras([32.5, 30, 0]))
        s.sync()
        self.assertEqual(curve["points_ijk"][1], [32.5, 30, 0])
        saved = s.save(self.path, True)
        v = s.volume
        self.teardown_session(s)
        loaded = Session.load(v, self.path)
        self.sessions.append(loaded)
        self.assertEqual(loaded.case, saved)
        loaded.set_point(None, "lk", None)
        self.assertEqual(len([r for r in loaded.nodes if r.startswith("edge:")]), 2)
        self.assertIn("左膝中心", str(loaded.issues()))

    def test_independent_instance_points_and_reattach(self):
        s = self.make("axes")
        s.set_value(None, "finding", "positive")
        for i in range(2):
            a = s.add_instance("lesion")
            for idx, key in enumerate("abcd" if i == 0 else "abc"):
                s.set_point(a["id"], key, [10+5*idx, 20+i, 7])
        self.assertEqual(len(s.issues()), 1)
        self.assertIn("#02", s.issues()[0])
        s.close()
        self.sessions.remove(s)
        new = Session.find_saved(s.volume)
        self.sessions.append(new)
        self.assertEqual(s.case, new.case)
        new.set_point(a["id"], "d", [22, 5, 6])
        self.assertEqual(new.issues(), [])

    def test_wrong_source_and_scene_isolation(self):
        s = self.make("general")
        s.save(self.path)
        v = self.make("mr").volume
        slicer.util.arrayFromVolume(v)[0, 1, 2] = 42
        with self.assertRaisesRegex(model.ValidationError, "指纹|fingerprint"):
            Session.load(v, self.path)
        with self.assertRaises(model.ValidationError):
            s.add_instance("bad")
        self.assertEqual(s.items, [])
        self.assertTrue(v.GetScene())
