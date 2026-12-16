import copy
import tempfile
import unittest
import zipfile
from pathlib import Path
import numpy as np
import slicer
from MedAnnotatorLib import bundle
from MedAnnotatorLib.scene import Session
from slicer_scene import synthetic, template


@unittest.skipUnless(slicer.app.testingEnabled(), "Dedicated Slicer test process only")
class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.tmp.name)
        slicer.mrmlScene.Clear(0)
        self.s = Session(synthetic(), template("spine"))

    def tearDown(self):
        if self.s:
            self.s.close()
        slicer.mrmlScene.Clear(0)
        self.tmp.cleanup()

    def fixture(self):
        s = self.s
        s.set_value(None, "quality", "limited")
        s.set_point(None, "L1", [44, 52, 3])
        s.set_point(None, "L2", [32, 31, 7])
        a = s.add_instance("body", s.geometry.box_from_drag([10, 15, 3], [33, 40, 3], 2, 7))
        s.set_value(a["id"], "level", "L2")
        s.set_mask(a["id"], [12, 15, 3], np.ones((2, 14, 11), np.uint8))
        s.add_curve("测试线", [[14, 4, 2], [15, 34, 11]])
        return a["id"]

    def test_mrb_scene_persistence(self):
        sid = self.fixture()
        s = self.s
        s.save(self.path / "ref.medanno.zip")
        path = self.path / "scene.mrb"
        self.assertTrue(slicer.util.saveScene(str(path)))
        expected = copy.deepcopy(s.case)
        self.s.close()
        slicer.mrmlScene.Clear(0)
        self.assertTrue(slicer.util.loadScene(str(path)))
        v = next(v for v in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode") if v.GetName() == "QA")
        self.s = loaded = Session.find_saved(v)
        self.assertIsNotNone(loaded)
        loaded.issues()
        self.assertEqual(loaded.case["image_values"], expected["image_values"])
        self.assertEqual(loaded.current["values"], expected["instances"][0]["values"])
        for k, pos in expected["points"].items():
            np.testing.assert_allclose(loaded.geometry.ras(loaded.case["points"][k]), s.geometry.ras(pos), atol=1e-5)
        np.testing.assert_allclose(loaded.geometry.pose(loaded.current["box"])[0][:3, 3],
                                   s.geometry.pose(expected["instances"][0]["box"])[0][:3, 3], atol=1e-5)
        self.assertEqual(int(loaded.mask(sid)[1].sum()), 308)
        mapped = Session.load(v, self.path / "ref.medanno.zip")
        self.assertEqual(mapped.case, loaded.case)
        mapped.dispose()
        for kind in ("vtkMRMLMarkupsROINode", "vtkMRMLMarkupsFiducialNode", "vtkMRMLMarkupsLineNode",
                     "vtkMRMLMarkupsCurveNode", "vtkMRMLSegmentationNode"):
            self.assertEqual(len(slicer.util.getNodesByClass(kind)), 1, kind)

    def test_template_upgrade_keeps_geometry(self):
        sid = self.fixture()
        s = self.s
        t = copy.deepcopy(s.template)
        t["classes"][0]["name"] = "更名测试"
        t["landmarks"]["edges"] = []
        t["instance_fields"].append({"id": "height", "name":"高度", "type":"number","required":True})
        self.assertTrue(s.adopt_compatible_template(t))
        self.assertEqual(s.selected, sid)
        self.assertEqual(int(s.mask(sid)[1].sum()), 308)
        self.assertFalse(any(r.startswith("edge:") for r in s.nodes))
        self.assertIn("高度", str(s.issues()))
        self.assertFalse(s.adopt_compatible_template(template("mr")))
        self.assertEqual(s.template["classes"][0]["name"], "更名测试")

    def test_empty_segment_and_draft(self):
        s = self.s
        a = s.add_instance("body")
        s.ensure_segment(a["id"])
        self.assertFalse(s.mask(a["id"]))
        self.assertIn("尚无", str(s.issues()))
        path = self.path / "draft.medanno.zip"
        s.save(path, False)
        with bundle.Bundle(path) as reader:
            self.assertTrue(reader.issues)
            self.assertIsNone(reader.case["instances"][0]["mask"])

    def test_import_invalid_mask_rollback(self):
        sid = self.fixture()
        s = self.s
        path = self.path / "draft.medanno.zip"
        s.save(path, False)
        bad = self.path / "bad.zip"
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(bad, "w") as out:
            out.writestr(bundle.MANIFEST, src.read(bundle.MANIFEST))
            out.writestr(bundle.mask_path(s.current), b"invalid")
        nodes = lambda: [n.GetID() for n in slicer.util.getNodesByClass("vtkMRMLNode")
                          if n.GetAttribute("MedAnnotator.UID") or
                          (n.IsA("vtkMRMLScriptedModuleNode") and n.GetModuleName() == "MedAnnotator")]
        before = nodes()
        with self.assertRaises((OSError, ValueError)):
            Session.load(s.volume, bad)
        self.assertEqual(nodes(), before)
        self.assertEqual(int(s.mask(sid)[1].sum()), 308)

    def test_overlap_mask_painting_replacement(self):
        s = self.s
        a = self.fixture()
        b = s.add_instance("disc")["id"]
        region = np.ones((3, 8, 10), np.uint8)
        s.set_mask(b, [12, 15, 3], region)
        self.assertEqual(int(s.mask(a)[1].sum()), 308)
        s.set_mask(a, [13, 16, 4], np.ones((1, 1, 1), np.uint8))
        self.assertEqual(int(s.mask(a)[1].sum()), 1)
        self.assertEqual(int(s.mask(b)[1].sum()), 240)
        s.delete_instance(a)
        self.assertEqual(int(s.mask(b)[1].sum()), 240)
        self.assertFalse(s.history)
