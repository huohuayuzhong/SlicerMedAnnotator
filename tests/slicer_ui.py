"""Off-screen UI regression tests, only run by a dedicated Slicer --testing process."""
from pathlib import Path
import sys
import time
import tempfile
import unittest
import traceback

import qt
import slicer
import vtk
import numpy as np
from MedAnnotatorLib import model, bundle, demo, views, i18n
from MedAnnotatorLib.template_editor import TemplateEditor
from slicer_scene import ROOT, template


WORK = ROOT / ".work"


def events(rounds=3):
    for _ in range(rounds):
        slicer.app.processEvents()


def settle(ui):
    until = time.monotonic() + 2.5
    while time.monotonic() < until:
        events(4)
        if (
            not ui.layout_timer.isActive()
            and not ui.node_timer.isActive()
            and not ui.tools.box_tags.timer.isActive()
        ):
            return
        time.sleep(0.005)
    raise AssertionError("UI timers did not settle")


def grab_ui(ui, name):
    if not (WORK / "capture-enabled").exists():
        return
    events()
    main = slicer.util.mainWindow()
    main.grab().save(str(WORK / (name + ".png")))
    ui.frame.grab().save(str(WORK / (name + "-panel.png")))
    main.grab().scaledToWidth(1340, qt.Qt.SmoothTransformation).save(str(WORK / (name+"-preview.png")))


class Slice:
    def __init__(self, s, name="Red"):
        self.session = s
        self.w = slicer.app.layoutManager().sliceWidget(name)
        self.inter = self.w.sliceView().interactor()

    def xy(self, ijk):
        inv = vtk.vtkMatrix4x4()
        inv.DeepCopy(self.w.mrmlSliceNode().GetXYToRAS())
        inv.Invert()
        coords = inv.MultiplyPoint((*self.session.geometry.ras(ijk), 1))
        return tuple(round(v) for v in coords[:2])

    def send(self, event, ijk):
        x, y = self.xy(ijk)
        self.inter.SetEventInformation(x, y, 0, 0, "\0", 0, "")
        self.inter.InvokeEvent(event)

    def click(self, ijk, right=False):
        button = "Right" if right else "Left"
        self.send("MouseMoveEvent", ijk)
        self.send(button+"ButtonPressEvent", ijk)
        self.send(button+"ButtonReleaseEvent", ijk)

    def drag(self, start, end):
        self.send("MouseMoveEvent", start)
        self.send("LeftButtonPressEvent", start)
        for t in np.linspace(0.1, 1, 8):
            self.send("MouseMoveEvent", [(1-t)*a+t*b for a, b in zip(start, end)])
        self.send("LeftButtonReleaseEvent", end)
        events()


@unittest.skipUnless(slicer.util.mainWindow(), "Use GUI Slicer for the off-screen interaction tests")
class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        i18n.configure("zh")
        cls.temp = tempfile.TemporaryDirectory()
        cls.log = (WORK / "ui-events.txt").open("w", encoding="utf8", buffering=1)
        cls.exceptions = []
        def trace_error(*args):
            text = "".join(traceback.format_exception(*args))
            cls.exceptions.append(text)
            print(text, file=cls.log)
        cls.old_hook, sys.excepthook = sys.excepthook, trace_error
        cls.main = m = slicer.util.mainWindow()
        m.hide()
        m.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        m.resize(1350, 920)
        m.show()
        cls.modals = []
        def close_popup():
            d = qt.QApplication.activeModalWidget()
            if d:
                info = (d.windowTitle, getattr(d, "text", ""))
                cls.modals.append(info)
                print("modal", info, file=cls.log)
                d.reject()
        cls.timer = qt.QTimer()
        cls.timer.connect("timeout()", close_popup)
        cls.timer.start(150)
        slicer.util.selectModule("MedAnnotator")
        cls.ui = slicer.modules.medannotator.widgetRepresentation().self().workbench
        if cls.ui.language_button.text != "EN":
            i18n.configure("en")
            cls.ui.toggle_language()
        events()

    @classmethod
    def tearDownClass(cls):
        cls.timer.stop()
        cls.main.hide()
        cls.temp.cleanup()
        cls.log.close()
        sys.excepthook = cls.old_hook

    def setUp(self):
        self.exceptions.clear()
        self.modals.clear()
        self.path = Path(self.temp.name) / "result.medanno.zip"

    def tearDown(self):
        self.assertFalse(self.exceptions, self.exceptions)
        self.assertFalse(self.modals, self.modals)

    def note(self, *args):
        print(*args, file=self.log)


    def test_90_landmark_decisions_and_long_choices(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        ui.open_demo(False)
        events()
        base = template("leg")
        base["image_fields"] = []
        editor = TemplateEditor(base)
        editor.enable_states("landmarks")
        editor.enable_states("landmarks")
        t = editor.validate()
        keys = [p["id"] for p in t["landmarks"]["points"]]
        self.assertEqual(len(t["image_fields"]), len(keys))
        t["image_fields"].append(dict(id="tags", name="Tags", type="multi",
                                     options=[dict(id=str(i), name=str(i)) for i in range(12)]))
        self.assertTrue(ui.choose_template(t))
        s = ui.session
        self.assertEqual(len(s.point_missing()), 6)
        self.assertEqual(set(ui.global_fields.controls), {"tags"})
        def pick_tags(d):
            for cb in slicer.util.findChildren(d, className="QCheckBox"):
                if cb.text in ("1", "10"):
                    cb.checked = True
            d.accept()
        self.respond(pick_tags)
        ui.global_fields.controls["tags"].click()
        self.assertEqual(s.point_values()["tags"], ["1", "10"])
        self.respond(lambda d: d.reject())
        ui.global_fields.controls["tags"].click()
        self.assertEqual(s.point_values()["tags"], ["1", "10"])
        self.assertTrue(ui.status_bar.visible)
        ui.tools.connect()
        sl = Slice(s)
        ui.sequence_button.click()
        sl.click([162, 760, 0])
        self.assertEqual(s.point_values()["status_" + keys[0]], "visible")
        ui.status_buttons["estimated"].click()
        self.assertNotIn("status_" + keys[1], s.point_values())
        sl.click([180, 440, 0])
        self.assertEqual(s.point_values()["status_" + keys[1]], "estimated")
        self.assertIn("?", s.nodes["points:image"].GetNthControlPointLabel(1))
        self.assertTrue(ui.status_buttons["visible"].checked)
        ui.status_buttons["out_of_fov"].click()
        self.assertNotIn(keys[2], s.case["points"])
        ui.status_buttons["unlocalizable"].click()
        self.assertEqual(ui.point_key, keys[4])
        sl.click([380, 440, 0])
        sl.click([390, 105, 0])
        self.assertFalse(ui.tools.mode)
        self.assertTrue(ui.quality(), ui.message.text)
        self.assertEqual(len(s.case["points"]), 4)
        self.assertEqual(s.point_values()["status_" + keys[4]], "visible")
        self.assertFalse(ui.point_omissions())
        ui.refresh_points(None, keys[2])
        self.assertFalse(ui.jump_point.enabled)
        self.assertTrue(ui.clear_point.enabled)
        ui.clear_point.click()
        self.assertEqual([p["id"] for p in s.point_missing()], [keys[2]])
        ui.undo()
        self.assertEqual(s.point_values()["status_" + keys[2]], "out_of_fov")
        ui.refresh_points(None, keys[1])
        pos = s.case["points"][keys[1]][:]
        ui.status_buttons["visible"].click()
        self.assertEqual(s.case["points"][keys[1]], pos)
        self.assertEqual(s.point_values()["status_" + keys[1]], "visible")
        ui.undo()
        sl.drag(pos, [pos[0]+8, pos[1]+7, 0])
        self.assertNotEqual(s.case["points"][keys[1]], pos)
        self.assertEqual(s.point_values()["status_" + keys[1]], "estimated")
        s.save(self.path, True)
        self.assertTrue(ui.load_path(self.path))
        self.assertTrue(ui.quality())
        self.assertEqual(ui.session.point_values()["status_" + keys[3]], "unlocalizable")
        self.assertNotIn(keys[3], ui.session.case["points"])
        ui.refresh_points(None, keys[1])
        s = ui.session
        original = s.case["points"][keys[1]][:]
        node = s.nodes["points:image"]
        node.SetNthControlPointPositionWorld(1, s.geometry.ras([-45, 54, 0]))
        node.InvokeEvent(node.PointEndInteractionEvent)
        self.assertEqual(s.case["points"][keys[1]], original)
        self.assertTrue(ui.quality())
        node.RemoveNthControlPoint(1)
        self.assertNotIn("status_" + keys[1], s.point_values())
        ui.undo()
        self.assertEqual(s.point_values()["status_" + keys[1]], "estimated")
        self.assertEqual(s.case["points"][keys[1]], original)
        ui.refresh_points(None, keys[1])
        self.respond(lambda d: d.reject())
        ui.status_buttons["out_of_fov"].click()
        self.assertEqual(s.case["points"][keys[1]], original)
        self.assertTrue(ui.status_buttons["estimated"].checked)
        self.respond(lambda d: self.click_button(d, "确认"))
        ui.status_buttons["unlocalizable"].click()
        self.assertNotIn(keys[1], s.case["points"])
        self.assertEqual(s.point_values()["status_" + keys[1]], "unlocalizable")
        ui.undo()
        self.assertEqual(s.case["points"][keys[1]], original)
        self.assertEqual(s.point_values()["status_" + keys[1]], "estimated")
        editor.dialog.deleteLater()
        slicer.mrmlScene.Clear(0)
        events()

    def test_92_point_status_per_instance(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        ui.open_demo(False)
        events()
        t = template("leg")
        t["image_fields"] = [{"id": "phase", "name": "Phase", "type": "text", "required": True}]
        t["instance_fields"] = []
        t["instance_landmarks"] = {"points": [{"id": key, "name": key} for key in ("a", "b", "c")],
                                   "edges": [["a", "b"], ["b", "c"]]}
        t["landmarks"] = {"points": [{"id": "a", "name": "A"}], "edges": []}
        editor = TemplateEditor(t)
        editor.enable_states("landmarks")
        editor.enable_states("instance_landmarks")
        pts, edges = editor.tables["instance_landmarks"]
        pts.store(1, {"id": "mid", "name": "Middle", "required": False})
        self.assertEqual(edges.items, [["a", "mid"], ["mid", "c"]])
        pts.refresh(2)
        pts.remove()
        self.assertEqual(edges.items, [["a", "mid"]])
        task = editor.validate()
        self.assertEqual([f["id"] for f in task["instance_fields"]], ["status_a", "status_mid"])
        self.assertTrue(ui.choose_template(task))
        self.assertEqual(ui.tabs.currentIndex, ui.IMAGE)
        s = ui.session
        s.set_value(None, "phase", "one")
        self.assertFalse(s.pending_image_fields())
        s.set_point(None, "a", None, "out_of_fov")
        keys = []
        for i in (10, 80):
            box = {"min_ijk": [i, i, 0], "max_ijk_exclusive": [i+50, i+50, 1], "slice_axis": 2}
            keys.append(s.add_instance(task["classes"][0]["id"], box)["id"])
        first, second = keys
        ui.tabs.currentIndex = ui.POINTS
        s.select(first)
        ui.refresh_points(first, "a")
        self.assertTrue(ui.status_bar.visible)
        ui.sequence_button.click()
        ui.status_buttons["estimated"].click()
        ui.commit_point([25, 35, 0])
        ui.status_buttons["out_of_fov"].click()
        self.assertEqual(s.point_values(first), {"status_a": "estimated", "status_mid": "out_of_fov"})
        self.assertEqual(s.point_values(second), {})
        self.assertEqual(s.point_values()["status_a"], "out_of_fov")
        self.assertEqual(ui.point_omissions()[0][:2], (second, "a"))
        s.select(second)
        ui.refresh_points(second, "a")
        ui.sequence_button.click()
        ui.status_buttons["unlocalizable"].click()
        ui.commit_point([101, 103, 0])
        self.assertTrue(ui.quality(), ui.message.text)
        self.assertEqual(s.point_values(second), {"status_a": "unlocalizable", "status_mid": "visible"})
        s.save(self.path, True)
        self.assertTrue(ui.load_path(self.path))
        self.assertEqual(ui.session.point_values(first)["status_a"], "estimated")
        self.assertEqual(ui.session.point_values(second)["status_mid"], "visible")
        self.assertFalse(ui.point_omissions())
        editor.dialog.deleteLater()
        slicer.mrmlScene.Clear(0)
        events()

    def test_01_slice_drag_select_edit(self):
        ui = self.ui
        ui.open_demo(True)
        events()
        s = ui.session
        self.assertEqual(s.template["id"], "lung")
        self.assertTrue(ui.entered)
        sl = Slice(s)
        self.note("screen", self.main.size, ui.frame.size, sl.w.sliceView().size, sl.inter.GetSize(),
                  "xy", sl.xy([234, 152, 30]), "toolbar links", len(ui.tools.bindings))
        ui.draw3.click()
        self.assertEqual(ui.tools.mode, "box3")
        sl.drag([219, 140, 30], [252, 172, 30])
        self.assertEqual(len(s.items), 1, ui.message.text)
        first = s.selected
        b = s.current["box"]
        self.note("3D", b)
        self.assertIsNone(b["slice_axis"])
        self.assertGreater(b["max_ijk_exclusive"][2]-b["min_ijk"][2], 1)
        ui.global_fields.controls["finding"].currentIndex = 2
        ui.object_fields.controls["lobe"].currentIndex = 2
        ui.object_fields.controls["density"].currentIndex = 1
        ui.draw2.click()
        sl.drag([55, 79, 30], [81, 105, 30])
        self.assertEqual(len(s.items), 2, ui.message.text)
        self.assertEqual(s.current["box"]["slice_axis"], 2)
        second = s.selected
        ui.class_pick.currentIndex = 1
        ui.object_fields.controls["lobe"].currentIndex = 1
        self.assertNotIn("density", ui.object_fields.controls)
        sl.click([224, 146, 30])
        self.assertEqual(s.selected, first, ui.message.text)
        self.assertEqual(ui.object_fields.controls["density"].currentIndex, 1)
        self.assertEqual(s.instance(second)["values"], {"lobe":"lul"})
        ui.lock_button.click()
        self.assertTrue(s.nodes["box:"+first].GetLocked())
        ui.lock_button.click()
        self.assertFalse(s.nodes["box:"+first].GetLocked())
        ui.visibility.click()
        self.assertFalse(s.nodes["box:"+first].GetDisplayVisibility())
        ui.visibility.click()
        self.assertTrue(ui.quality())
        ui.compact_button.click()
        self.assertFalse(ui.source_block.visible)
        ui.locate()
        grab_ui(ui, "workbench-ct")
        ui.compact_button.click()
        original_box = dict(s.current["box"])
        center = [(x+y-1)/2 for x,y in zip(original_box["min_ijk"],original_box["max_ijk_exclusive"])]
        sl.drag(center, [center[0]+6, center[1]+3, center[2]])
        self.note("drag result", s.current["box"], s.nodes["box:"+first].GetCenter())
        self.assertNotEqual(s.current["box"], original_box, "A slice drag should update the document immediately")
        ui.undo()
        self.assertEqual(s.current["box"], original_box)
        ui.tabs.currentIndex = ui.MASKS
        ui.start_seed(0, 240)
        sl.click([210, 130, 30])
        self.assertEqual(ui.tools.mode, "seed")
        self.assertIsNone(s.mask(first))
        sl.click([236, 154, 30])
        self.assertFalse(ui.tools.mode, ui.message.text)
        n = int(s.mask(first)[1].sum())
        self.assertGreater(n, 500)
        self.assertFalse(s.segmentation.GetSegmentation().ContainsRepresentation("Closed surface"))
        ui.surface_button.click()
        self.assertTrue(s.segmentation.GetSegmentation().ContainsRepresentation("Closed surface"))
        ui.compact_button.click()
        grab_ui(ui, "workbench-surface")
        ui.compact_button.click()
        ui.effects["Paint"].click()
        self.assertEqual(ui.editor.currentSegmentID(), first)
        self.assertFalse(s.segmentation.GetSegmentation().ContainsRepresentation("Closed surface"))
        grab_ui(ui, "workbench-paint")
        ui.diameter.value = 10
        self.assertEqual(float(ui.editor_node.GetAttribute("BrushAbsoluteDiameter")), 10)
        sl.drag([170, 155, 30], [189, 155, 30])
        added = int(s.mask(first)[1].sum())
        self.note("mask", n, "after native stroke", added)
        self.assertGreater(added, n)
        self.assertIsNone(s.mask(second))
        ui.history_seg(False)
        self.assertEqual(int(s.mask(first)[1].sum()), n)
        ui.history_seg(True)
        self.assertEqual(int(s.mask(first)[1].sum()), added)
        ui.seg_pick.currentIndex = 1
        self.assertEqual(s.selected, second)
        ui.effects["Paint"].click()
        self.assertEqual(ui.editor.currentSegmentID(), second)
        sl.drag([173, 155, 30], [178, 155, 30])
        self.assertTrue(s.mask(second)[1].any())
        self.assertEqual(int(s.mask(first)[1].sum()), added)
        ui.stop_effect()
        self.assertTrue(ui.quality())
        s.save(self.path, True)
        ui.load_path(self.path)
        self.assertEqual(int(ui.session.mask(first)[1].sum()), added)
        self.assertEqual(len(ui.session.items), 2)

    def test_02_points_prompt_and_free_line(self):
        ui = self.ui
        if ui.session:
            ui.session.dirty = False
        ui.open_demo(False)
        events()
        s = ui.session
        sl = Slice(s)
        self.assertEqual(s.geometry.size[2], 1)
        self.assertEqual(s.template["id"], "leg")
        self.assertEqual(ui.tabs.currentIndex, ui.POINTS)
        self.assertFalse(ui.quality())
        self.assertEqual(self.modals.pop()[0], "关键点未标齐")
        ui.sequence_button.click()
        for p in ([162,760,0],[180,440,0],[170,105,0],[398,760,0],[380,440,0]):
            sl.click(p)
        self.assertEqual(len(s.case["points"]), 5, ui.message.text)
        ui.save_draft()
        title, msg = self.modals.pop()
        self.assertIn("未标齐", title)
        self.assertIn("右踝中心", msg)
        self.assertEqual(ui.tools.mode, "point")
        sl.click([390,105,0])
        self.assertFalse(ui.tools.mode)
        self.assertTrue(ui.quality())
        self.assertEqual(len([r for r in s.nodes if r.startswith("edge:")]), 4)
        self.assertTrue(all(q[2] == 0 for q in s.case["points"].values()))
        ui.compact_button.click()
        grab_ui(ui, "workbench-dx")
        ui.compact_button.click()
        initial_pos = s.case["points"]["lh"][:]
        sl.drag(initial_pos, [initial_pos[0]+8,initial_pos[1]-9,0])
        self.assertNotEqual(s.case["points"]["lh"], initial_pos)
        ui.undo()
        self.assertEqual(s.case["points"]["lh"], initial_pos)
        line_start = [0.0]*3
        s.nodes["edge:image:0"].GetNthControlPointPositionWorld(0, line_start)
        np.testing.assert_allclose(line_start,s.geometry.ras(initial_pos),atol=1e-5)
        ui.curve_button.click()
        for p in ([241,750,0],[249,640,0],[255,560,0]):
            sl.click(p)
        sl.click([255,560,0], True)
        self.assertEqual(len(s.case["curves"]), 1, ui.message.text)
        ui.tabs.currentIndex = ui.INSTANCES
        ui.draw2.click()
        sl.drag([116,700,0], [205,805,0])
        self.assertEqual(s.current["box"]["slice_axis"], 2)
        self.assertEqual(s.current["box"]["max_ijk_exclusive"][2], 1)
        s.save(self.path, True)
        self.assertTrue(ui.load_path(self.path))
        self.assertTrue(ui.quality())
        current = ui.session
        other = demo.chest()
        events()
        self.assertTrue(ui.switch_to(other))
        self.assertFalse(current.active)
        self.assertTrue(ui.switch_to(current.volume))
        slicer.mrmlScene.RemoveNode(other)
        self.assertEqual(len(ui.session.case["points"]), 6)
        self.assertEqual(len(ui.session.case["curves"]), 1)

    def test_03_template_and_lifecycle(self):
        ui = self.ui
        editor = TemplateEditor(template("leg"))
        self.assertEqual(editor.validate(), template("leg"))
        editor.tables["landmarks"][0].move(1)
        changed = editor.validate()
        self.assertEqual(changed["landmarks"]["points"][0]["id"], "lk")
        editor.dialog.deleteLater()
        for t in ui.templates:
            editor = TemplateEditor(t)
            self.assertEqual(editor.validate(), t)
            editor.dialog.deleteLater()
        slicer.util.selectModule("Welcome")
        events()
        self.assertFalse(ui.entered)
        self.assertEqual(len(ui.tools.bindings), 0)
        slicer.util.selectModule("MedAnnotator")
        events()
        self.assertTrue(ui.entered)
        self.assertGreater(len(ui.tools.bindings), 0)

    def respond(self, callback):
        def handle():
            d = qt.QApplication.activeModalWidget()
            if d is None:
                self.exceptions.append("missing dialog")
                return
            try:
                callback(d)
            except Exception:
                self.exceptions.append(traceback.format_exc())
                d.reject()
        qt.QTimer.singleShot(0, handle)

    def click_button(self, d, title):
        btn = next(b for b in slicer.util.findChildren(d, className="QPushButton") if b.text == title)
        btn.click()

    def test_04_visual_template_editor_and_roundtrip(self):
        editor = TemplateEditor(template("lung"))
        editor.dialog.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        editor.dialog.show()
        events()
        table = editor.tables["instance_fields"]
        tabs = slicer.util.findChildren(editor.dialog, className="QTabWidget")[0]
        tabs.currentIndex = 2
        events()
        if (WORK / "capture-enabled").exists():
            editor.dialog.grab().save(str(WORK / "template-editor.png"))
        def add_text(d):
            slicer.util.findChild(d, "recordName").text = "自定义属性"
            slicer.util.findChild(d, "recordId").text = "custom_text"
            slicer.util.findChild(d, "recordType").currentIndex = 3
            self.click_button(d, "确定")
        self.respond(add_text)
        table.add_button.click()
        self.assertEqual(table.items[-1]["id"], "custom_text")
        self.assertEqual(table.items[-1]["type"], "text")
        def edit_choice(d):
            self.click_button(d, "确定")
        table.refresh(1)
        self.respond(edit_choice)
        table.edit()
        self.assertEqual(table.items[1], i18n.template_view(template("lung"))["instance_fields"][1])
        self.assertEqual(table.items[1]["id"], "density")
        self.assertEqual(len(table.items[-1]["name"]), 5)
        editor.accept()
        path = Path(self.temp.name) / "test-template.json"
        bundle.write_template(path, editor.result)
        self.assertEqual(editor.result, model.read_template(path))
        editor.dialog.deleteLater()

    def test_05_edit_box_class_change_undo_and_switch(self):
        ui = self.ui
        if ui.session:
            ui.session.dirty = False
        ui.open_demo(True)
        events()
        s = ui.session
        ui.commit_box(s.geometry.box_from_drag([223,140,30],[249,171,30],2,20))
        first = s.selected
        ui.object_fields.controls["density"].currentIndex = 1
        ui.class_pick.currentIndex = 1
        self.assertEqual(self.modals.pop()[0], "更换类别")
        self.assertEqual(s.current["class_id"], "nodule")
        def adjust(d):
            slicer.util.findChild(d, "lowerI").value = 222
            self.click_button(d, "应用")
        self.respond(adjust)
        ui.adjust_box()
        self.assertEqual(s.current["box"]["min_ijk"][0],221)
        ui.undo()
        self.assertEqual(s.current["box"]["min_ijk"][0],223)
        self.assertEqual(s.selected,first)
        # Exercise a real switch even when this test runs in isolation.
        other = demo.legs()
        events()
        self.assertFalse(ui.switch_to(other))
        self.assertEqual(self.modals.pop()[0],"切换影像")
        self.assertIs(ui.session, s)
        slicer.mrmlScene.RemoveNode(other)
        ui.tabs.currentIndex = ui.IMAGE
        ui.modality_pick.currentIndex = 2
        self.assertEqual(s.case["modality"], "MR")
        ui.undo()
        self.assertEqual(s.case["modality"], "CT")
        edited = template("lung")
        edited["name"] = "新名字"
        self.assertTrue(ui.choose_template(edited))
        self.assertEqual(s.current["values"]["density"],"solid")
        self.assertEqual(ui.template_pick.currentText,"新名字")
        s.save(self.path)
        self.assertFalse(s.dirty)
        ui.tabs.currentIndex = ui.MASKS
        ui.effects["Paint"].click()
        self.assertEqual(ui.editor.currentSegmentID(),first)
        sl = Slice(s)
        sl.drag([228,150,30],[236,150,30])
        self.assertTrue(s.dirty)
        ui.stop_effect()
        self.assertIsNotNone(s.mask(first))
        for name in ("Draw", "Scissors", "Level tracing", "Threshold", "Smoothing", "Erase"):
            ui.activate_effect(name)
            self.assertEqual(ui.editor.currentSegmentID(), first)
            ui.stop_effect()

    def test_06_scene_reset_and_no_leftover_tools(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        self.assertIsNone(ui.session)
        self.assertFalse(ui.sessions)
        self.assertIsNone(ui.editor)
        self.assertFalse(ui.tools.mode)
        ui.open_demo(False)
        events()
        self.assertTrue(ui.session.volume.GetScene())
        self.assertEqual(ui.session.geometry.size[2], 1)
        self.assertFalse(ui.in_editor())

    def test_07_single_frame_oblique_and_frontal_views(self):
        # A single frame may be coronal, sagittal or oblique in patient space.
        ui = self.ui
        for direction in (
                [[-1, 0, 0], [0, 0, 1], [0, 1, 0]],
                [[0, 0, 1], [1, 0, 0], [0, 1, 0]],
                [[0.8, 0, 0.6], [0.6, 0, -0.8], [0, 1, 0]]):
            with self.subTest(direction=direction):
                slicer.mrmlScene.Clear(0)
                events()
                m = np.eye(4)
                m[:3, :3] = np.asarray(direction) * [0.22, 0.22, 1.0]
                m[:3, 3] = [44, -237, 172]
                arr = np.zeros((1, 400, 300), dtype=np.uint16)
                arr[0, 160:210, 100:150] = 150
                v = slicer.util.addVolumeFromArray(arr, m, "DX frontal")
                v.SetAttribute("MedAnnotator.Modality", "DX")
                self.assertTrue(ui.switch_to(v, "leg"))
                events()
                ui.tools.connect()
                s = ui.session
                sl = Slice(s)
                plane = slicer.util.arrayFromVTKMatrix(sl.w.mrmlSliceNode().GetSliceToRAS())
                self.note("single frame", direction, "Red", plane.round(3).tolist())
                self.assertEqual(s.geometry.normal_axis(plane[:3,2]), 2)
                ui.draw2.click()
                sl.drag([90,150,0], [161,222,0])
                self.assertEqual(len(s.items), 1, ui.message.text)
                np.testing.assert_allclose(s.current["box"]["min_ijk"], [90,150,0], atol=1)
                self.assertEqual(s.current["box"]["slice_axis"], 2)
                ui.tabs.currentIndex = ui.POINTS
                ui.sequence_button.click()
                sl.click([125,185,0])
                ui.cancel_tool()
                np.testing.assert_allclose(s.case["points"]["lh"], [125,185,0], atol=1)
                ui.tabs.currentIndex = ui.MASKS
                ui.apply_threshold(110, 180, False)
                self.assertEqual(int(s.mask(s.selected)[1].sum()), 2500)
                self.assertEqual(s.mask(s.selected)[0], [100,160,0])
                ui.effects["Paint"].click()
                sl.drag([110,180,0], [175,180,0])
                self.assertGreater(int(s.mask(s.selected)[1].sum()), 2500)
                ui.history_seg(False)
                self.assertEqual(int(s.mask(s.selected)[1].sum()), 2500)
                s.save(self.path)
                self.assertTrue(ui.load_path(self.path))
                self.assertEqual(ui.session.case["points"]["lh"],s.case["points"]["lh"])

    def test_09_keyboard_save_commits_all_editors(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        ui.open_demo(True)
        t = template("lung")
        t["instance_fields"].append({"id": "count", "name": "数字", "type": "number",
                                      "min": 0, "max": 100, "required": True})
        self.assertTrue(ui.choose_template(t))
        s = ui.session
        ui.commit_box(s.geometry.box_from_drag([25,25,30], [62,46,30],2,10))
        first = s.selected
        ui.global_fields.controls["note"].text = "尚未离开输入框"
        ui.object_fields.controls["count"].text = "12.5"
        ui.instance_name.text = "实例甲"
        ui.object_fields.controls["note"].text = "实例的备注"
        # Invoke the same handlers as Alt+S and Alt+Q without moving focus.
        original = ui.save_path
        try:
            ui.save_path = lambda *_: str(self.path)
            ui.save_draft()
            self.assertFalse(s.dirty)
            with bundle.Bundle(self.path) as reader:
                saved = reader.verify()
                self.assertEqual(saved["image_values"]["note"], "尚未离开输入框")
                a = saved["instances"][0]
                self.assertEqual(a["name"], "实例甲")
                self.assertEqual(a["values"], {"count":12.5,"note":"实例的备注"})
            ui.object_fields.controls["count"].text = "101"
            with self.assertRaises(model.ValidationError):
                ui.quality()
            self.assertEqual(ui.object_fields.controls["count"].text,"12.5")
            ui.commit_box(s.geometry.box_from_drag([125,25,30],[162,46,30],2,10))
            second = s.selected
            ui.object_fields.controls["note"].text = "只属于乙"
            ui.next_instance(-1)
            self.assertEqual(s.selected,first)
            self.assertEqual(s.instance(second)["values"]["note"],"只属于乙")
            self.assertEqual(s.instance(first)["values"]["note"],"实例的备注")
        finally:
            ui.save_path = original
            slicer.mrmlScene.Clear(0)
            events()

    def test_10_bundled_examples_and_missing_point_navigation(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        previous_dir = ui.last_dir
        def choose(d):
            slicer.util.findChild(d, "exampleAnnotations").checked = True
            self.click_button(d, "三维框与分割")
        self.respond(choose)
        ui.practice()
        self.assertEqual(previous_dir, ui.last_dir)
        self.assertEqual(len(ui.session.items),2)
        self.assertEqual(ui.session.case["status"],"complete")
        self.assertEqual(int(ui.session.mask(ui.session.selected)[1].sum()), 1623)
        self.assertTrue(ui.quality())
        ui.open_demo(False,True)
        s = ui.session
        self.assertEqual(len(s.case["points"]), 6)
        self.assertTrue(ui.quality())
        s.set_point(None,"lk",None)
        self.respond(lambda d:self.click_button(d,"开始补标"))
        self.assertFalse(ui.quality())
        self.assertEqual(ui.tools.mode,"point")
        self.assertEqual(ui.point_key,"lk")
        ui.commit_point([180,440,0])
        self.assertTrue(ui.quality())
        slicer.mrmlScene.Clear(0)
        events()

    def test_11_dicom_browser_opens(self):
        ui = self.ui
        ui.open_dicom()
        events()
        self.assertEqual(ui.lm.layout,slicer.vtkMRMLLayoutNode.SlicerLayoutDicomBrowserView)
        ui.lm.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
        events()

    def test_12_live_language_switch_keeps_session_and_native_editor(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        ui.open_lesson("CT", True)
        events()
        s = ui.session
        self.addCleanup(events)
        self.addCleanup(slicer.mrmlScene.Clear, 0)
        self.addCleanup(lambda: ui.toggle_language() if i18n.language() == "en" else None)
        s.select(s.items[0]["id"])
        ui.bind_editor()
        native = ui.editor
        ui.global_fields.controls["note"].text = "Bilingual 双语"
        ui.custom_window = {"name": "自定义窗", "width": 120, "level": 45}
        ui.depth.value = 15
        ui.tools.mpr.follow = True
        ui.flush_fields()
        events()
        baseline = model.encode(s.case)
        initial = (len(s.history), s.selected, s.dirty, ui.tabs.currentIndex, len(ui.tools.bindings))
        for lang in ("en", "zh", "en", "zh"):
            ui.language_button.click()
            events(5)
            self.assertEqual(i18n.language(), lang)
            self.assertIs(ui.session, s)
            self.assertEqual(model.encode(s.case), baseline)
            self.assertEqual((len(s.history), s.selected, s.dirty, ui.tabs.currentIndex,
                              len(ui.tools.bindings)), initial)
            self.assertEqual(ui.global_fields.controls["note"].text, "Bilingual 双语")
            self.assertEqual(ui.template_pick.currentText, "CT · Lung findings" if lang == "en" else "CT · 肺部病灶")
            self.assertEqual(ui.draw3.text, "3D box" if lang == "en" else "画三维框")
            self.assertEqual(ui.effects["Paint"].text, "Paint" if lang == "en" else "画笔")
            self.assertEqual(ui.tools.mpr.bars["Red"].follow.text, "Follow" if lang == "en" else "联动")
            self.assertEqual(ui.depth.value, 15)
            self.assertTrue(ui.tools.mpr.follow)
            self.assertEqual(ui.custom_window["width"], 120)
            self.assertIs(ui.editor, native)
        ui.tools.mpr.follow = False
        ui.custom_window = None
        ui.depth.value = 20

    def make_test_roi(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        ui.open_demo(True)
        events()
        ui.tools.connect()
        s = ui.session
        ui.commit_box(s.geometry.box_from_drag([190, 122, 30], [260, 199, 30], 2, 52))
        ui.locate()
        events(5)
        b = s.current["box"]
        center = np.array([(x+y-1)/2 for x, y in zip(b["min_ijk"], b["max_ijk_exclusive"])])
        return ui, s, b, center

    def test_13_box_navigation_clicks_and_drag_in_every_plane(self):
        ui, s, box, center = self.make_test_roi()
        history_size = len(s.history)
        node = s.nodes["box:" + s.selected]
        d = node.GetDisplayNode()
        self.assertFalse(d.GetFillVisibility() or d.GetPointLabelsVisibility() or d.GetTranslationHandleVisibility())
        self.assertTrue(d.GetHandlesInteractive() and d.GetScaleHandleVisibility())
        self.assertEqual(d.GetGlyphType(), d.Vertex2D)
        names = ("Yellow", "Green", "Red")
        def offsets():
            return [ui.lm.sliceWidget(n).sliceLogic().GetSliceOffset() for n in names]
        centered = offsets()
        if (WORK / "capture-enabled").exists():
            grab_ui(ui, "box-navigation")
            ui.lm.sliceWidget("Red").sliceView().grab().save(str(WORK / "box-view.png"))
        for axis, name in enumerate(names):
            with self.subTest(view=name):
                sl = Slice(s, name)
                w, tag = ui.tools.box_tags.tags[name]
                self.assertTrue(tag.visible)
                self.assertEqual(tag.text, "#01 定位")
                size = np.array(sl.inter.GetSize())
                np.testing.assert_allclose(sl.xy(center), size/2, atol=1)
                a, b = sl.xy(np.subtract(box["min_ijk"], 0.5)), sl.xy(np.subtract(box["max_ijk_exclusive"], 0.5))
                self.assertLessEqual(tag.y + tag.height, (1 - max(a[1], b[1])/size[1])*w.sliceView().height - 6)
                views.jump(s.geometry, center-[6, 4, 3])
                events()
                moved = offsets()
                self.assertTrue(all(abs(x-y) > 1 for x, y in zip(centered, moved)))
                edge = center.copy()
                edge[(axis+1) % 3] = box["min_ijk"][(axis+1) % 3] - 0.5
                corner = np.subtract(box["min_ijk"], 0.5)
                corner[axis] = center[axis]
                for target in (center, center+[7, 8, 2], edge, corner):
                    sl.click(target)
                    events()
                    np.testing.assert_allclose(offsets(), moved, atol=1e-4)
                self.assertTrue(tag.visible)
                tag.click()
                events()
                np.testing.assert_allclose(offsets(), centered, atol=1e-4)
                for other in names:
                    pane = Slice(s, other)
                    np.testing.assert_allclose(pane.xy(center), np.array(pane.inter.GetSize())/2, atol=1)
                self.assertEqual(s.current["box"], box)
                self.assertEqual(len(s.history), history_size)
                start, delta = center+[5, 5, 2], np.array([5, 3, 4])
                sl.drag(start, start+delta)
                self.assertEqual(s.current["box"], s.geometry.translated_box(box, delta, axis))
                self.assertEqual(len(s.history), history_size+1)
                np.testing.assert_allclose(offsets(), centered, atol=1e-4)
                ui.undo()
                events()
                self.assertEqual(s.current["box"], box)
        # Resizing must keep working after click-to-jump was disabled.
        sl = Slice(s)
        sl.drag([189.5, center[1], center[2]], [180, center[1], center[2]])
        self.assertLess(s.current["box"]["min_ijk"][0], 184)
        self.assertEqual(s.current["box"]["max_ijk_exclusive"], box["max_ijk_exclusive"])
        ui.undo()
        slicer.mrmlScene.Clear(0)
        events()

    def test_14_box_cancel_fov_visibility_lock_and_cleanup(self):
        ui, s, box, center = self.make_test_roi()
        sl = Slice(s)
        node = s.nodes["box:" + s.selected]
        original = node.GetCenter()
        history_size = len(s.history)
        def tag():
            return ui.tools.box_tags.tags["Red"][1]
        for right in (True, False):
            sl.send("MouseMoveEvent", center)
            sl.send("LeftButtonPressEvent", center)
            sl.send("MouseMoveEvent", center+[17, 9, 0])
            events()
            self.assertFalse(tag().visible)
            self.assertFalse(np.allclose(original, node.GetCenter()))
            if right:
                sl.click(center+[17, 9, 0], right=True)
            else:
                ui.cancel_tool()
            sl.send("LeftButtonReleaseEvent", center+[17, 9, 0])
            events()
            np.testing.assert_allclose(original, node.GetCenter())
            self.assertEqual(s.current["box"], box)
            self.assertEqual(len(s.history), history_size)
            self.assertTrue(tag().visible)
        ui.lock_button.click()
        sl.drag(center, center+[15, 9, 0])
        self.assertEqual(s.current["box"], box)
        np.testing.assert_allclose(original, node.GetCenter())
        self.assertTrue(tag().visible)
        ui.lock_button.click()
        ui.visibility.click()
        events()
        self.assertFalse(tag().visible)
        ui.visibility.click()
        events()
        self.assertTrue(tag().visible)
        ui.show_box_tag.click()
        events()
        self.assertFalse(tag().visible)
        ui.show_box_tag.click()
        ui.draw3.click()
        events()
        self.assertFalse(tag().visible)
        ui.cancel_tool()
        ui.tabs.currentIndex = ui.POINTS
        events()
        self.assertFalse(tag().visible)
        self.assertFalse(node.GetDisplayNode().GetHandlesInteractive())
        ui.tabs.currentIndex = ui.INSTANCES
        events()
        self.assertTrue(tag().visible)
        views.jump(s.geometry, center+[0, 0, 20])
        events()
        self.assertFalse(tag().visible)
        ui.locate()
        events()
        before = tag().x
        sn = sl.w.mrmlSliceNode()
        fov = sn.GetFieldOfView()
        sn.SetFieldOfView(fov[0]*0.65, fov[1]*0.65, fov[2])
        sn.UpdateMatrices()
        events()
        self.assertLess(tag().x, before)
        ui.single_view()
        events()
        ui.reconnect_views()
        events()
        self.assertTrue(tag().visible)
        ui.multi_view()
        events()
        ui.reconnect_views()
        ui.locate()
        events()
        self.assertTrue(all(b.visible for _, b in ui.tools.box_tags.tags.values()))
        ui.exit()
        self.assertFalse(ui.tools.box_tags.tags or ui.tools.box_tags.observers)
        ui.enter()
        events()
        self.assertTrue(tag().visible)
        slicer.mrmlScene.Clear(0)
        events()

    def test_15_immediate_resize_without_hover_and_round_trip(self):
        ui, s, box, center = self.make_test_roi()
        count = len(s.history)
        for axis, name in enumerate(("Yellow", "Green", "Red")):
            sl = Slice(s, name)
            u, v = (axis+1) % 3, (axis+2) % 3
            for corner in (False, True):
                point = center.copy()
                point[u] = box["min_ijk"][u]-0.5
                delta = np.zeros(3)
                delta[u] = -6
                if corner:
                    point[v] = box["max_ijk_exclusive"][v]-0.5
                    delta[v] = 3
                # Hover over the center, then press directly on the handle. This
                # mimics a fast drag when the last hover event is out of date.
                sl.send("MouseMoveEvent", center)
                sl.send("LeftButtonPressEvent", point)
                self.assertIsNotNone(ui.tools.move)
                sl.send("MouseMoveEvent", point+delta)
                sl.send("LeftButtonReleaseEvent", point+delta)
                events()
                lo = list(box["min_ijk"])
                hi = list(box["max_ijk_exclusive"])
                lo[u] -= 6
                if corner:
                    hi[v] += 3
                self.assertEqual(s.current["box"]["min_ijk"], lo)
                self.assertEqual(s.current["box"]["max_ijk_exclusive"], hi)
                self.assertEqual(len(s.history), count+1)
                ui.undo()
                events()
                self.assertEqual(s.current["box"], box)
        sl = Slice(s)
        sl.send("LeftButtonPressEvent", point)
        sl.send("MouseMoveEvent", point+delta)
        ui.cancel_tool()
        sl.send("LeftButtonReleaseEvent", point+delta)
        s.sync()
        self.assertEqual(s.current["box"], box)
        sl.drag(center, center+[8, -7, 0])
        expected = s.geometry.translated_box(box, [8, -7, 0], 2)
        s.save(self.path)
        self.assertTrue(ui.load_path(self.path))
        self.assertEqual(ui.session.current["box"], expected)
        events()
        self.assertTrue(ui.tools.box_tags.tags["Red"][1].visible)
        slicer.mrmlScene.Clear(0)
        events()

    def test_16_local_manual_link_in_help(self):
        ui = self.ui
        url = ui.manual_url()
        self.assertTrue(url.isLocalFile())
        self.assertEqual(Path(url.toLocalFile()).resolve(), ROOT / "MedAnnotator/Resources/Help/zh/reference.html")
        self.assertTrue(hasattr(qt.QDesktopServices, "openUrl"))
        calls = []
        def inspect_dialog(d):
            for key, name in (("QuickStart", "快速上手"), ("Manual", "完整功能列表"), ("Format", "标注包解析")):
                b = slicer.util.findChild(d, "MedAnnotator" + key)
                self.assertEqual(b.text, name)
                self.assertTrue(b.toolTip)
                b.click()
            self.click_button(d, "知道了")
        # Verify the real help dialog without launching the user's browser.
        ui.open_manual = lambda *args: calls.append(Path(ui.manual_url(*args).toLocalFile()).resolve())
        try:
            self.respond(inspect_dialog)
            ui.help()
        finally:
            del ui.open_manual
        self.assertEqual(calls, [ROOT / "MedAnnotator/Resources/Help/zh" / file for file in ("quickstart.html", "reference.html", "format.html")])
        with self.assertRaises(model.ValidationError):
            ui.manual_url("../other.html")

    def mpr_fixture(self):
        ui, s, box, center = self.make_test_roi()
        mpr = ui.tools.mpr
        def restore():
            ui.tools.cancel()
            mpr.follow = False
            mpr.show_handles = True
            ui.show_box_tag.checked = True
            slicer.mrmlScene.Clear(0)
            events()
        self.addCleanup(restore)
        self.assertTrue(mpr.show_handles)
        self.assertFalse(mpr.follow)
        return ui, s, box, center, mpr

    def test_17_mpr_toolbar_state_navigation_and_lifecycle(self):
        ui, s, box, center, mpr = self.mpr_fixture()
        node = s.nodes["box:" + s.selected]
        history_size = len(s.history)
        self.assertEqual(set(mpr.bars), {"Red", "Green", "Yellow"})
        for name, bar in mpr.bars.items():
            q, f = bar.widget.sliceView(), bar.frame
            self.assertTrue(f.visible and bar.controls.checked and bar.follow.enabled)
            self.assertFalse(bar.follow.checked)
            self.assertEqual((q.width-f.width-f.x, q.height-f.height-f.y), (8, 8))
            self.assertTrue(all(b.toolTip for b in (bar.locate, bar.controls, bar.follow)))
            views.jump(s.geometry, center+[70, 75, 20])
            events()
            self.assertFalse(ui.tools.box_tags.tags[name][1].visible)
            self.assertTrue(bar.locate.visible and bar.locate.enabled)
            bar.locate.click()
            events()
            for n in mpr.bars:
                sl = Slice(s, n)
                np.testing.assert_allclose(sl.xy(center), np.array(sl.inter.GetSize())/2, atol=1)
        mpr.bars["Green"].controls.click()
        events()
        self.assertFalse(s.edit_boxes or node.GetDisplayNode().GetHandlesInteractive())
        self.assertTrue(node.GetDisplayVisibility() and node.GetLocked())
        self.assertTrue(ui.show_box_tag.checked)
        self.assertFalse(s.locked or s.hidden)
        self.assertTrue(all(b.frame.visible and not b.controls.checked for b in mpr.bars.values()))
        self.assertFalse(any(b.visible for _, b in ui.tools.box_tags.tags.values()))
        Slice(s).drag(center, center+[9, 13, 0])
        self.assertEqual(s.current["box"], box)
        self.assertEqual(len(s.history), history_size)
        ui.tabs.currentIndex = ui.POINTS
        events()
        self.assertFalse(any(b.frame.visible for b in mpr.bars.values()))
        ui.tabs.currentIndex = ui.INSTANCES
        events()
        self.assertFalse(s.edit_boxes)
        ui.show_box_tag.click()
        mpr.bars["Yellow"].controls.click()
        events()
        self.assertTrue(node.GetDisplayNode().GetHandlesInteractive())
        self.assertFalse(any(b.visible for _, b in ui.tools.box_tags.tags.values()))
        ui.show_box_tag.click()
        ui.lock_button.click()
        mpr.bars["Red"].controls.click()
        events()
        mpr.bars["Red"].controls.click()
        events()
        self.assertIn(s.selected, s.locked)
        self.assertTrue(node.GetLocked())
        ui.lock_button.click()
        ui.visibility.click()
        events()
        mpr.bars["Red"].locate.click()
        events()
        self.assertNotIn(s.selected, s.hidden)
        self.assertTrue(all(b.visible for _, b in ui.tools.box_tags.tags.values()))
        mpr.bars["Yellow"].follow.click()
        events()
        ui.single_view()
        events()
        ui.reconnect_views()
        events()
        self.assertFalse(mpr.bars["Red"].follow.enabled)
        self.assertTrue(mpr.bars["Red"].locate.visible)
        ui.multi_view()
        events()
        ui.reconnect_views()
        events()
        self.assertTrue(all(b.follow.checked and b.follow.enabled for b in mpr.bars.values()))
        ui.exit()
        events()
        self.assertFalse(mpr.bars)
        ui.enter()
        events()
        self.assertEqual(len(mpr.bars), 3)
        for bar in mpr.bars.values():
            bars = slicer.util.findChildren(bar.widget.sliceView(), name="MedAnnotatorMPR")
            self.assertEqual(sum(b.visible for b in bars), 1)
        self.assertEqual(len(s.history), history_size)
        ui.undo()
        events()
        self.assertFalse(s.current)
        self.assertTrue(all(b.frame.visible and not b.locate.enabled for b in mpr.bars.values()))

    def test_18_mpr_cursor_follow_in_all_planes_while_dragging(self):
        ui, s, box, center, mpr = self.mpr_fixture()
        mpr.bars["Green"].follow.click()
        events()
        self.assertTrue(all(b.follow.checked for b in mpr.bars.values()))
        names = ("Yellow", "Green", "Red")
        def origin_ijk(name):
            matrix = ui.lm.sliceWidget(name).mrmlSliceNode().GetSliceToRAS()
            return s.geometry.ijk([matrix.GetElement(i, 3) for i in range(3)])
        for axis, name in enumerate(names):
            sl = Slice(s, name)
            for resize in (False, True):
                with self.subTest(view=name, resize=resize):
                    ui.locate()
                    events()
                    start = center+[8, 7, 2] if not resize else np.subtract(box["min_ijk"], 0.5)
                    start[axis] = center[axis]
                    history = len(s.history)
                    orig = np.array([origin_ijk(n) for n in names])
                    fov = [ui.lm.sliceWidget(n).mrmlSliceNode().GetFieldOfView() for n in names]
                    sl.click(start)
                    events()
                    np.testing.assert_allclose([origin_ijk(n) for n in names], orig, atol=1e-4)
                    sl.send("LeftButtonPressEvent", start)
                    self.assertIsNotNone(ui.tools.move)
                    self.assertEqual(any(ui.tools.move.sides), resize)
                    for scale in (0.5, 1.0):
                        target = start + np.array([12, 14, 6])*scale*(-1 if resize else 1)
                        sl.send("MouseMoveEvent", target)
                        events()
                        self.assertEqual(len(s.history), history)
                        self.assertEqual(s.current["box"], box)
                        actual = ui.tools.coords(sl.w, sl.xy(target), s)
                        voxel = np.floor(np.array(actual)+0.5)
                        expected = orig.copy()
                        for plane in range(3):
                            if plane != axis:
                                expected[plane, plane] = voxel[plane]
                        np.testing.assert_allclose([origin_ijk(n) for n in names], expected, atol=1e-4)
                        np.testing.assert_allclose([ui.lm.sliceWidget(n).mrmlSliceNode().GetFieldOfView()
                                                    for n in names], fov, atol=1e-4)
                    sl.send("LeftButtonReleaseEvent", target)
                    events()
                    np.testing.assert_allclose([origin_ijk(n) for n in names], expected, atol=1e-4)
                    self.assertEqual(len(s.history), history+1)
                    self.assertNotEqual(s.current["box"], box)
                    ui.undo()
                    events()
                    self.assertEqual(s.current["box"], box)

    def test_19_mpr_follow_cancel_and_excluded_views(self):
        ui, s, box, center, mpr = self.mpr_fixture()
        sl = Slice(s)
        mpr.bars["Red"].follow.click()
        events()
        def offsets():
            return [mpr.bars[n].widget.sliceLogic().GetSliceOffset() for n in ("Red", "Yellow", "Green")]
        history = len(s.history)
        original = offsets()
        target = center + [12, 16, 0]
        for right in (True, False):
            sl.send("MouseMoveEvent", target)
            np.testing.assert_allclose(offsets(), original)
            sl.send("LeftButtonPressEvent", center)
            sl.send("MouseMoveEvent", target)
            events()
            self.assertAlmostEqual(offsets()[0], original[0])
            self.assertTrue(all(abs(a-b) > 3 for a, b in zip(offsets()[1:], original[1:])))
            if right:
                sl.click(target, right=True)
            else:
                sl.inter.SetKeySym("Escape")
                sl.inter.InvokeEvent("KeyPressEvent")
            sl.send("LeftButtonReleaseEvent", target)
            events()
            np.testing.assert_allclose(offsets(), original, atol=1e-5)
            self.assertEqual(s.current["box"], box)
            self.assertEqual(len(s.history), history)
        ui.lock_button.click()
        sl.drag(center, target)
        np.testing.assert_allclose(offsets(), original, atol=1e-5)
        ui.lock_button.click()
        w = ui.lm.sliceWidget("Yellow")
        composite = w.mrmlSliceCompositeNode()
        composite.SetBackgroundVolumeID(None)
        events()
        self.assertFalse(mpr.bars["Yellow"].frame.visible)
        before = offsets()
        sl.send("LeftButtonPressEvent", center)
        sl.send("MouseMoveEvent", target)
        events()
        np.testing.assert_allclose(offsets()[:2], before[:2])
        self.assertGreater(abs(offsets()[2]-before[2]), 3)
        ui.cancel_tool()
        sl.send("LeftButtonReleaseEvent", target)
        composite.SetBackgroundVolumeID(s.volume.GetID())
        events()
        ui.locate()
        events()
        mpr.bars["Yellow"].follow.click()
        events()
        self.assertFalse(any(b.follow.checked for b in mpr.bars.values()))
        sl.drag(center, target)
        np.testing.assert_allclose(offsets(), original, atol=1e-5)
        self.assertNotEqual(s.current["box"], box)
        ui.undo()
        mpr.bars["Green"].follow.click()
        ui.draw3.click()
        events()
        self.assertFalse(any(b.frame.visible for b in mpr.bars.values()))
        sl.drag(center, target)
        np.testing.assert_allclose(offsets(), original, atol=1e-5)
        self.assertEqual(len(s.items), 2)

    def test_20_custom_window_recall_cancel_and_session_scope(self):
        ui, s, box, center, mpr = self.mpr_fixture()
        display = s.volume.GetDisplayNode()
        before = (display.GetWindow(), display.GetLevel())
        history = len(s.history)
        self.assertIsNone(ui.custom_window)
        original_tip = ui.custom_button.toolTip
        def reset_window():
            ui.custom_window = None
            ui.custom_button.toolTip = original_tip
        self.addCleanup(reset_window)
        def check(w, l):
            current = ui.session.volume.GetDisplayNode()
            np.testing.assert_allclose([current.GetWindow(), current.GetLevel()], [w, l], atol=1e-5)
        def edit(width, level, apply, recall=False):
            def change(d):
                self.assertEqual(d.windowTitle, "实时调窗")
                w = slicer.util.findChild(d, "MedAnnotatorWidth")
                l = slicer.util.findChild(d, "MedAnnotatorLevel")
                if recall:
                    self.click_button(d, "填入上次")
                    self.assertEqual((w.value, l.value), (1100.25, -200.5))
                w.value, l.value = width, level
                check(width, level)
                self.assertFalse(display.GetAutoWindowLevel())
                if (WORK / "capture-enabled").exists() and recall:
                    d.grab().save(str(WORK / "custom-window.png"))
                self.click_button(d, "应用并记住" if apply else "取消")
            self.respond(change)
        edit(340, -60, False)
        ui.custom_button.click()
        self.assertIsNone(ui.custom_window)
        check(*before)
        edit(1100.25, -200.5, True)
        ui.custom_button.click()
        check(1100.25, -200.5)
        self.assertIn("1100.25", ui.custom_button.toolTip)
        self.assertIn("-200.5", ui.custom_button.toolTip)
        ui.apply_window(None)
        self.assertTrue(display.GetAutoWindowLevel())
        edit(654, 70, False, recall=True)
        self.click_button(ui.view_row, "调窗")
        self.assertTrue(display.GetAutoWindowLevel())
        ui.custom_button.click()
        check(1100.25, -200.5)
        ui.apply_window({"name": "临时", "width": 520, "level": 50})
        edit(800, 40, True, recall=True)
        ui.adjust_window()
        check(800, 40)
        ui.apply_window(None)
        self.assertEqual(len(s.history), history)
        self.assertEqual(s.current["box"], box)
        self.assertFalse(any(p["width"] == 800 and p["level"] == 40 for p in s.template["windows"]))
        # Crossing volume, layout, module and scene boundaries keeps one in-memory preset.
        s.dirty = False
        ui.open_demo(False)
        events()
        ui.tabs.currentIndex = ui.INSTANCES
        ui.reconnect_views()
        events()
        self.assertFalse(mpr.bars["Red"].follow.enabled)
        ui.custom_button.click()
        check(800, 40)
        ui.exit()
        ui.enter()
        events()
        slicer.mrmlScene.Clear(0)
        events()
        ui.open_demo(True)
        events()
        ui.custom_button.click()
        check(800, 40)
        self.assertFalse(ui.session.dirty)
        self.assertNotIn("custom_window", ui.session.case)

    def test_21_tooltips_and_selectable_contact(self):
        ui, s, box, center, mpr = self.mpr_fixture()
        def check_tips(widget):
            # Deferred deletion can leave detached native editors in the Qt tree.
            # Check their actual, visible effect controls separately below.
            editors = slicer.util.findChildren(widget, className="qMRMLSegmentEditorWidget")
            buttons = [b for kind in ("QPushButton", "QCheckBox")
                       for b in slicer.util.findChildren(widget, className=kind)
                       if not any(e.isAncestorOf(b) for e in editors)]
            self.assertTrue(buttons)
            missing = [(b.objectName, b.text) for b in buttons if not b.toolTip.strip()]
            self.assertEqual(missing, [])
            return len(buttons)
        self.assertGreater(check_tips(ui.frame), 45)
        row_buttons = sorted(slicer.util.findChildren(ui.view_row, className="QPushButton"), key=lambda b: b.x)
        self.assertTrue(all(b.width >= b.sizeHint.width() for b in row_buttons))
        self.assertTrue(all(a.x+a.width < b.x for a, b in zip(row_buttons, row_buttons[1:])))
        for button in (ui.custom_button, ui.demo_button, mpr.bars["Red"].controls, mpr.bars["Yellow"].follow):
            # Dispatch the same help event as hovering, without moving the user's pointer.
            help_event = qt.QHelpEvent(qt.QEvent.ToolTip, qt.QPoint(1, 1), qt.QPoint(-12000, -13000))
            try:
                self.assertTrue(qt.QApplication.sendEvent(button, help_event))
                self.assertEqual(qt.QToolTip.text(), button.toolTip)
            finally:
                qt.QToolTip.hideText()
        self.assertEqual(ui.credit.text, "huangyechong@sensecare.com")
        self.assertTrue(ui.credit.visible)
        self.assertGreaterEqual(ui.credit.width, ui.credit.sizeHint.width())
        # PythonQt 6 may return an opaque QFlags. Verify real text selection.
        ui.credit.setSelection(0, len(ui.credit.text))
        self.assertEqual(ui.credit.selectedText, ui.credit.text)
        ui.credit.setSelection(0, 0)
        self.assertTrue(all(ui.tabs.tabToolTip(i) for i in range(4)))
        for b in mpr.bars.values():
            self.assertEqual(check_tips(b.frame), 3)
        self.assertTrue(all(tag.toolTip for _, tag in ui.tools.box_tags.tags.values()))
        self.assertTrue(all(action.toolTip for action in ui.template_menu.actions() if not action.isSeparator()))
        ui.lock_button.click()
        self.assertIn("允许编辑", ui.lock_button.toolTip)
        ui.lock_button.click()
        ui.visibility.click()
        self.assertIn("重新显示", ui.visibility.toolTip)
        ui.visibility.click()
        def check_dialog(d):
            check_tips(d)
            if d.windowTitle == "影像标注 · 快速操作":
                self.assertIn("huangyechong@sensecare.com", slicer.util.findChild(d, "MedAnnotatorCredit").text)
                if (WORK / "capture-enabled").exists():
                    d.grab().save(str(WORK / "help.png"))
            d.reject()
        for fn in (ui.adjust_box, ui.help, ui.adjust_window, ui.practice, ui.quality):
            self.respond(check_dialog)
            fn()
        editor = TemplateEditor(s.template)
        try:
            self.assertGreaterEqual(check_tips(editor.dialog), 40)
            self.respond(check_dialog)
            editor.tables["instance_fields"].add_button.click()
        finally:
            editor.dialog.deleteLater()

    def test_22_embedded_effect_button_hints(self):
        ui, s, box, center, mpr = self.mpr_fixture()
        ui.tabs.currentIndex = ui.MASKS
        count = 0
        for name in ui.effects:
            ui.activate_effect(name)
            events()
            buttons = [b for b in slicer.util.findChildren(ui.editor) if b.inherits("QAbstractButton") and b.visible]
            for b in buttons:
                self.assertRegex(b.toolTip, "[一-龥]", (name, b.objectName, b.text))
            count += len(buttons)
            if name == "Smoothing":
                effect = ui.editor.activeEffect().self()
                effect.updateGUIFromMRML()
                for spin in (effect.kernelSizeMMSpinBox, effect.gaussianStandardDeviationMMSpinBox):
                    self.assertFalse(spin.signalsBlocked())
                    self.assertGreater(spin.singleStep, 0)
                    self.assertGreater(spin.maximum, spin.minimum)
            if name == "Islands":
                effect = ui.editor.activeEffect().self()
                for b in effect.operationRadioButtons:
                    b.click()
                    events()
                    self.assertRegex(effect.applyButton.toolTip, "[一-龥]")
            ui.stop_effect()
        self.assertGreaterEqual(count, 20)

    def test_23_mpr_near_corner_and_rotated_grid(self):
        ui, s, box, center, mpr = self.mpr_fixture()
        bar = mpr.bars["Red"]
        w, f = bar.widget, bar.frame
        q, sn = w.sliceView(), w.mrmlSliceNode()
        dims = sn.GetDimensions()
        # Pan the selected box to where the toolbar normally sits, also on HiDPI screens.
        xy = (dims[0]*(1-66/q.width), dims[1]*40/q.height, 0, 1)
        delta = np.subtract(s.geometry.ras(center), sn.GetXYToRAS().MultiplyPoint(xy)[:3])
        pose = slicer.util.arrayFromVTKMatrix(sn.GetSliceToRAS())
        pose[:3, 3] += delta
        sn.GetSliceToRAS().DeepCopy(slicer.util.vtkMatrixFromArray(pose))
        sn.UpdateMatrices()
        events()
        for state in (True, False):
            self.assertEqual(mpr.show_handles, state)
            self.assertTrue(f.visible)
            self.assertLessEqual(f.y + f.height, q.height-40-55)
            bar.controls.click()
            events()
        bar.locate.click()
        events()
        self.assertEqual(f.y + f.height, q.height-8)

        m = np.eye(4)
        m[:3, :3] = np.array([[0.8, -0.6, 0], [0.6, 0.8, 0], [0, 0, 1]]) * [0.68, 0.95, 2.3]
        m[:3, 3] = [48.0, -75.1, 112.3]
        volume = slicer.util.addVolumeFromArray(np.zeros((44, 192, 220), np.int16), m, "Rotated")
        ui.switch_to(volume, "lung", confirmed=True)
        events()
        ui.reconnect_views()
        s = ui.session
        ui.commit_box(s.geometry.box_from_drag([72, 60, 20], [140, 124, 20], 2, 34))
        ui.locate()
        events()
        mpr.bars["Green"].follow.click()
        events()
        sl = Slice(s)
        sl.send("LeftButtonPressEvent", [109, 95, 20])
        self.assertIsNotNone(ui.tools.move)
        for target in ([120, 109, 20], [155, 131, 20], [-22, 280, 20]):
            sl.send("MouseMoveEvent", target)
            events()
            expected = np.clip(np.floor(np.array(ui.tools.coords(sl.w, sl.xy(target), s))+.5),
                               0, np.array(s.geometry.size)-1)
            for name in ("Yellow", "Green"):
                plane = slicer.util.arrayFromVTKMatrix(mpr.bars[name].widget.mrmlSliceNode().GetSliceToRAS())
                axis = s.geometry.normal_axis(plane[:3, 2])
                actual = s.geometry.ijk(plane[:3, 3])
                self.assertAlmostEqual(actual[axis], expected[axis], places=4)
        ui.cancel_tool()

    def open_walkthrough(self, key):
        ui = self.ui
        folder = ROOT / "MedAnnotator" / "Resources" / "Examples"
        slicer.mrmlScene.Clear(0)
        events()
        if key == "MR":
            name, preset = "MR", "mr"
            volume = slicer.util.loadVolume(str(folder / (name + ".nrrd")), {"show": False})
            self.assertTrue(ui.switch_to(volume, preset, confirmed=True))
        else:
            ui.open_demo(not key.startswith("DR"))
        path = folder / (key + ".medanno.zip")
        self.assertTrue(ui.load_path(path))
        s = ui.session
        if s.items:
            s.select(s.items[0]["id"])
            ui.locate()
        ui.tabs.currentIndex = {"MR": ui.IMAGE, "CT": ui.MASKS, "DR": ui.POINTS,
                                "DRDraft": ui.POINTS, "Axes": ui.POINTS}.get(key, ui.INSTANCES)
        if ui.tabs.currentIndex == ui.POINTS:
            ui.refresh_points(s.selected if key == "Axes" else None)
        events(5)
        return path

    def test_24_task_examples_and_roundtrips(self):
        ui = self.ui
        prior = ui.last_dir
        self.addCleanup(setattr, ui, "last_dir", prior)
        self.addCleanup(events)
        self.addCleanup(slicer.mrmlScene.Clear, 0)
        for key in ("MR", "CTBoxes", "DRBox", "CT", "DR", "DRDraft", "Axes"):
            with self.subTest(example=key):
                path = self.open_walkthrough(key)
                with bundle.Bundle(path) as source:
                    expected = source.verify()
                    if key == "CT":
                        from MedAnnotatorLib.geometry import threshold_in_box
                        array = slicer.util.arrayFromVolume(ui.session.volume)
                        first = expected["instances"][0]
                        start, crop = source.mask(first)
                        for largest, seed in ((True, None), (False, [236, 154, 30])):
                            origin, data = threshold_in_box(array, first["box"], 0, 240, largest, seed)
                            self.assertEqual(origin, start)
                            np.testing.assert_array_equal(data, crop)
                complete = key != "DRDraft"
                self.assertEqual(bool(ui.point_omissions()), not complete)
                ui.session.save(self.path, complete=complete)
                with bundle.Bundle(self.path) as out:
                    self.assertEqual(out.verify(), expected)
                    if not complete:
                        self.assertIn("右踝中心", str(out.issues))

    def test_25_quickstart_selector(self):
        ui = self.ui
        prior = ui.last_dir
        self.addCleanup(setattr, ui, "last_dir", prior)
        self.addCleanup(events)
        self.addCleanup(slicer.mrmlScene.Clear, 0)
        calls = []
        def record_manual(filename, anchor):
            url = ui.manual_url(filename, anchor)
            calls.append((Path(url.toLocalFile()).name, url.fragment()))
        ui.open_manual = record_manual
        self.addCleanup(delattr, ui, "open_manual")
        folder = ROOT / "MedAnnotator" / "Resources" / "Examples"
        for idx, (key, title, anchor) in enumerate(demo.lessons()):
            with bundle.Bundle(folder / (key + ".medanno.zip")) as reader:
                expected = reader.verify()
            actions = ["开始练习", "查看示例"]
            if key == "DR":
                actions.append("从 5/6 继续")
            for action in actions:
                with self.subTest(task=title, action=action):
                    slicer.mrmlScene.Clear(0)
                    events()
                    def choose(d):
                        pick = slicer.util.findChild(d, "MedAnnotatorLesson")
                        pick.currentIndex = idx
                        self.assertIn(title, pick.currentText)
                        self.click_button(d, "操作步骤")
                        self.click_button(d, action)
                    self.respond(choose)
                    ui.practice()
                    events(4)
                    self.assertEqual(calls[-1], ("quickstart.html", anchor))
                    self.assertEqual(ui.last_dir, prior)
                    s = ui.session
                    self.assertEqual(s.template, expected["template"])
                    self.assertEqual(s.case["modality"], expected["modality"])
                    # NRRD decoding may round 0.9 to 0.8999999999999999.
                    model.check_source(expected["image"], s.case["image"])
                    np.testing.assert_allclose(s.case["image"]["ijk_to_ras"], expected["image"]["ijk_to_ras"],
                                               rtol=0, atol=1e-12)
                    if action == "查看示例":
                        self.assertEqual(s.case, expected)
                    elif action == "从 5/6 继续":
                        self.assertEqual(len(s.case["points"]), 5)
                        self.assertEqual(ui.point_omissions()[0][1], "ra")
                    elif key == "CT":
                        self.assertEqual(len(s.items), 2)
                        self.assertTrue(all(o["mask"] is None for o in s.items))
                    else:
                        self.assertFalse(s.items or s.case["image_values"] or s.case["points"])
        self.assertEqual(len(calls), 2 * len(demo.lessons()) + 1)

    def test_08_non_axial_detection(self):
        ui = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        ui.open_demo(True)
        events()
        ui.tools.connect()
        s = ui.session
        for name, axis in (("Yellow", 0), ("Green", 1)):
            sl = Slice(s, name)
            p, q = [110, 102, 22], [178, 165, 43]
            p[axis] = q[axis] = s.geometry.size[axis] // 2
            ui.draw2.click()
            sl.drag(p, q)
            self.assertEqual(s.current["box"]["slice_axis"], axis, ui.message.text)
            self.assertEqual(s.current["box"]["max_ijk_exclusive"][axis] -
                             s.current["box"]["min_ijk"][axis], 1)
        slicer.mrmlScene.Clear(0)
        events()

    @unittest.skipUnless(slicer.util.mainWindow(), "Requires the application toolbar")
    def test_26_resume_points_after_module_and_dicom(self):
        from slicer_interaction import grid_template
        import copy

        u = self.ui
        self.assertEqual(
            Path(slicer.modules.medannotator.path).resolve(), ROOT / "MedAnnotator" / "MedAnnotator.py"
        )

        slicer.mrmlScene.Clear(0)
        events()
        u.open_demo(False)
        events()
        self.assertTrue(u.choose_template(grid_template()))
        u.tabs.currentIndex = u.POINTS
        settle(u)
        s = u.session
        u.sequence_button.click()
        sl = Slice(s)
        sl.click([136, 710, 0])
        self.assertEqual(len(s.case["points"]), 1)
        self.assertTrue(s.dirty)
        bars = slicer.util.findChildren(slicer.util.mainWindow(), className="qSlicerMouseModeToolBar")
        self.assertTrue(bars)
        actions = {act.text: act for act in bars[0].actions()}
        self.assertIn("Window/level", actions)
        self.assertIn("View", actions)
        self.note(
            "Actual toolbar",
            bars[0].objectName,
            "templates",
            len(u.templates),
            "point placed",
            len(s.case["points"]),
        )
        initial = len(u.tools.bindings)
        self.assertTrue(initial)
        for j in range(4):
            old = copy.deepcopy(s.case["points"])
            d = s.volume.GetDisplayNode()
            original = d.GetColorNodeID()
            win = (d.GetWindow(), d.GetLevel())
            self.assertIn(original, (views.GREY, views.INVERTED_GREY))
            u.multi_button.click()
            self.assertTrue(u.multi_button.checked)
            self.assertNotEqual(original, d.GetColorNodeID())
            self.assertEqual(win, (d.GetWindow(), d.GetLevel()))
            if j % 2 == 0:
                slicer.util.selectModule("Welcome")
                events()
                self.assertFalse(u.entered)
                self.assertFalse(u.tools.bindings)
                slicer.util.selectModule("MedAnnotator")
                settle(u)
                self.assertTrue(u.entered)
            else:
                old_layout = u.lm.layout
                u.open_dicom()
                settle(u)
                self.assertEqual(u.lm.layout, slicer.vtkMRMLLayoutNode.SlicerLayoutDicomBrowserView)
                u.lm.setLayout(old_layout)
                settle(u)
                self.assertEqual(u.lm.layout, old_layout)
            if j % 2 == 0:
                self.assertFalse(u.multi_button.checked)
            else:
                self.assertTrue(u.multi_button.checked)
                u.multi_button.click()
            self.assertEqual(original, d.GetColorNodeID())
            self.assertEqual(win, (d.GetWindow(), d.GetLevel()))
            self.note("inversion check", j, "restored", original, "window stable", win)
            self.assertIs(s, u.session)
            self.assertTrue(s.dirty)
            self.assertEqual(s.case["points"], old)
            self.assertEqual(len(u.tools.bindings), initial)
            self.assertEqual(u.tabs.currentIndex, u.POINTS)
            self.assertEqual(
                s.volume.GetID(), u.lm.sliceWidget("Red").mrmlSliceCompositeNode().GetBackgroundVolumeID()
            )
            u.sequence_button.click()
            self.assertEqual(u.tools.mode, "point")
            self.assertEqual(u.point_key, s.point_missing()[0]["id"])
            key = u.point_key
            sl = Slice(s)
            d = s.volume.GetDisplayNode()
            views.window_level(s.volume, 800, 120)
            before = (d.GetWindow(), d.GetLevel())
            actions["Window/level"].trigger()
            events()
            self.assertTrue(u.window_notice.visible)
            u.multi_button.click()
            self.assertTrue(u.tools.native_window())
            self.assertTrue(u.multi_button.checked)
            sl.drag([145, 420, 0], [178, 458, 0])
            self.assertNotEqual(before, (d.GetWindow(), d.GetLevel()))
            adjusted = (d.GetWindow(), d.GetLevel())
            u.multi_button.click()
            self.assertEqual(original, d.GetColorNodeID())
            self.assertEqual(adjusted, (d.GetWindow(), d.GetLevel()))
            self.assertTrue(u.tools.native_window())
            self.assertEqual(s.case["points"], old)
            self.assertEqual(u.point_key, key)
            if j % 2:
                actions["View"].trigger()
            else:
                u.window_notice.click()
            events()
            self.assertFalse(u.tools.native_window())
            self.assertFalse(u.window_notice.visible)
            sl.click([160 + j * 45, 530, 0])
            self.assertIn(key, s.case["points"])
            self.assertEqual(len(s.case["points"]), j + 2)
            self.note(
                "DICOM" if j % 2 else "Module",
                "returned, correct point count",
                len(s.case["points"]),
                "event bindings",
                len(u.tools.bindings),
                "window/level drag OK",
            )
        self.assertEqual(15, len(s.point_missing()))
        self.assertEqual(5, len(s.case["points"]))
        slicer.mrmlScene.Clear(0)
        events()

    @unittest.skipUnless(slicer.util.mainWindow(), "Requires the module panel")
    def test_27_batch_inversion_and_language_in_module(self):
        from test_dr_batch import populate, dx
        from MedAnnotatorLib import dr_batch

        u = self.ui
        slicer.mrmlScene.Clear(0)
        events()
        self.addCleanup(events)
        self.addCleanup(slicer.mrmlScene.Clear, 0)
        self.addCleanup(lambda: u.toggle_language() if i18n.language() == "en" else None)
        with tempfile.TemporaryDirectory() as temp:
            src, dst = Path(temp) / "source", Path(temp) / "results"
            src.mkdir()
            dst.mkdir()
            populate(src, "A")
            populate(src, "B", delta=11, PhotometricInterpretation="MONOCHROME1")
            work = dr_batch.Worklist(src, dst, dx())
            self.assertTrue(u.open_entry(work, 0))
            settle(u)
            s = u.session
            self.assertIn("待复核", u.vol_pick.currentText)
            self.assertEqual(s.volume.GetDisplayNode().GetColorNodeID(), views.GREY)
            u.multi_button.click()
            for status, action in [("To review", "Invert"), ("待复核", "反色")]:
                u.toggle_language()
                settle(u)
                self.assertIs(s, u.session)
                self.assertIn(status, u.vol_pick.currentText)
                self.assertIn("A", u.vol_pick.currentText)
                self.assertTrue(u.multi_button.checked)
                self.assertTrue(u.batch_bar.visible)
                self.assertEqual(u.multi_button.text, action)
                self.assertEqual(s.volume.GetDisplayNode().GetColorNodeID(), views.INVERTED_GREY)
                self.assertFalse(s.dirty)
            s.set_value(None, "finding", "positive")
            u.refresh_status()
            self.assertIn("未保存", u.vol_pick.currentText)
            self.assertTrue(u.write_result(False))
            settle(u)
            self.assertIn("已存草稿", u.vol_pick.currentText)
            self.assertTrue(u.open_entry(work, 1))
            settle(u)
            self.assertFalse(u.multi_button.checked)
            self.assertIn("B", u.vol_pick.currentText)
            self.assertEqual(u.session.volume.GetDisplayNode().GetColorNodeID(), views.INVERTED_GREY)
            self.assertTrue(u.open_entry(dr_batch.Worklist(src, dst, dx()), 0))
            settle(u)
            self.assertIn("已存草稿", u.vol_pick.currentText)
            self.assertEqual(u.session.volume.GetDisplayNode().GetColorNodeID(), views.GREY)
            self.assertEqual(u.session.case["image_values"]["finding"], "positive")
