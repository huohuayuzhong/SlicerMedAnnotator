"""Run as MA_SUITE=native_feedback.py in a separate --testing --no-main-window process.
A real Slicer layout and segment editor receive interactor events, without desktop I/O.
"""

import copy
import sys
import traceback
import unittest
from unittest.mock import patch

import numpy as np
import qt
import slicer
from slicer_scene import template, Session
from slicer_ui import Slice, events
from MedAnnotatorLib import model, widgets, i18n
from slicer_interaction import grid_template
from MedAnnotatorLib.dr_ui import remove_volume
from MedAnnotatorLib.workbench import Workbench
from MedAnnotatorLib.views import window_level, show_volume


@unittest.skipUnless(
    slicer.app.testingEnabled() and not slicer.util.mainWindow(), "Needs isolated headless Slicer"
)
class SliceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        i18n.configure("zh")
        cls.host = host = qt.QWidget()
        host.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        host.resize(1300, 860)
        layout = qt.QHBoxLayout(host)
        cls.panel = panel = qt.QWidget()
        panel.setFixedWidth(440)
        cls.form = qt.QVBoxLayout(panel)
        layout.addWidget(panel)
        view = qt.QWidget()
        layout.addWidget(view)
        lm = slicer.app.layoutManager()
        if not lm:
            lm = slicer.qSlicerLayoutManager(view)
            slicer.app.setLayoutManager(lm)
        lm.setViewport(view)
        lm.setMRMLScene(slicer.mrmlScene)
        lm.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutOneUpRedSliceView)
        host.show()
        events()

    @classmethod
    def tearDownClass(cls):
        cls.host.hide()

    def setUp(self):
        self.err = []

        def hook(*a):
            self.err.append("".join(traceback.format_exception(*a)))

        for mock in [patch.object(sys, "excepthook", hook), patch.object(widgets, "report", self.err.append)]:
            mock.start()
            self.addCleanup(mock.stop)
        self.i = slicer.app.applicationLogic().GetInteractionNode()
        self.i.SwitchToViewTransformMode()
        self.u = Workbench(self.form)
        self.u.entered = True
        self.u.activity_monitor.enter()

    def tearDown(self):
        self.i.SwitchToViewTransformMode()
        u = self.u
        sessions = list(u.sessions.values())
        u.cleanup()
        for s in sessions:
            s.dispose()
            remove_volume(s.volume)
        u.frame.hide()
        u.frame.deleteLater()
        events()
        self.assertFalse(self.err, list(map(str, self.err)))

    def start(self, kind="grid", depth=1):
        u = self.u
        a = np.indices((depth, 96, 128), dtype=np.int16)[2] * 8
        v = slicer.util.addVolumeFromArray(a, np.diag([-1.0, -1.0, 1.0, 1.0]), "RF Series 1 [1]")
        u.volumes.append(v)
        s = self.s = Session(v, grid_template() if kind == "grid" else template(kind))
        u.set_active(s)
        show_volume(v)
        u.tabs.currentIndex = u.POINTS if kind == "grid" else u.INSTANCES
        events()
        u.tools.connect()
        if kind == "grid":
            u.start_series()
        self.sl = Slice(s)
        self.d = v.GetDisplayNode()
        window_level(v, 800, 120)
        return u, s, self.sl

    def adjust(self):
        self.i.SetCurrentInteractionMode(self.i.AdjustWindowLevel)
        events()
        self.assertTrue(self.u.window_notice.visible)
        self.assertFalse(self.s.editing)

    def native_drag(self):
        start = (self.d.GetWindow(), self.d.GetLevel())
        self.sl.drag([20, 20, 0], [64, 52, 0])
        self.assertNotEqual(start, (self.d.GetWindow(), self.d.GetLevel()))

    def test_window_polarity_and_displayed_grays(self):
        from vtk.util.numpy_support import vtk_to_numpy
        from MedAnnotatorLib import views

        u, s, sl = self.start()
        d = self.d
        original = slicer.util.arrayFromVolume(s.volume).copy()
        self.assertEqual(u.multi_button.text, i18n.tr("Invert"))
        self.assertTrue(u.multi_button.checkable)
        self.assertEqual(d.GetColorNodeID(), views.GREY)
        window_level(s.volume, 800, 504)  # Test pattern spans 0..1016. Include both saturated ends.

        def screen():
            events(5)
            port = sl.w.sliceLogic().GetBackgroundLayer().GetImageDataConnection()
            p = port.GetProducer()
            p.Update()
            img = p.GetOutputDataObject(port.GetIndex())
            a = vtk_to_numpy(img.GetPointData().GetScalars()).copy()
            self.assertEqual(a.shape[1], 4)
            self.assertGreater(int(a[:, 0].max()), 220)
            return a

        before = screen()
        note = copy.deepcopy(s.case)
        u.multi_button.click()
        after = screen()
        self.assertTrue(u.multi_button.checked)
        self.assertEqual(d.GetColorNodeID(), views.INVERTED_GREY)
        self.assertEqual((d.GetWindow(), d.GetLevel()), (800, 504))
        inside = (before[:, 3] == 255) & (after[:, 3] == 255)
        self.assertGreater(np.sum(inside), 500)
        np.testing.assert_allclose(before[inside, :3].astype(int) + after[inside, :3], 255, atol=1)
        self.assertEqual(s.case, note)
        self.assertFalse(s.dirty)
        u.multi_button.click()
        self.assertFalse(u.multi_button.checked)
        self.assertEqual(d.GetColorNodeID(), views.GREY)
        np.testing.assert_array_equal(screen(), before)
        np.testing.assert_array_equal(slicer.util.arrayFromVolume(s.volume), original)

    def test_toggle_while_marking_and_native_window(self):
        u, s, sl = self.start()
        buttons = self.toolbar()
        u.choose_state("estimated")
        target = u.point_key
        sl.send("LeftButtonPressEvent", [18, 24, 0])
        u.multi_button.click()
        sl.send("LeftButtonReleaseEvent", [18, 24, 0])
        self.assertFalse(s.case["points"])
        self.assertTrue(u.multi_button.checked)
        buttons["Window/level"].trigger()
        events()
        self.assertTrue(u.tools.native_window())
        for i in range(4):
            u.multi_button.click()
            self.assertTrue(u.tools.native_window())
            self.native_drag()
            self.assertEqual(u.point_key, target)
            self.assertFalse(s.case["points"])
        u.window_notice.click()
        self.assertEqual(u.armed_state, "estimated")
        sl.click([20, 35, 0])
        self.assertEqual(list(s.case["points"]), [target])
        self.assertEqual(s.case["image_values"]["status_" + target], "estimated")
        for _ in range(100):
            u.multi_button.click()
        u.apply_window(None)
        self.assertTrue(self.d.GetAutoWindowLevel())
        self.assertTrue(u.multi_button.checked)
        u.multi_button.click()
        self.assertTrue(self.d.GetAutoWindowLevel())
        self.assertEqual(len(s.case["points"]), 1)

    def test_inversion_exit_and_external_color(self):
        from MedAnnotatorLib import views

        u, s, sl = self.start()
        u.multi_button.click()
        self.assertEqual(self.d.GetColorNodeID(), views.INVERTED_GREY)
        u.exit()
        self.assertEqual(self.d.GetColorNodeID(), views.GREY)
        u.enter()
        self.assertFalse(u.multi_button.checked)
        u.multi_button.click()
        external = slicer.mrmlScene.GetNodeByID("vtkMRMLColorTableNodeRainbow")
        self.assertTrue(external)
        self.d.SetAndObserveColorNodeID(external.GetID())
        self.assertIsNone(u.inverted_display)
        self.assertFalse(u.multi_button.checked)
        with self.assertRaises(model.ValidationError):
            u.view_action()
        u.exit()
        self.assertEqual(self.d.GetColorNodeID(), external.GetID())

    def test_four_up_stays_available_for_volumes(self):
        u, s, sl = self.start("lung", depth=16)
        self.assertEqual(u.multi_button.text, "四窗")
        self.assertFalse(u.multi_button.checkable)
        u.single_view()
        u.multi_button.click()
        events()
        self.assertEqual(u.lm.layout, slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
        self.assertIsNone(u.inverted_display)

    def test_continuous_native_adjust_and_resume(self):
        u, s, sl = self.start()
        for j in range(6):
            before = copy.deepcopy(s.case["points"])
            target = u.point_key
            self.adjust()
            self.native_drag()
            self.assertEqual(s.case["points"], before)
            self.assertEqual(u.point_key, target)
            u.window_notice.click()
            self.assertFalse(u.tools.native_window())
            self.assertEqual(u.tools.mode, "point")
            sl.drag([30, 40, 0], [75, 65, 0])
            self.assertEqual(s.case["points"], before)
            sl.click([40 + j * 7, 55, 0])
            self.assertEqual(len(s.case["points"]), j + 1)

    def test_native_change_between_press_release_and_reconnect(self):
        u, s, sl = self.start()
        sl.send("LeftButtonPressEvent", [20, 20, 0])
        self.assertTrue(u.tools.pending)
        self.adjust()
        sl.send("LeftButtonReleaseEvent", [20, 20, 0])
        self.assertIsNone(u.tools.pending)
        self.assertFalse(s.case["points"])
        u.window_notice.click()
        for _ in range(5):
            u.tools.connect()
        u.start_series()
        sl.click([51, 28, 0])
        self.assertEqual(len(s.case["points"]), 1)

    def test_box_cancel_and_locked_overlay(self):
        u, s, sl = self.start("dx")
        u.draw(False)
        sl.send("LeftButtonPressEvent", [21, 22, 0])
        sl.send("MouseMoveEvent", [72, 56, 0])
        self.assertTrue(u.tools.preview)
        self.adjust()
        sl.send("LeftButtonReleaseEvent", [72, 56, 0])
        self.assertFalse(s.items)
        self.assertFalse(u.tools.preview)
        self.assertFalse(s.dirty)
        u.draw(False)
        self.assertFalse(u.tools.native_window())
        sl.drag([18, 17, 0], [72, 56, 0])
        self.assertEqual(len(s.items), 1)
        self.assertIn(s.current["class_id"], [c["id"] for c in s.template["classes"]])
        first = copy.deepcopy(s.items)
        self.adjust()
        self.native_drag()
        self.assertEqual(first, s.items)
        self.i.SwitchToViewTransformMode()
        u.undo()
        self.assertFalse(s.items)

    def masks(self):
        u, s, sl = self.start("dx")
        ids = []
        for key in ("lesion", "anatomy"):
            sid = s.add_instance(key)["id"]
            s.set_mask(sid, [16, 16, 0], np.ones((1, 16, 16), np.uint8))
            ids.append(sid)
        s.select(ids[0])
        u.tabs.currentIndex = u.MASKS
        events()
        return u, s, sl, ids

    def test_tool_change_releases_editor_events(self):
        u, s, sl, ids = self.masks()
        for name in ("Paint", "Erase", "Scissors", "Draw", "Level tracing", "Threshold", "Smoothing"):
            with self.subTest(tool=name):
                window_level(s.volume, 800, 120)
                u.activate_effect(name)
                self.assertFalse(u.tools.native_window())
                self.assertEqual(u.effect_name, name)
                self.adjust()
                self.assertFalse(u.effect_name)
                self.assertFalse(u.editor.activeEffect())
                self.native_drag()
                for sid in ids:
                    self.assertEqual(int(s.mask(sid)[1].sum()), 256)

    def test_brush_erase_overlap_undo(self):
        u, s, sl, (first, second) = self.masks()
        self.adjust()
        u.effects["Paint"].click()
        self.assertFalse(u.tools.native_window())
        u.diameter.value = 8
        sl.drag([20, 24, 0], [72, 24, 0])
        self.adjust()
        self.native_drag()
        added = int(s.mask(first)[1].sum())
        self.assertGreater(added, 256)
        self.assertEqual(int(s.mask(second)[1].sum()), 256)
        u.effects["Erase"].click()
        sl.drag([18, 25, 0], [37, 25, 0])
        u.stop_effect()
        self.assertLess(int(s.mask(first)[1].sum()), added)
        self.assertEqual(int(s.mask(second)[1].sum()), 256)
        u.history_seg(False)
        self.assertEqual(int(s.mask(first)[1].sum()), added)
        u.history_seg(True)
        self.assertLess(int(s.mask(first)[1].sum()), added)
        self.assertEqual(int(s.mask(second)[1].sum()), 256)

    def toolbar(self):
        bar = slicer.qSlicerMouseModeToolBar(self.host)
        bar.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        bar.setApplicationLogic(slicer.app.applicationLogic())
        bar.setMRMLScene(slicer.mrmlScene)
        bar.setInteractionNode(self.i)
        self.addCleanup(bar.deleteLater)
        self.assertEqual(bar.interactionNode(), self.i)
        # Actual QAction signal path used by the toolbar in both target builds.
        controls = {a.text: a for a in bar.actions()}
        self.assertIn("Window/level", controls)
        return controls

    def test_toolbar_actions_repeated_with_estimated_landmark(self):
        u, s, sl = self.start()
        buttons = self.toolbar()
        for j in range(8):
            u.choose_state("estimated")
            self.assertEqual(u.armed_state, "estimated")
            key = u.point_key
            window_level(s.volume, 800, 120)
            buttons["Window/level"].trigger()
            events()
            self.assertEqual(self.i.GetCurrentInteractionMode(), self.i.AdjustWindowLevel)
            self.assertTrue(u.window_notice.visible)
            self.native_drag()
            self.assertEqual(u.point_key, key)
            self.assertEqual(len(s.case["points"]), j)
            if j % 2:
                buttons["View"].trigger()
            else:
                u.window_notice.click()
            events()
            self.assertFalse(u.tools.native_window())
            self.assertFalse(u.window_notice.visible)
            self.assertEqual(u.armed_state, "estimated")
            sl.click([20 + j * 6, 34, 0])
            self.assertEqual(len(s.case["points"]), j + 1)
            self.assertEqual(s.case["image_values"]["status_" + key], "estimated")

    def test_toolbar_action_while_painting_and_layer_switch(self):
        u, s, sl, ids = self.masks()
        buttons = self.toolbar()
        for j in range(4):
            u.activate_effect("Paint" if j % 2 else "Erase")
            buttons["Window/level"].trigger()
            events()
            self.assertTrue(u.tools.native_window())
            self.assertFalse(u.in_editor())
            self.native_drag()
            u.layers.currentIndex = u.layer_ids.index("class:lesion" if j % 2 else "class:anatomy")
            self.assertFalse(u.in_editor())
            self.assertTrue(u.tools.native_window())
            buttons["View"].trigger()
            self.assertFalse(u.tools.native_window())
            for sid in ids:
                self.assertEqual(int(s.mask(sid)[1].sum()), 256)
