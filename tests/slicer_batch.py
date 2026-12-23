"""Synthetic queue and review controls, isolated Slicer only."""

from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import slicer, qt
from test_dr_batch import populate, image_bytes, dx
from MedAnnotatorLib import dr_ui, dr_batch, bundle, model, widgets, tasks, i18n, views
from MedAnnotatorLib.workbench import Workbench


@unittest.skipUnless(slicer.app.testingEnabled(), "Requires an isolated --testing scene")
class DRTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.configure, i18n.language())
        i18n.configure("zh")
        self.errors = []
        mock = patch.object(widgets, "report", self.errors.append)
        mock.start()
        self.addCleanup(mock.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.out = root / "结果"
        self.src = root / "原片"
        self.out.mkdir()
        self.src.mkdir()
        self.host = qt.QWidget()
        self.host.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        self.addCleanup(self.host.deleteLater)
        self.u = Workbench(qt.QVBoxLayout(self.host))
        self.u.entered = True
        self.u.activity_monitor.enter()
        populate(self.src, "A")
        populate(self.src, "B", delta=3, PhotometricInterpretation="MONOCHROME1")
        self.work = dr_batch.Worklist(self.src, self.out, dx())

    def tearDown(self):
        current = list(self.u.sessions.values())
        self.u.cleanup()
        for s in current:
            s.dispose()
            dr_ui.remove_volume(s.volume)
        slicer.app.processEvents()
        self.assertFalse(self.errors, list(map(str, self.errors)))

    def start(self):
        self.assertTrue(self.u.open_entry(self.work, 0))
        return self.u, self.u.session

    def test_manual_inversion_both_polarities_and_draft(self):
        from MedAnnotatorLib import views
        import copy

        u = self.u
        for index, original, flipped in [
            (0, views.GREY, views.INVERTED_GREY),
            (1, views.INVERTED_GREY, views.GREY),
        ]:
            self.assertTrue(u.open_entry(self.work, index))
            s = u.session
            d = s.volume.GetDisplayNode()
            self.assertEqual(d.GetColorNodeID(), original)
            self.assertFalse(u.multi_button.checked)
            pixels = slicer.util.arrayFromVolume(s.volume).copy()
            state = copy.deepcopy(s.case)
            before = {obj["id"]: s.mask(obj["id"])[1].copy() for obj in s.items}
            self.assertEqual(len(before), 3)
            for visible in (True, False, True):
                u.multi_button.click()
                self.assertEqual(u.multi_button.checked, visible)
                self.assertEqual(d.GetColorNodeID(), flipped if visible else original)
                self.assertEqual((d.GetWindow(), d.GetLevel()), (1024, 512))
                self.assertFalse(s.dirty)
                self.assertEqual(s.case, state)
            np.testing.assert_array_equal(slicer.util.arrayFromVolume(s.volume), pixels)
            self.assertTrue(u.write_result(False))
            with bundle.Bundle(self.work.rows[index].result) as rd:
                saved = rd.verify()
                self.assertEqual(saved["image"], state["image"])
                self.assertEqual(rd.activity["totals"]["changed_voxels"], 0)
                for obj in saved["instances"]:
                    np.testing.assert_array_equal(rd.mask(obj)[1], before[obj["id"]])
        resumed = dr_batch.Worklist(self.src, self.out, dx())
        for i in range(2):
            self.assertTrue(u.open_entry(resumed, i))
            self.assertFalse(u.multi_button.checked)
            self.assertEqual(
                u.session.volume.GetDisplayNode().GetColorNodeID(), views.INVERTED_GREY if i else views.GREY
            )

    def test_cancel_or_invalid_switch_preserves_inversion(self):
        u, s = self.start()
        u.multi_button.click()
        d = s.volume.GetDisplayNode()
        flipped = d.GetColorNodeID()
        s.set_value(None, "finding", "positive")
        with patch.object(dr_ui, "confirm", return_value=False):
            self.assertFalse(u.open_entry(self.work, 1))
        self.assertIs(u.session, s)
        self.assertEqual(d.GetColorNodeID(), flipped)
        self.assertTrue(u.multi_button.checked)
        self.assertTrue(u.write_result(False))
        (self.src / "B" / "B.dcm").write_bytes(b"invalid")
        with self.assertRaises(model.ValidationError):
            u.open_entry(self.work, 1)
        self.assertIs(u.session, s)
        self.assertEqual(d.GetColorNodeID(), flipped)
        self.assertTrue(u.multi_button.checked)
        u.multi_button.click()
        self.assertFalse(u.multi_button.checked)
        self.assertNotEqual(d.GetColorNodeID(), flipped)

    def test_late_view_failure_restores_inversion(self):
        from MedAnnotatorLib import views

        u, s = self.start()
        u.multi_button.click()
        d = s.volume.GetDisplayNode()
        views.window_level(s.volume, 840, 335)
        with patch.object(views, "show_volume", side_effect=[RuntimeError("test view change"), None]):
            with self.assertRaisesRegex(RuntimeError, "test view change"):
                u.open_entry(self.work, 1)
        self.assertIs(u.session, s)
        self.assertTrue(u.multi_button.checked)
        self.assertEqual(d.GetColorNodeID(), views.INVERTED_GREY)
        self.assertEqual((d.GetWindow(), d.GetLevel()), (840, 335))
        self.assertFalse(self.work.rows[1].visited)
        u.multi_button.click()
        self.assertEqual(d.GetColorNodeID(), views.GREY)
        self.assertTrue(u.open_entry(self.work, 1))
        self.assertFalse(u.multi_button.checked)

    def test_resume_rejects_wrong_image_same_id(self):
        u, s = self.start()
        self.assertTrue(u.write_result(False))
        self.assertTrue(u.open_entry(self.work, 1))
        before = u.session
        (self.src / "A/A.dcm").write_bytes(image_bytes(delta=5))
        other = dr_batch.Worklist(self.src, self.out, dx())
        with self.assertRaises(model.ValidationError):
            u.open_entry(other, 0)
        self.assertIs(before, u.session)
        self.assertEqual(len(u.sessions), 1)
        self.assertTrue(other.rows[0].error)

    def test_setup_list_filter_selection_and_disabled_error(self):
        u = self.u
        (self.src / "Z.dcm").write_bytes(image_bytes())
        calls = []
        dialogs = []

        def fake_dialog(title, *args):
            d = qt.QDialog(self.host)
            dialogs.append(d)
            d.setAttribute(qt.Qt.WA_DontShowOnScreen, True)

            def execute():
                calls.append(title)
                boxes = slicer.util.findChildren(d, className="QComboBox")
                lines = slicer.util.findChildren(d, className="QLineEdit")
                if len(calls) == 1:
                    self.assertEqual(len(lines), 2)
                    self.assertGreaterEqual(boxes[0].count, 2)
                    next(f for f in lines if ".dcm" in f.placeholderText).text = str(self.src)
                    next(f for f in lines if "结果目录" in f.placeholderText).text = str(self.out)
                    return 1
                tree = slicer.util.findChildren(d, className="QTreeWidget")[0]
                go = next(
                    b
                    for b in slicer.util.findChildren(d, className="QPushButton")
                    if b.text == i18n.tr("Open selected")
                )
                self.assertEqual(tree.topLevelItemCount, 3)
                self.assertTrue(go.enabled)
                boxes[0].currentIndex = 3
                self.assertEqual(tree.topLevelItemCount, 1)
                self.assertFalse(go.enabled)
                boxes[0].currentIndex = 2
                self.assertEqual(tree.topLevelItemCount, 0)
                self.assertFalse(go.enabled)
                boxes[0].currentIndex = 1
                self.assertEqual(tree.topLevelItemCount, 2)
                lines[0].text = "b"
                self.assertEqual(tree.topLevelItemCount, 1)
                self.assertIn("B", tree.currentItem().text(0))
                self.assertTrue(go.enabled)
                return 1

            return SimpleNamespace(
                exec_=execute, accept=d.accept, reject=d.reject, deleteLater=d.deleteLater
            ), qt.QVBoxLayout(d)

        with patch.object(dr_ui, "dialog", fake_dialog):
            u.batch_setup()
        self.assertEqual(len(calls), 2)
        with patch.object(dr_ui, "dialog", fake_dialog):
            for _ in range(8):
                u.batch_list()
                qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.DeferredDelete)
        self.assertEqual(len(calls), 10)
        self.assertEqual(u.session.dr_queue[1], 1)
        self.assertIn("2/3", u.batch_pick.text)
        self.assertEqual(u.session.template["id"], "dx")
        u.batch_prev.click()
        self.assertEqual(u.session.dr_queue[1], 0)
        self.assertTrue(u.vol_pick.currentText.startswith("#001  A"))
        u.batch_next.click()
        self.assertEqual(u.session.dr_queue[1], 1)
        self.assertTrue(u.vol_pick.currentText.startswith("#002  B"))
        u.batch_todo.click()
        self.assertEqual(u.session.dr_queue[1], 0)

    def test_csv_includes_orphans_and_neutralizes_formula(self):
        import csv

        (self.src / "=abc.seg.nrrd").write_bytes(b"unmatched")
        w = dr_batch.Worklist(self.src, self.out, dx())
        self.assertEqual(len(w.orphans), 1)
        path = self.out / "进度.csv"
        with patch.object(
            dr_ui, "qt", SimpleNamespace(QFileDialog=SimpleNamespace(getSaveFileName=lambda *a: str(path)))
        ):
            self.u.export_queue(w, None)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1][2], "待复核")
        self.assertEqual(rows[-1][2], "未配对")
        self.assertTrue(rows[-1][1].startswith("'="))

    def test_external_change_during_serialization_prevents_overwrite(self):
        u, s = self.start()
        s.set_value(None, "finding", "positive")
        original = s.mask
        target = self.work.rows[0].result

        def write_elsewhere(sid):
            if not target.exists():
                target.write_bytes(b"another export")
            return original(sid)

        with patch.object(s, "mask", write_elsewhere):
            with self.assertRaisesRegex(model.ValidationError, "未覆盖"):
                u.write_result(False)
        self.assertEqual(target.read_bytes(), b"another export")
        self.assertTrue(s.dirty)
        self.assertEqual([p.resolve() for p in self.out.iterdir()], [target.resolve()])

    def test_inverted_switch_language_and_preserve_activity(self):
        u, s = self.start()
        state = s.case["template"].copy()
        d = s.volume.GetDisplayNode()
        u.multi_button.click()
        views.window_level(s.volume, 1050, 402)
        for lang in ("en", "zh", "en", "zh"):
            u.toggle_language()
            self.assertEqual(i18n.language(), lang)
            self.assertIs(u.session, s)
            self.assertTrue(u.multi_button.checked)
            self.assertEqual(u.multi_button.text, i18n.tr("Invert"))
            self.assertEqual(d.GetColorNodeID(), views.INVERTED_GREY)
            self.assertEqual((d.GetWindow(), d.GetLevel()), (1050, 402))
            self.assertIn(i18n.tr("To review"), u.vol_pick.currentText)
            self.assertEqual(u.batch_button.text, i18n.tr("Batch"))
            self.assertFalse(u.template_pick.enabled)
            self.assertEqual(state, s.template)
            self.assertFalse(s.dirty)
        self.assertTrue(u.write_result(False))
        self.assertIn(i18n.tr("Draft saved"), u.batch_pick.text)
        self.assertTrue(u.open_entry(self.work, 1))
        self.assertFalse(u.multi_button.checked)

    def test_select_filter_and_undo_independent_masks(self):
        u, s = self.start()
        self.assertEqual(s.layer_mode, "selected")

        def visible():
            display = s.segmentation.GetDisplayNode()
            return {o["class_id"] for o in s.items if display.GetSegmentVisibility(o["id"])}

        self.assertEqual(len(visible()), 1)
        for which in ["class:lesion", "class:other", "class:anatomy"]:
            u.layers.currentIndex = u.layer_ids.index(which)
            self.assertEqual(visible(), {which[6:]})
            self.assertEqual(s.current["class_id"], which[6:])
            self.assertTrue(u.seg_body.enabled)
        u.layers.currentIndex = u.layer_ids.index("none")
        self.assertFalse(visible())
        self.assertFalse(u.seg_body.enabled)
        u.seg_pick.currentIndex = (u.seg_pick.currentIndex + 1) % 3
        self.assertTrue(u.seg_body.enabled)
        self.assertEqual(len(visible()), 1)
        u.layers.currentIndex = u.layer_ids.index("all")
        self.assertEqual(len(visible()), 3)
        self.assertFalse(s.dirty)
        self.assertTrue(u.tabs.isTabEnabled(u.POINTS))

    def test_update_backup_and_complete_guard(self):
        u, s = self.start()
        s.set_value(None, "finding", "positive")
        self.assertTrue(u.write_result(False))
        dest = self.work.rows[0].result
        draft = dest.read_bytes()
        self.assertTrue(u.write_result(True))
        current = dest.read_bytes()
        self.assertNotEqual(draft, current)
        self.assertEqual(self.work.rows[0].state, "complete")
        self.assertIn(i18n.tr("Complete"), u.vol_pick.currentText)
        hist = self.out.with_name(self.out.name + "_history")
        self.assertEqual([f.read_bytes() for f in hist.iterdir()], [draft])
        with patch.object(tasks, "confirm", return_value=False):
            self.assertFalse(u.write_result(False))
        self.assertEqual(dest.read_bytes(), current)
        self.assertTrue(u.open_entry(self.work, 1))
        (self.src / "A/A_objects.seg.nrrd").write_bytes(b"bad mask")
        reread = dr_batch.Worklist(self.src, self.out, dx())
        self.assertTrue(u.open_entry(reread, 0))
        self.assertEqual(len(u.session.items), 3)
        self.assertFalse(u.session.issues())
        self.assertEqual(u.session.case["image_values"]["finding"], "positive")

    def test_save_before_moving_then_todo(self):
        u, s = self.start()
        s.set_value(None, "finding", "positive")
        with patch.object(dr_ui, "confirm", return_value=True):
            self.assertTrue(u.batch_step(1))
        self.assertEqual(self.work.rows[0].state, "draft")
        self.assertEqual(len(u.sessions), 1)
        u.session.set_value(None, "finding", "positive")
        self.assertTrue(u.write_result(True))
        self.assertTrue(u.batch_step(1, True))
        self.assertEqual(u.session.dr_queue[1], 0)
        self.assertEqual(u.session.case["image_values"]["finding"], "positive")
        self.assertEqual(len(u.sessions), 1)
        self.assertFalse(u.batch_step(1, True))

    def test_custom_template_forward_and_reopen(self):
        t = dx()
        t["id"] = "custom_v2"
        t["name"] = "Local views · 自定义"
        t["classes"][0]["name"] = "Custom lesion"
        queue = dr_batch.Worklist(self.src, self.out, t)
        self.assertTrue(self.u.open_entry(queue, 0))
        self.assertEqual(self.u.session.template, t)
        self.assertEqual(self.u.session.template["classes"][0]["name"], "Custom lesion")
        self.assertTrue(self.u.write_result(False))
        changed = dx()
        changed["id"] = t["id"]
        self.assertTrue(dr_batch.Worklist(self.src, self.out, changed).rows[0].error)
        self.assertFalse(dr_batch.Worklist(self.src, self.out, dx()).rows[0].signature)
