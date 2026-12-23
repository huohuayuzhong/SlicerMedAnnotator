"""Real MRML and VTK activity tests. No input files, main window or on-screen interactions needed."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import numpy as np
import qt
import slicer
import vtk

from MedAnnotatorLib import bundle, masks, model
from MedAnnotatorLib.activity import Activity
from MedAnnotatorLib.scene import Session
from MedAnnotatorLib.workbench import Workbench
from slicer_scene import synthetic, template


@unittest.skipUnless(slicer.app.testingEnabled(), "Dedicated Slicer test process only")
class ActivityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "qa.medanno.zip"
        self.volume = synthetic()
        self.addCleanup(slicer.mrmlScene.RemoveNode, self.volume)
        self.s = Session(self.volume, template("general"))
        self.addCleanup(self.s.dispose)

    def stored(self):
        with bundle.Bundle(self.path) as reader:
            reader.verify()
            self.assertIsNotNone(reader.activity)
            return reader.activity

    def test_save_counts_atomicity_and_reopen(self):
        s = self.s
        s.set_value(None, "finding", "positive")
        s.set_value(None, "finding", "positive")
        s.set_value(None, "unused", "")
        box = s.geometry.box_from_drag([20, 12, 5], [64, 41, 5], 2, 15)
        sid = s.add_instance("lesion", box)["id"]
        s.set_box(sid, copy.deepcopy(box))
        s.set_value(sid, "side", "left")
        s.set_class(sid, "lesion")
        s.select(sid)
        s.undo()
        s.set_value(sid, "side", "right")
        s.activity.auxiliary()
        result = s.save(self.path)
        first = self.stored()
        self.assertEqual(first["save_count"], 1)
        self.assertEqual(first["open_count"], 1)
        self.assertEqual(first["totals"]["effective_steps"], 5)
        self.assertEqual(first["totals"]["total_steps"], 6)
        self.assertEqual(first["totals"]["undo_steps"], 1)
        self.assertFalse(s.dirty)
        with zipfile.ZipFile(self.path) as z:
            self.assertEqual(z.namelist(), ["annotations.json"])
            self.assertEqual(json.loads(z.read("annotations.json")), result)
            self.assertEqual(json.loads(z.comment), first)
        original = self.path.read_bytes()
        with self.assertRaises(model.ValidationError):
            s.save(self.path.with_suffix(".wrong"))
        self.assertEqual(s.activity.save_count, 1)
        self.assertEqual(original, self.path.read_bytes())
        s.save(self.path, complete=True)
        done = self.stored()
        self.assertEqual(done["save_count"], 2)
        self.assertEqual([h["status"] for h in done["recent_saves"]], ["draft", "complete"])
        self.assertEqual(done["totals"]["total_steps"], 6)
        restored = Session.load(self.volume, self.path)
        self.addCleanup(restored.dispose)
        restored.rename(sid, "QA")
        restored.save(self.path)
        resumed = self.stored()
        self.assertEqual(resumed["task_id"], first["task_id"])
        self.assertEqual(resumed["open_count"], 2)
        self.assertEqual(resumed["save_count"], 3)
        self.assertEqual(resumed["session"]["total_steps"], 1)
        self.assertEqual(resumed["totals"]["effective_steps"], 6)
        self.assertEqual(resumed["totals"]["total_steps"], 7)

    def test_native_strokes_undo_redo_and_delete(self):
        s = self.s
        sid = s.add_instance("lesion")["id"]
        s.ensure_segment(sid)
        block = np.ones((2, 3, 5), np.uint8)
        a = [10, 20, 4]
        b = [11, 20, 4]
        s.set_mask(sid, a, block)
        s.set_mask(sid, a, block)
        self.assertEqual(s.activity.total_steps, 2)

        def stroke(start, kind="mask"):
            s.activity.gesture_start()
            masks.set_crop(s.segmentation, sid, s.geometry, start, block)
            self.assertTrue(s._mask_pending)
            s._mask_changed(None)  # multiple VTK events, one stroke
            self.assertTrue(s.flush_masks(step=kind))
            self.assertFalse(s.flush_masks(force=True))
            s.activity.gesture_end()

        stroke(b)
        stroke(a, "undo")
        stroke(b, "redo")
        s.save(self.path)
        info = self.stored()
        self.assertEqual(info["session"]["added_voxels"], 48)
        self.assertEqual(info["session"]["removed_voxels"], 18)
        self.assertEqual(info["session"]["changed_voxels"], 66)
        self.assertEqual(info["session"]["undo_steps"], 1)
        self.assertEqual(info["session"]["redo_steps"], 1)
        self.assertEqual(info["session"]["effective_steps"], 5)
        self.assertEqual(info["session"]["total_steps"], 5)
        self.assertEqual(info["net_changed_voxels"], 30)
        opened = Session.load(self.volume, self.path)
        self.addCleanup(opened.dispose)
        opened.save(self.path)
        imported = self.stored()
        self.assertEqual(imported["session"]["changed_voxels"], 0)
        self.assertEqual(imported["session"]["total_steps"], 0)
        self.assertEqual(imported["net_changed_voxels"], 0)
        # A native edit with a missed event is still detected at the next save.
        with opened.quiet():
            masks.set_crop(opened.segmentation, sid, opened.geometry, a, block)
        opened.save(self.path)
        self.assertEqual(self.stored()["net_changed_voxels"], 12)
        opened.set_mask(sid, b, block)
        opened.save(self.path)
        restored = self.stored()
        self.assertEqual(restored["net_changed_voxels"], 0)
        self.assertEqual(restored["session"]["changed_voxels"], 24)
        opened.delete_instance(sid)
        opened.save(self.path)
        removed = self.stored()
        self.assertEqual(removed["session"]["removed_voxels"], 42)
        self.assertEqual(removed["session"]["effective_steps"], 3)
        self.assertEqual(removed["net_changed_voxels"], 30)
        self.assertEqual(removed["totals"]["changed_voxels"], 120)

    def test_overlapping_instances_and_restore(self):
        s = self.s
        box = s.geometry.box_from_drag([20, 12, 5], [64, 41, 5], 2, 15)
        sid = s.add_instance("lesion", box)["id"]
        self.assertEqual(s.threshold(sid, 75, 95, True), 3600)
        sid2 = s.add_instance("anatomy")["id"]
        s.set_mask(sid2, [26, 18, 4], np.ones((2, 5, 7), np.uint8))
        s.save(self.path)
        info = self.stored()
        self.assertEqual(info["net_changed_voxels"], 3670)
        self.assertEqual(info["totals"]["changed_voxels"], 3670)
        self.assertEqual(info["totals"]["effective_steps"], 4)
        s.close()
        restored = Session.find_saved(self.volume)
        self.addCleanup(restored.close)
        restored.save(self.path)
        again = self.stored()
        self.assertEqual(again["task_id"], info["task_id"])
        self.assertEqual(again["save_count"], 2)
        self.assertEqual(again["session"]["effective_steps"], 0)
        self.assertEqual(again["net_changed_voxels"], 0)
        self.assertEqual(again["totals"]["changed_voxels"], 3670)

    def test_legacy_and_invalid_metadata_recover(self):
        s = self.s
        s.set_value(None, "finding", "positive")
        bundle.write_bundle(self.path, s.case, s.mask)
        for raw in (b"", b'{"format":"bogus"}', b"\xff"):
            with zipfile.ZipFile(self.path, "a") as z:
                z.comment = raw
            with bundle.Bundle(self.path) as reader:
                self.assertIsNone(reader.activity)
            opened = Session.load(self.volume, self.path)
            self.addCleanup(opened.dispose)
            self.assertEqual(opened.case["image_values"], s.case["image_values"])
            self.assertEqual(opened.activity.save_count, 0)
            opened.save(self.path)
            self.assertEqual(self.stored()["session"]["effective_steps"], 0)

    def test_landmark_edits_and_failed_completion(self):
        v = synthetic(True)
        self.addCleanup(slicer.mrmlScene.RemoveNode, v)
        s = Session(v, template("leg"))
        self.addCleanup(s.dispose)
        key = s.template["landmarks"]["points"][0]["id"]
        s.set_point(None, key, [10, 20, 0])
        s.set_point(None, key, [10, 20, 0])
        self.assertEqual(s.activity.total_steps, 1)
        with self.assertRaises(model.ValidationError):
            s.save(self.path, complete=True)
        self.assertFalse(self.path.exists())
        self.assertEqual(s.activity.save_count, 0)
        node = s.nodes["points:image"]
        node.SetNthControlPointPositionWorld(0, s.geometry.ras([20.25, 30, 0]))
        node.InvokeEvent(node.PointEndInteractionEvent)
        curve = s.add_curve("QA", [[10, 20, 0], [21, 32, 0], [28, 36, 0]])
        s.nodes["curve:" + curve["id"]].SetNthControlPointPositionWorld(1, s.geometry.ras([32, 30, 0]))
        s.save(self.path)
        stats = self.stored()
        self.assertEqual(stats["save_count"], 1)
        self.assertEqual(stats["totals"]["effective_steps"], 4)
        self.assertEqual(stats["totals"]["total_steps"], 4)
        self.assertEqual(stats["totals"]["changed_voxels"], 0)

    def test_interaction_grouping_and_tool_controls(self):
        host = qt.QWidget()
        host.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        self.addCleanup(host.deleteLater)
        ui = Workbench(qt.QVBoxLayout(host))
        self.addCleanup(ui.cleanup)
        ui.entered = True
        ui.volumes = [self.volume]
        ui.set_active(self.s)
        page = "activity.html" if (Path(__file__).resolve().parents[1] /
                                   "MedAnnotator/Resources/Help/activity.html").exists() else "操作统计.html"
        self.assertTrue(Path(ui.manual_url(page).toLocalFile()).is_file())
        ui.set_diameter(10)
        ui.record_diameter()
        ui.guide_toggle.click()
        ui.ensure_guides()
        ui.activity_monitor.tab(1)
        ui.refresh_all()
        self.assertEqual(self.s.activity.total_steps, 3)
        self.assertEqual(self.s.activity.totals()["effective_steps"], 0)
        self.assertFalse(self.s.dirty)
        interactor = vtk.vtkRenderWindowInteractor()
        bindings = []
        ui.activity_monitor.bind(interactor, bindings)
        for owner, tag in bindings:
            self.addCleanup(owner.RemoveObserver, tag)
        sid = self.s.add_instance("lesion")["id"]
        seg = self.s.ensure_segment(sid)
        for n in range(3):
            interactor.InvokeEvent("LeftButtonPressEvent")
            for size in (1, 2, 4):
                masks.set_crop(seg, sid, self.s.geometry, [10 + n, 10, 2],
                               np.ones((1, 2, size), np.uint8))
                ui.settle_masks()
            interactor.InvokeEvent("LeftButtonReleaseEvent")
        # No event pumping between strokes. Each new press settles its predecessor.
        ui.activity_monitor.finish_pointer()
        self.s.save(self.path)
        stats = self.stored()
        self.assertEqual(stats["totals"]["total_steps"], 7)
        self.assertEqual(stats["totals"]["effective_steps"], 4)
        self.assertEqual(stats["totals"]["changed_voxels"], 16)
        self.assertEqual(stats["net_changed_voxels"], 8)
        self.assertIn("00:", ui.status.toolTip)
        ui.exit()

    def test_real_segment_editor_history_and_focus_loss(self):
        host = qt.QWidget()
        host.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        self.addCleanup(host.deleteLater)
        ui = Workbench(qt.QVBoxLayout(host))
        self.addCleanup(ui.cleanup)
        ui.volumes = [self.volume]
        ui.entered = True
        ui.set_active(self.s)
        monitor = ui.activity_monitor
        monitor.window = host
        host.installEventFilter(monitor)
        self.s.activity.foreground(True)
        qt.QApplication.sendEvent(host, qt.QEvent(qt.QEvent.WindowDeactivate))
        self.assertFalse(self.s.activity._foreground)
        box = self.s.geometry.box_from_drag([20, 12, 5], [64, 41, 5], 2, 15)
        self.s.add_instance("lesion", box)
        ui.apply_threshold(75, 95, True)
        ui.history_seg(False)
        self.assertEqual(self.s.mask_changes.net_changed(), 0)
        ui.history_seg(True)
        self.s.save(self.path)
        stats = self.stored()
        self.assertEqual(stats["session"]["total_steps"], 4)
        self.assertEqual(stats["session"]["effective_steps"], 4)
        self.assertEqual(stats["session"]["undo_steps"], 1)
        self.assertEqual(stats["session"]["redo_steps"], 1)
        self.assertEqual(stats["session"]["added_voxels"], 7200)
        self.assertEqual(stats["session"]["removed_voxels"], 3600)
        self.assertEqual(stats["net_changed_voxels"], 3600)
        self.assertFalse(host.visible)
        ui.exit()

    def test_workbench_view_input_and_switch(self):
        # A hidden parent allows construction and signal tests even with --no-main-window.
        host = qt.QWidget()
        host.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        self.addCleanup(host.deleteLater)
        ui = Workbench(qt.QVBoxLayout(host))
        self.addCleanup(ui.cleanup)
        ui.entered = True
        ui.volumes = [self.volume]
        s = self.s
        now = [0]
        s.activity = Activity(clock=lambda: now[0])
        ui.set_active(s)
        ui.refresh_all()
        self.assertEqual(s.activity.total_steps, 0)
        self.assertIs(ui.activity_monitor.current, s.activity)
        ui.apply_window({"name": "QA", "width": 1600, "level": -600}, _automatic=True)
        self.assertEqual(s.activity.total_steps, 0)
        ui.apply_window({"name": "QA", "width": 1200, "level": 100})
        self.assertEqual(s.activity.total_steps, 1)
        self.assertEqual(s.activity.totals()["effective_steps"], 0)
        ui.tools.mpr.toggle_follow()
        ui.tools.mpr.toggle_controls()
        self.assertEqual(s.activity.total_steps, 3)
        interactor = vtk.vtkRenderWindowInteractor()
        bindings = []
        ui.activity_monitor.bind(interactor, bindings)
        for owner, tag in bindings:
            self.addCleanup(owner.RemoveObserver, tag)
        interactor.InvokeEvent("LeftButtonPressEvent")
        for _ in range(35):
            interactor.InvokeEvent("MouseMoveEvent")
        s.set_value(None, "finding", "positive")
        interactor.InvokeEvent("LeftButtonReleaseEvent")
        slicer.app.processEvents()
        self.assertIsNone(ui.activity_monitor.pointer)
        self.assertEqual(s.activity.total_steps, 4)
        self.assertEqual(s.activity.totals()["effective_steps"], 1)
        for _ in range(12):
            interactor.InvokeEvent("MouseWheelForwardEvent")
            now[0] += 20
        now[0] += 500
        interactor.InvokeEvent("MouseWheelBackwardEvent")
        self.assertEqual(s.activity.total_steps, 6)
        # Simulate foreground clock independent of the host (which must stay hidden).
        s.activity.foreground(True)
        s.activity.touch()
        now[0] += 1200
        v = synthetic(True)
        self.addCleanup(slicer.mrmlScene.RemoveNode, v)
        other = Session(v, template("general"))
        self.addCleanup(other.dispose)
        ui.volumes.append(v)
        ui.set_active(other)
        self.assertIs(ui.activity_monitor.current, other.activity)
        now[0] += 30000
        ui.set_active(s)
        self.assertEqual(s.activity.totals()["window_active_ms"], 1200)
        self.assertEqual(s.activity.totals()["active_ms"], 1200)
        self.assertEqual(other.activity.total_steps, 0)
        self.assertFalse(host.visible)
        self.assertIsNone(qt.QApplication.activeModalWidget())
        ui.exit()
        self.assertIsNone(ui.activity_monitor.current)
