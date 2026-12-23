"""Regressions for repeated series names and left-button ownership. No patient data or visible UI."""

from pathlib import Path
import tempfile, unittest
from types import SimpleNamespace
import slicer, vtk, qt
from slicer_scene import synthetic, template, Session
from MedAnnotatorLib.workbench import Workbench
from MedAnnotatorLib.views import window_level
from MedAnnotatorLib import model, i18n


def grid_template():
    """A synthetic 5 by 4 point grid with an optional finding field."""
    t = template("dx")
    t["id"], t["name"] = "sample_grid", "Test grid"
    t["landmarks"]["points"] = [dict(id=f"p{j}", name=f"Point {j}", required=False) for j in range(20)]
    t["landmarks"]["edges"] = []
    finding = t["image_fields"][0]
    finding["required"] = False
    t["image_fields"] = [finding] + [model.status_field(p) for p in t["landmarks"]["points"]]
    return t


@unittest.skipUnless(slicer.app.testingEnabled(), "Run only with --testing")
class InteractionTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.configure, i18n.language())
        i18n.configure("zh")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.i = slicer.app.applicationLogic().GetInteractionNode()
        self.i.SwitchToViewTransformMode()
        self.host = qt.QWidget()
        self.host.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        self.addCleanup(self.host.deleteLater)
        self.vols = [synthetic(True) for _ in range(6)]
        for k, v in enumerate(self.vols):
            v.SetName("RF Series 1 [1]")
            v.SetAttribute("DICOM.instanceUIDs", "1.2.3.4.56." + str(k))
            self.addCleanup(slicer.mrmlScene.RemoveNode, v)
        self.vol = self.vols[0]
        self.ui = u = Workbench(qt.QVBoxLayout(self.host))
        self.addCleanup(u.cleanup)
        self.addCleanup(self.i.SwitchToViewTransformMode)
        u.volumes = self.vols
        u.entered = True
        self.s = s = Session(self.vol, grid_template())
        u.set_active(s)
        u.tabs.currentIndex = u.POINTS
        u.start_series()
        window_level(self.vol, 800, 120)
        self.ir = vtk.vtkRenderWindowInteractor()
        self.widget = SimpleNamespace(
            mrmlSliceCompositeNode=lambda: SimpleNamespace(GetBackgroundVolumeID=self.vol.GetID)
        )
        u.tools.coords = lambda widget, xy, session: [xy[0], xy[1], 0]
        self.c = u.vol_pick

    def send(self, evt, x=25, y=32, shift=0):
        self.ir.SetEventInformation(x, y, 0, shift, "\0", 0, "")
        return self.ui.tools.handle(self.widget, self.ir, evt)

    def press(self, *a, **kw):
        return self.send("LeftButtonPressEvent", *a, **kw)

    def release(self, *a, **kw):
        return self.send("LeftButtonReleaseEvent", *a, **kw)

    def test_same_name_progress_and_reopen(self):
        u, s, c = self.ui, self.s, self.c
        self.assertEqual(c.count, 6)
        self.assertEqual(len({c.itemText(n).split()[0] for n in range(6)}), 6)
        self.assertIn("未打开", c.itemText(1))
        self.assertIn("已打开", c.currentText)
        self.assertIn("0/20", c.currentText)
        self.press()
        self.release()
        u.choose_state("unlocalizable")
        self.assertIn("2/20", c.currentText)
        self.assertIn("实际落点 1", c.toolTip)
        self.assertIn("未保存", c.currentText)
        path = Path(self.temp.name) / "draft.medanno.zip"
        s.save(path, False)
        self.assertIn("已存草稿", c.currentText)
        u.tools.cancel()
        s.set_value(None, "finding", "positive")
        for p in s.point_missing():
            s.set_point(None, p["id"], None, "unlocalizable")
        self.assertIn("20/20", c.currentText)
        self.assertNotIn("已完成", c.currentText)
        saved = Path(self.temp.name) / "done.medanno.zip"
        s.save(saved, True)
        self.assertIn("已完成", c.currentText)
        self.assertTrue(u.load_path(path))
        self.assertIn("已存草稿", c.currentText)
        self.assertTrue(u.load_path(saved))
        self.assertIn("已完成", c.currentText)
        u.session.set_value(None, "finding", "negative")
        self.assertIn("未保存", c.currentText)
        self.assertNotIn("已完成", c.currentText)
        u.set_active(Session(self.vols[1], grid_template()))
        self.assertIn("未保存", c.itemText(0))
        self.assertIn("已打开", c.itemText(1))
        self.assertEqual(c.currentIndex, 1)
        u.volumes = list(reversed(u.volumes))
        u.sync_volume_pick()
        self.assertIn("#002", c.currentText)
        self.assertIn("#001", c.itemText(5))

    def test_native_window_has_exclusive_left_button(self):
        u, s = self.ui, self.s
        u.choose_state("estimated")
        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        self.assertFalse(u.window_notice.isHidden())
        self.assertFalse(s.editing)
        for _ in range(5):
            self.assertFalse(self.press())
            self.assertFalse(self.send("MouseMoveEvent", 55, 64))
            self.assertFalse(self.release(55, 64))
        self.assertEqual(len(s.case["points"]), 0)
        self.assertFalse(s.dirty)
        self.assertEqual(u.point_key, "p0")
        self.assertEqual(u.armed_state, "estimated")
        u.window_notice.click()
        self.assertFalse(u.tools.native_window())
        self.assertTrue(u.window_notice.isHidden())
        self.assertTrue(self.press())
        self.assertFalse(s.case["points"])
        self.assertTrue(self.release())
        self.assertEqual(s.point_values()["status_p0"], "estimated")
        self.assertEqual(u.point_key, "p1")
        self.assertEqual(len(s.case["points"]), 1)
        u.tools.cancel()
        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        self.assertTrue(s.nodes["points:image"].GetLocked())
        self.i.SwitchToViewTransformMode()
        self.assertFalse(s.nodes["points:image"].GetLocked())

    def test_drag_and_drag_back_do_not_advance(self):
        u, s = self.ui, self.s
        d = self.vol.GetDisplayNode()
        for _ in range(4):
            self.assertTrue(self.press())
            self.assertTrue(self.send("MouseMoveEvent", 45, 55))
            self.assertGreater(d.GetWindow(), 800)
            self.assertGreater(d.GetLevel(), 120)
            self.assertTrue(self.release())
            self.assertEqual(d.GetWindow(), 800)
            self.assertEqual(d.GetLevel(), 120)
        self.press()
        self.release(40, 46)
        self.assertGreater(d.GetWindow(), 800)
        self.assertFalse(s.dirty)
        self.assertFalse(s.case["points"])
        self.assertEqual(u.point_key, "p0")
        self.assertFalse(s.history)
        self.press()
        self.release(26, 33)
        self.assertEqual(s.case["points"]["p0"], [25, 32, 0])
        self.assertEqual(u.point_key, "p1")

    def test_cancel_modifiers_focus_and_mid_press(self):
        u, s = self.ui, self.s
        self.assertFalse(self.press(shift=1))
        self.assertFalse(self.release(shift=1))
        self.press()
        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        self.i.SwitchToViewTransformMode()
        self.release()
        self.press()
        u.activity_monitor.eventFilter(self.host, qt.QEvent(qt.QEvent.WindowDeactivate))
        self.release()
        self.press()
        u.cancel_tool()
        self.release()
        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        u.start_series()
        self.assertFalse(u.tools.native_window())
        self.assertFalse(s.case["points"])
        self.assertEqual(u.point_key, "p0")

    def test_interactor_dispatch(self):
        u, s = self.ui, self.s
        calls = []
        for event in ("LeftButtonPressEvent", "MouseMoveEvent", "LeftButtonReleaseEvent"):
            u.tools._bind(self.widget, self.ir, event)
            self.ir.AddObserver(event, lambda caller, key: calls.append(key), 1.0)

        def gesture():
            for event in ("LeftButtonPressEvent", "MouseMoveEvent", "LeftButtonReleaseEvent"):
                self.ir.SetEventPosition(25, 32)
                self.ir.InvokeEvent(event)

        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        gesture()
        self.assertEqual(len(calls), 3)
        self.assertFalse(s.case["points"])
        self.i.SwitchToViewTransformMode()
        gesture()
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(s.case["points"]), 1)

    def test_help_and_numeric_adjust(self):
        from MedAnnotatorLib import tasks
        from unittest.mock import patch
        from types import SimpleNamespace

        dialogs = []

        def make(*args):
            d = qt.QDialog(self.host)
            d.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
            dialogs.append(d)

            def execute():
                for spin in slicer.util.findChildren(d, className="QDoubleSpinBox"):
                    spin.value = 510.0
                return 0

            return SimpleNamespace(exec_=execute, accept=d.accept, reject=d.reject), qt.QVBoxLayout(d)

        with patch.object(tasks, "dialog", make):
            self.ui.help()
            labels = [w.text for w in slicer.util.findChildren(dialogs[0], className="QLabel")]
            for tip in ("左键拖动调窗", "返回标注", "反色"):
                self.assertTrue(any(tip in text for text in labels), tip)
            self.ui.adjust_window()
            self.assertEqual(self.vol.GetDisplayNode().GetWindow(), 800)
            self.assertEqual(self.vol.GetDisplayNode().GetLevel(), 120)
            self.assertEqual(self.ui.point_key, "p0")
            self.assertFalse(self.s.case["points"])

    def test_zip_loaded_and_click_free_line(self):
        import MedAnnotatorLib

        self.assertEqual(
            Path(MedAnnotatorLib.__file__).resolve().parents[2], Path(__file__).resolve().parents[1]
        )
        self.ui.tools.start("curve")
        self.press()
        self.release(35, 42)
        self.assertFalse(self.ui.tools.vertices)
        self.press()
        self.release()
        self.assertEqual(len(self.ui.tools.vertices), 1)
        self.ui.tools.cancel()
        self.assertFalse(self.ui.tools.vertices)

    def test_two_hundred_alternating_window_drags(self):
        u, s = self.ui, self.s
        for n in range(200):
            if n % 2:
                self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
                self.assertFalse(self.press())
                self.assertFalse(self.release(40, 65))
                self.i.SwitchToViewTransformMode()
            else:
                u.apply_window({"name": "重复", "width": 800, "level": 120})
                self.press()
                self.send("MouseMoveEvent", 15, 10)
                self.release(25, 32)
            self.assertEqual(u.point_key, "p0")
        self.assertFalse(s.case["points"])
        self.assertFalse(s.dirty)
        self.assertEqual(s.activity.totals()["effective_steps"], 0)
        self.press()
        self.release()
        self.release()
        self.assertEqual(len(s.case["points"]), 1)

    def test_threshold_diagonal_and_vertical(self):
        for x, y in [(29, 32), (25, 36), (28, 35), (21, 32), (25, 28)]:
            self.press()
            self.release(x, y)
            self.assertFalse(self.s.case["points"])
        self.press()
        self.release(27, 34)
        self.assertEqual(len(self.s.case["points"]), 1)

    def test_switch_preset_while_pressed(self):
        self.press()
        self.ui.apply_window({"name": "fine", "width": 40.125, "level": -100.5})
        self.release()
        self.assertFalse(self.s.dirty)
        self.assertEqual(self.vol.GetDisplayNode().GetLevel(), -100.5)
        self.press()
        self.ui.apply_window(None)
        self.release()
        self.assertTrue(self.vol.GetDisplayNode().GetAutoWindowLevel())
        self.assertFalse(self.s.dirty)

    def test_change_target_state_mid_click(self):
        self.press()
        self.ui.choose_state("estimated")
        self.release()
        self.assertFalse(self.s.dirty)
        self.assertEqual(self.ui.armed_state, "estimated")
        self.press()
        self.release()
        self.assertEqual(self.s.point_values()["status_p0"], "estimated")

    def test_toolbar_native_place_does_not_drop_landmarks(self):
        self.i.SetCurrentInteractionMode(self.i.Place)
        self.assertFalse(self.press())
        self.assertFalse(self.release())
        self.assertFalse(self.s.dirty)
        self.assertIn("放置", self.ui.window_notice.text)
        self.ui.window_notice.click()
        self.assertEqual(self.i.GetCurrentInteractionMode(), self.i.ViewTransform)

    def test_pending_crop_interrupted_by_wheel_middle_and_ctrl(self):
        u = self.ui
        u.activity_monitor.bind(self.ir, u.tools.bindings, self.widget)
        for evt in ("MouseWheelForwardEvent", "MouseWheelBackwardEvent", "MiddleButtonPressEvent"):
            self.press()
            self.ir.InvokeEvent(evt)
            self.release()
            self.assertFalse(self.s.dirty)
        for k in ("Control", "Alt", "Shift"):
            self.press()
            getattr(self.ir, "Set" + k + "Key")(1)
            u.tools.handle(self.widget, self.ir, "LeftButtonReleaseEvent")
            getattr(self.ir, "Set" + k + "Key")(0)
            self.assertFalse(self.s.dirty)

    def test_foreign_view_and_cross_view(self):
        u = self.ui
        self.press()
        u.tools.handle(object(), self.ir, "LeftButtonReleaseEvent")
        self.assertFalse(self.s.dirty)
        self.press()
        self.widget.mrmlSliceCompositeNode = lambda: SimpleNamespace(GetBackgroundVolumeID=self.vols[1].GetID)
        self.release()
        self.assertFalse(self.press())
        self.assertFalse(self.s.dirty)

    def test_cross_image_pending_and_native_mode(self):
        u = self.ui
        self.press()
        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        other = Session(self.vols[1], grid_template())
        u.set_active(other)
        self.assertFalse(other.editing)
        self.assertFalse(self.release())
        self.assertFalse(self.s.dirty)
        self.assertFalse(other.dirty)
        self.i.SwitchToViewTransformMode()
        self.assertTrue(other.editing)
        self.assertEqual(self.vol.GetDisplayNode().GetWindow(), 800)

    def test_landmark_clicks_with_window_toggle_before_every_point(self):
        for j in range(20):
            self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
            self.press()
            self.release(65, 46)
            self.ui.window_notice.click()
            self.press(25 + j, 32)
            self.release(25 + j, 32)
            self.assertEqual(len(self.s.case["points"]), j + 1)
        self.assertFalse(self.ui.tools.mode)
        self.assertFalse(self.s.point_missing())
        self.assertEqual(self.s.activity.totals()["effective_steps"], 20)

    def test_seed_window_motion_and_cancel(self):
        u = self.ui
        got = []
        u.commit_seed = got.append
        u.tools.start("seed")
        self.press()
        self.release(25, 65)
        self.assertFalse(got)
        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        self.assertFalse(self.press())
        self.release()
        self.assertFalse(got)
        self.i.SwitchToViewTransformMode()
        self.press()
        self.release()
        self.assertEqual(got, [[25, 32, 0]])

    def test_numeric_window_confirm_recall_and_auto_cancel(self):
        from MedAnnotatorLib import tasks
        from unittest.mock import patch

        u = self.ui
        display = self.vol.GetDisplayNode()
        edits = iter([(320, -10, 0), (1300.25, -510.5, 1), (500, 10, 0)])

        def make(*args):
            d = qt.QDialog(self.host)
            d.setAttribute(qt.Qt.WA_DontShowOnScreen, True)

            def execute():
                w, l, result = next(edits)
                slicer.util.findChild(d, "MedAnnotatorWidth").value = w
                slicer.util.findChild(d, "MedAnnotatorLevel").value = l
                self.assertEqual((display.GetWindow(), display.GetLevel()), (w, l))
                return result

            return SimpleNamespace(exec_=execute, accept=d.accept, reject=d.reject), qt.QVBoxLayout(d)

        with patch.object(tasks, "dialog", make):
            u.apply_window(None)
            u.adjust_window()
            self.assertTrue(display.GetAutoWindowLevel())
            self.assertIsNone(u.custom_window)
            u.adjust_window()
            u.apply_window({"name": "检查", "width": 320, "level": 0})
            u.adjust_window()
            self.assertEqual((display.GetWindow(), display.GetLevel()), (320, 0))
            u.custom_button.click()
            self.assertEqual((display.GetWindow(), display.GetLevel()), (1300.25, -510.5))
        self.assertFalse(self.s.dirty)
        self.assertEqual(u.point_key, "p0")
