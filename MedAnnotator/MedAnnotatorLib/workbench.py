"""MedAnnotator main sidebar and Slicer lifecycle."""
from pathlib import Path

import qt
import slicer
import vtk

from .activity_ui import ActivityMonitor, command
from . import model, views
from .instances import InstancePanel
from .landmarks import PointPanel
from .model import require
from .segment import SegmentPanel
from .tasks import Tasks
from .dr_ui import DRQueue
from .widgets import (Fields, PRIMARY, SELECTED, button, combo, credit_label, style_panel,
                      fill_combo, label, layout, line, protect, row)

from .i18n import configure, language, tr, template_view


TEMPLATES = Path(__file__).resolve().parent.parent / "Resources" / "Templates"


class Workbench(Tasks, InstancePanel, SegmentPanel, PointPanel, DRQueue):
    IMAGE, INSTANCES, MASKS, POINTS = range(4)

    def __init__(self, parent_layout):
        self.entered = self.refreshing = self.closing = self.disposed = False
        self.session = None
        self.sessions = {}
        self.templates = [model.read_template(path) for path in sorted(TEMPLATES.glob("*.json"))]
        self.template_index = 0
        self.preselected = False
        self.volumes = []
        self.volume_numbers = {}
        self.inverted_display = None
        self.last_dir = ""
        self.custom_window = None
        self.needs_background = False
        self.observers = []
        self.frame = qt.QWidget()
        self.activity_monitor = ActivityMonitor(self)
        self.tools = views.SliceTools(self)
        self.frame.objectName = "MedAnnotatorSidebar"
        style_panel(self.frame)
        self.frame.setMinimumWidth(300)
        self.host = layout(self.frame, spacing=0, margin=0)
        parent_layout.setContentsMargins(2, 0, 2, 0)
        parent_layout.addWidget(self.frame)
        parent_layout.addStretch(1)
        self._build_panel()
        self.refresh_template()
        self.reset_empty()
        self.node_timer = qt.QTimer(self.frame)
        self.node_timer.setSingleShot(True)
        self.node_timer.connect("timeout()", protect(self.refresh_volumes))
        self.mask_timer = qt.QTimer(self.frame)
        self.mask_timer.setSingleShot(True)
        self.mask_timer.connect("timeout()", protect(self.settle_masks))
        self.layout_timer = qt.QTimer(self.frame)
        self.layout_timer.setSingleShot(True)
        self.layout_timer.connect("timeout()", protect(self.reconnect_views))
        self._observe()
        self.shortcuts = []
        parent = slicer.util.mainWindow()
        if parent:
            for key, fn in (("Esc", self.cancel_tool), ("Alt+S", self.save_draft),
                            ("Alt+Q", self.quality), ("Alt+Z", self.undo),
                            ("Alt+Left", lambda: self.next_instance(-1)),
                            ("Alt+Right", lambda: self.next_instance(1))):
                sc = qt.QShortcut(qt.QKeySequence(key), parent)
                sc.setEnabled(False)
                sc.connect("activated()", protect(fn))
                self.shortcuts.append(sc)

    def _build_panel(self):
        self.panel = qt.QWidget(self.frame)
        self.main = layout(self.panel, spacing=6, margin=3)
        self.host.addWidget(self.panel)
        self._header()
        self._tabs()
        self._footer()

    def toggle_language(self):
        """Rebuild translated controls, preserving every open task and its undo history."""
        require(not self.tools.vertices and not self.tools.move and not self.tools.drag,
                tr("Finish or cancel the drawing before switching languages."))
        self.flush_fields()
        self.tools.disconnect()
        self.stop_effect()
        tab = self.tabs.currentIndex
        choices = (self.new_class.currentIndex, self.depth.value, self.show_box_tag.checked,
                   self.compact_button.checked, self.opacity_slider.value, self.diameter.value,
                   self.sphere.checked, self.curve_name.text, self.scope(), self.curve_picker.currentIndex)
        native = (self.editor, self.editor_node, self.effect_observer, self.islands_apply, self.bound_session)
        old = self.panel
        self.host.removeWidget(old)
        old.hide()
        configure("en" if language() == "zh" else "zh")
        self.refreshing = True
        try:
            self._build_panel()
            (self.editor, self.editor_node, self.effect_observer, self.islands_apply, self.bound_session) = native
            if self.editor:
                self.native_layout.addWidget(self.editor)
            self.tabs.currentIndex = tab
            self.depth.value, self.show_box_tag.checked, self.compact_button.checked = choices[1:4]
            self.opacity_slider.value, self.diameter.value, self.sphere.checked = choices[4:7]
            self.curve_name.text = choices[7]
            if self.custom_window is not None:
                self.custom_window["name"] = tr("Custom")
                self.custom_button.toolTip = tr(
                    "Recall width {0:g} and level {1:g}. Update in W/L. Resets when Slicer closes.",
                    self.custom_window["width"], self.custom_window["level"])
            self.sync_volume_pick()
            if self.session:
                self.refresh_all()
                self.refresh_points(choices[8])
                self.curve_picker.currentIndex = choices[9]
                self.hint(self.box_hint() if tab == self.INSTANCES else tr("Language updated."))
            else:
                self.refresh_template()
                self.reset_empty()
            self.new_class.currentIndex = choices[0]
        finally:
            self.refreshing = False
            old.deleteLater()
            if self.entered:
                self.tools.connect()
                self.tools.box_tags.schedule()
        if not slicer.app.testingEnabled():
            qt.QSettings().setValue("MedAnnotator/Language", language())

    def _header(self):
        self.status = label(tr("No image"), bold=True)
        self.status.setMinimumWidth(44)
        self.status.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Preferred)
        self.demo_button = button(tr("Practice"), self.practice, tip=tr("Load a synthetic image, optionally with example annotations."))
        self.compact_button = button(tr("Compact"), self.toggle_compact, tip=tr("Hide image, template and view tools to make more room for fields"),
                                     checkable=True)
        self.language_button = button("EN" if language() == "zh" else "中文", self.toggle_language,
                                      tip=tr("Switch MedAnnotator to Simplified Chinese."))
        self.language_button.objectName = "MedAnnotatorLanguage"
        self.language_button.accessibleName = self.language_button.toolTip
        self.main.addLayout(row((self.status, 1), self.compact_button, self.demo_button, self.language_button,
                                 button(tr("Help"), self.help, tip=tr("See Quick start, Reference, shortcuts and the bundle format."))))
        self.source_block = qt.QWidget()
        source_layout = layout(self.source_block)
        self.vol_pick = combo(self.volume_selected)
        self.batch_header()
        self.vol_pick.view().setMinimumWidth(440)
        source_layout.addLayout(row((self.vol_pick, 1), button(tr("Open"), self.open_volume,
                                  tip=tr("Open a NIfTI, NRRD, MHA or grayscale image")),
                                  button("DICOM", self.open_dicom, tip=tr("Open Slicer’s DICOM browser to import and load a series.")), self.batch_button))
        self.template_pick = combo(self.template_selected)
        self.template_more = button(tr("Template  "), tip=tr("Edit, import or export a template."))
        self.template_more.setMinimumWidth(66 if language() == "zh" else 91)
        self.template_menu = qt.QMenu(self.template_more)
        self.template_menu.setToolTipsVisible(True)
        for text, fn, tip in ((tr("Edit template…"), self.edit_template, tr("Manage classes, fields, points, edges and presets.")),
                              (tr("Import template…"), self.import_template, tr("Choose and validate a local JSON template.")),
                              (tr("Export template…"), self.export_template, tr("Save the current template as JSON."))):
            action = self.template_menu.addAction(text)
            action.toolTip = tip
            action.connect("triggered()", protect(fn))
        self.template_menu.addSeparator()
        self.save_copy_action = self.template_menu.addAction(tr("Save corrected image…"))
        self.save_copy_action.toolTip = tr("Save the transformed copy so you can reopen its annotations.")
        self.save_copy_action.connect("triggered()", protect(self.save_copy))
        self.template_more.setMenu(self.template_menu)
        source_layout.addLayout(row((self.template_pick, 1), self.template_more))
        self.main.addWidget(self.source_block)
        self.overview = label("")
        self.overview.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
        self.main.addWidget(self.overview)
        self.window_row = qt.QWidget()
        self.window_layout = qt.QGridLayout(self.window_row)
        self.window_layout.setSpacing(3)
        self.window_layout.setContentsMargins(0, 0, 0, 0)
        self.main.addWidget(self.window_row)
        self.view_row = qt.QWidget()
        line_ = layout(self.view_row, horizontal=True, spacing=3)
        for text, fn, tip in (
                (tr("Auto"), lambda: self.apply_window(None), tr("Automatically set window and level for this image.")),
                (tr("W/L"), self.adjust_window, tr("Preview width and level and remember a custom setting for this session.")),
                (tr("Custom"), self.recall_window, tr("Set a custom window on first use. Recall it until Slicer closes.")),
                (tr("Fit"), self.fit, tr("Restore image axes and fit to the view. Shortcut F.")),
                (tr("Single"), self.single_view, tr("Maximize the red slice for a single-plane view.")),
                (tr("Quad"), self.view_action, tr("Show three orthogonal slices and the 3D view."))):
            b = button(text, fn, tip=tip)
            b.setSizePolicy(qt.QSizePolicy.Minimum, qt.QSizePolicy.Fixed)
            line_.addWidget(b)
            if text == tr("Custom"):
                self.custom_button = b
            if text == tr("Quad"):
                self.multi_button = b
                b.styleSheet = SELECTED
        self.main.addWidget(self.view_row)
        self.window_notice = button(tr("W/L active · Return to annotation"), self.tools.leave_native_window, PRIMARY,
                                    tip=tr("Leave Slicer window/level or placement mode. Select a segmentation effect again to edit masks."))
        self.window_notice.hide()
        self.main.addWidget(self.window_notice)
        self.files = qt.QWidget()
        file_row = layout(self.files, horizontal=True, spacing=4)
        self.import_button = button(tr("Load"), self.load_result, tip=tr("Load a draft or completed bundle for this image"))
        self.draft_button = button(tr("Save draft"), self.save_draft, tip=tr("Save an incomplete task to resume later  [Alt+S]"))
        self.check_button = button(tr("Review"), self.quality, tip=tr("Find missing fields and landmarks  [Alt+Q]"))
        self.finish_button = button(tr("Export"), self.finish, PRIMARY, tr("Check required items and export a completed bundle."))
        for b in (self.import_button, self.draft_button, self.check_button, self.finish_button):
            file_row.addWidget(b)
        self.main.addWidget(self.files)
        self.hint_box = qt.QWidget()
        self.hint_box.objectName = "HintBox"
        h = layout(self.hint_box, horizontal=True, spacing=4, margin=4)
        self.message = label("", wrap=True)
        self.undo_button = button(tr("Undo"), self.undo, tip=tr("Undo a box, point, path or field edit  [Alt+Z]"))
        self.cancel_button = button(tr("Cancel"), self.cancel_tool, tip=tr("Discard this drawing and exit the current tool. Shortcut Esc."))
        self.cancel_button.hide()
        h.addWidget(self.message, 1)
        h.addWidget(self.cancel_button)
        h.addWidget(self.undo_button)
        self.main.addWidget(self.hint_box)

    def _tabs(self):
        self.tabs = qt.QTabWidget()
        self.pages = []
        for title, tip in ((tr("Image"), tr("Set modality, image classification and image-level fields.")), (tr("Instances"), tr("Draw boxes, select instances and edit their classes and fields.")),
                           (tr("Mask"), tr("Create or edit the selected instance’s mask.")), (tr("Points"), tr("Mark landmarks, connect a skeleton and check for missing points."))):
            page = qt.QWidget()
            self.tabs.setTabToolTip(self.tabs.addTab(page, title), tip)
            self.pages.append(page)
        global_layout = layout(self.pages[self.IMAGE], margin=8, spacing=8)
        self.modalities = {"ANY": tr("Unspecified"), "CT": "CT", "MR": "MR", "DX": "DR / DX"}
        self.modality_pick = combo(self.modality_changed)
        global_layout.addLayout(row(label(tr("Image modality")), (self.modality_pick, 1)))
        self.image_info = label("", wrap=True)
        global_layout.addWidget(self.image_info)
        global_layout.addWidget(line())
        self.global_fields = Fields()
        global_layout.addWidget(self.global_fields)
        global_layout.addWidget(label(tr("* Required. Image fields apply to the entire selected image or volume."), wrap=True))
        global_layout.addStretch(1)
        self.make_instances(self.pages[self.INSTANCES])
        self.make_segment(self.pages[self.MASKS])
        self.make_landmarks(self.pages[self.POINTS])
        self.tabs.currentIndex = self.INSTANCES
        self.tabs.connect("currentChanged(int)", protect(self.tab_changed))
        self.tabs.connect("tabBarClicked(int)", self.activity_monitor.tab)
        self.main.addWidget(self.tabs)
        self.update_tab_size()

    def _footer(self):
        self.welcome = qt.QWidget()
        block = layout(self.welcome, spacing=9, margin=8)
        block.addWidget(line())
        block.addWidget(label(tr("Start annotating"), bold=True))
        block.addWidget(label(tr("Open a grayscale image, load a series in DICOM or select a loaded image above."), wrap=True))
        block.addWidget(button(tr("Practice 3D boxes and masks"), lambda: self.open_demo(True), PRIMARY,
                               tr("Generate a synthetic chest volume for boxes and masks.")))
        block.addWidget(button(tr("Practice 2D landmarks and paths"), lambda: self.open_demo(False),
                               tip=tr("Generate a single-frame image for point placement and skeletons.")))
        block.addWidget(label(tr("Bundles include local time, step and voxel change counts. Nothing is uploaded. Keep the image separately."), wrap=True))
        self.main.addWidget(self.welcome)
        self.credit = credit_label()
        self.main.addWidget(self.credit)

    def _observe(self):
        scene = slicer.mrmlScene
        interaction = slicer.app.applicationLogic().GetInteractionNode()
        self.observers.append((interaction, interaction.AddObserver(
            interaction.InteractionModeChangedEvent, protect(self.tools.window_changed))))
        for event, fn in ((scene.StartCloseEvent, self.before_close),
                          (scene.EndCloseEvent, self.after_close),
                          (scene.EndImportEvent, self.after_import)):
            self.observers.append((scene, scene.AddObserver(event, protect(fn))))

        @vtk.calldata_type(vtk.VTK_OBJECT)
        def nodes_changed(caller, event, node):
            if node and node.IsA("vtkMRMLScalarVolumeNode") and not node.IsA("vtkMRMLLabelMapVolumeNode"):
                if not self.closing and not self.disposed and self.entered:
                    if event == "NodeAddedEvent":
                        self.needs_background = True
                    self.node_timer.start(100)
        for event in (scene.NodeAddedEvent, scene.NodeRemovedEvent):
            self.observers.append((scene, scene.AddObserver(event, nodes_changed)))
        self.lm = slicer.app.layoutManager()
        if self.lm:
            self.lm.connect("layoutChanged(int)", self.layout_changed)

    def enter(self):
        if self.disposed or self.entered:
            return
        self.entered = True
        self.activity_monitor.enter()
        for sc in self.shortcuts:
            sc.setEnabled(True)
        self.tools.connect()
        self.needs_background = True
        self.refresh_volumes()
        if self.session:
            self.session.editing = not self.tools.native_window() and not self.tools.mode
            self.session.refresh_visibility()
            self.refresh_all()

    def exit(self):
        if not self.entered:
            return
        self.restore_grayscale()
        self.activity_monitor.exit()
        self.entered = False
        for sc in self.shortcuts:
            sc.setEnabled(False)
        self.node_timer.stop()
        self.layout_timer.stop()
        self.tools.disconnect()
        self.stop_effect()
        if self.session and self.session.volume.GetScene() and not self.closing:
            self.session.editing = False
            self.session.refresh_visibility()

    def cleanup(self):
        self.exit()
        self.disposed = True
        if self.lm:
            self.lm.disconnect("layoutChanged(int)", self.layout_changed)
        for obj, tag in self.observers:
            obj.RemoveObserver(tag)
        self.observers.clear()
        self.mask_timer.stop()
        self.detach_editor()
        for s in self.sessions.values():
            s.close()
        self.sessions.clear()
        for sc in self.shortcuts:
            sc.deleteLater()
        self.shortcuts.clear()

    def before_close(self, *_):
        self.closing = True
        self.restore_grayscale(restore=False)
        self.activity_monitor.pause()
        self.node_timer.stop()
        self.mask_timer.stop()
        self.layout_timer.stop()
        self.tools.disconnect()
        self.detach_editor()
        for s in self.sessions.values():
            s.close()
        self.sessions.clear()
        self.session = None
        self.volumes = []
        self.volume_numbers.clear()

    def after_close(self, *_):
        self.closing = False
        if self.entered and not self.disposed:
            self.reset_empty()
            self.node_timer.start(80)
            self.layout_timer.start(90)

    def after_import(self, *_):
        if self.entered and not self.closing:
            self.needs_background = True
            self.node_timer.start(120)

    def layout_changed(self, *_):
        if self.entered and not self.closing and not self.disposed:
            self.layout_timer.start(80)

    def reconnect_views(self):
        if self.entered and not self.closing:
            if self.in_editor():
                self.stop_effect()
            self.tools.connect()
            if self.needs_background:
                self.refresh_volumes()

    def reset_empty(self):
        self.activity_monitor.pause()
        self.session = None
        self.tools.box_tags.schedule()
        self.compact_button.hide()
        self.source_block.show()
        self.overview.hide()
        self.status.text = tr("MedAnnotator")
        self.status.toolTip = ""
        self.status.styleSheet = "font-weight:600;"
        self.tabs.hide()
        self.files.hide()
        self.view_row.hide()
        self.window_notice.hide()
        self.display_batch()
        self.window_row.hide()
        self.welcome.show()
        self.hint_box.hide()
        self.refresh_instances()
        self.refresh_seg()
        self.global_fields.build(None)

    @command
    def toggle_compact(self):
        if not self.session:
            return
        compact = self.compact_button.checked
        self.compact_button.text = tr("Expand") if compact else tr("Compact")
        self.compact_button.toolTip = (tr("Show image, template and view tools.") if compact else
                                       tr("Hide image, template and view tools to make more room for fields."))
        self.source_block.visible = self.view_row.visible = not compact
        self.overview.visible = compact
        volume = self.session.volume
        number = self.volume_numbers.get(volume.GetID())
        name = volume.GetName()
        if getattr(self.session, "dr_queue", None):
            queue, index = self.session.dr_queue
            number, name = index + 1, queue.rows[index].key
        title = (f"#{number:03d}  " if number else "") + name + "   /   " + template_view(self.session.template)["name"]
        self.overview.toolTip = title
        self.overview.text = qt.QFontMetrics(self.overview.font).elidedText(title, qt.Qt.ElideMiddle,
                                                                 max(265, self.frame.width-18))
        self.update_tab_size()

    def require_session(self):
        require(self.session and self.session.volume.GetScene(), tr("Load and select an image first"))

    def hint(self, text, warning=False):
        if not hasattr(self, "message"):
            return
        self.message.text = str(text)
        self.message.toolTip = str(text)
        shade = "rgba(211,132,28,30)" if warning else "rgba(12,158,145,22)"
        self.hint_box.styleSheet = "QWidget#HintBox {background-color:" + shade + "; border-radius:4px;}"
        self.message.styleSheet = "background-color:transparent;"

    def refresh_activity_tip(self):
        s = self.session
        if not s or s.closed:
            return
        totals = s.activity.totals()
        counts = tr("Local activity · {0} effective / {1} total steps · {2} voxel changes").format(
            totals["effective_steps"], totals["total_steps"], totals["changed_voxels"])
        def hms(ms):
            minutes, seconds = divmod(ms // 1000, 60)
            return f"{minutes // 60:02d}:{minutes % 60:02d}:{seconds:02d}"

        duration = tr("Foreground {0} · Active {1}").format(
            hms(totals["window_active_ms"]), hms(totals["active_ms"]))
        text = (s.path or tr("Use Save draft or Export to save your work")) + "\n" + counts + "\n" + duration
        if self.status.toolTip != text:
            self.status.toolTip = text

    def refresh_status(self):
        s = self.session
        if not s:
            return
        self.refresh_volume_row()
        self.display_batch()
        state, _ = self.volume_state(s)
        self.status.text = (tr("{0}   ·   1 instance", state) if len(s.items) == 1 else
                            tr("{0}   ·   {1} instances", state, len(s.items)))
        self.refresh_activity_tip()
        self.status.styleSheet = "font-weight:600;" + ("color:#c27417;" if s.dirty else "")
        self.undo_button.enabled = bool(s.history)
        self.tabs.setTabText(self.INSTANCES, tr("Instances {0}", len(s.items)) if s.items else tr("Instances"))
        if not s.items and s.point_fields():
            self.status.text = state
        unfilled = s.pending_image_fields()
        self.tabs.setTabText(self.IMAGE, tr("Image *") if unfilled else tr("Image"))
        pending = sum(len(s.point_missing(sid))
                      for sid in [None]+[obj["id"] for obj in s.items])
        self.tabs.setTabText(self.POINTS, tr("Points {0}", pending) if pending else tr("Points"))

    def modality_changed(self, index):
        s = self.session
        if index >= 0 and s and not self.refreshing:
            code = list(self.modalities)[index]
            if code != s.case["modality"]:
                s.remember()
                s.case["modality"] = code
                s.changed("fields")
                self.hint(tr("Modality updated in the bundle. Image data and template remain unchanged."))

    def refresh_modality(self):
        fill_combo(self.modality_pick, self.modalities.values(),
                   list(self.modalities).index(self.session.case["modality"]))

    def mode_changed(self):
        self.tools.box_tags.schedule()
        mode = self.tools.mode
        self.draw2.checked, self.draw3.checked = mode == "box2", mode == "box3"
        self.place_button.checked = mode == "point"
        if mode != "point":
            self.armed_state = None
            if self.session and not self.closing and hasattr(self, "status_buttons"):
                self.update_status_buttons()
        self.curve_button.checked = mode == "curve"
        self.curve_button.text = tr("End path") if mode == "curve" else tr("Start path")
        self.curve_button.toolTip = (tr("Finish this path with at least two vertices.") if mode == "curve" else
                                     tr("Click each vertex. Right-click to finish."))
        self.cancel_button.visible = bool(mode)
        self.undo_button.visible = not mode and self.tabs.currentIndex != self.MASKS
        if self.session and not self.closing:
            self.session.editing = self.entered and not mode and not self.in_editor() and not self.tools.native_window()
            self.session.refresh_visibility()

    def cancel_tool(self):
        if self.in_editor():
            self.stop_effect()
        elif self.tools.mode or self.tools.move:
            self.tools.cancel()
            self.hint(tr("Tool canceled"))

    @command
    def undo(self):
        if not self.session:
            return
        if self.tabs.currentIndex == self.MASKS:
            if self.editor:
                self.history_seg(False)
            return
        self.tools.cancel()
        self.detach_editor()
        self.session.undo()
        self.hint(tr("Last annotation edit undone"))

    def view_key(self, key):
        if self.tools.mode or self.tools.move or not self.session:
            return False
        fn = {"b": lambda: self.draw(False), "v": lambda: self.draw(True),
              "j": lambda: self.next_instance(1), "k": lambda: self.next_instance(-1),
              "f": self.fit}.get(key)
        if fn:
            fn()
            return True
        return False

    def update_tab_size(self):
        for i, page in enumerate(self.pages):
            page.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Preferred
                               if i == self.tabs.currentIndex else qt.QSizePolicy.Ignored)
        self.tabs.updateGeometry()

    def tab_changed(self, index):
        self.tools.cancel()
        self.undo_button.visible = index != self.MASKS
        if index != self.MASKS:
            self.stop_effect()
        self.update_tab_size()
        self.update_box_controls()
        if self.session and not self.refreshing:
            self.hint((tr("Fill in image-level fields"), self.box_hint(),
                       tr("Masks are linked to the current instance"), tr("Mark points in template order. Edges appear when both ends are placed."))[index])

    def update_box_controls(self):
        if self.session:
            self.session.edit_boxes = self.tabs.currentIndex == self.INSTANCES and self.tools.mpr.show_handles
            self.session.refresh_visibility()
        self.tools.box_tags.schedule()

    def settle_masks(self):
        if self.session and not self.closing and not self.disposed:
            if self.activity_monitor.pointer is None:
                self.session.flush_masks()
            self.refresh_list()

    def on_change(self, reason):
        if self.refreshing or self.closing or not self.session:
            return
        if reason == "error":
            self.hint(self.session._file_error, True)
            return
        self.refresh_status()
        if reason not in ("fields", "saved", "mask", "points", "curves"):
            self.tools.box_tags.schedule()
        if reason == "mask":
            self.mask_timer.start(120)
        elif reason in ("fields", "saved"):
            self.refresh_list()
        elif reason in ("points", "curves"):
            self.refresh_points()
            self.refresh_list()
        else:
            if reason == "selection" and self.in_editor():
                self.stop_effect()
            self.refresh_instances()
            self.refresh_points()
            self.refresh_seg()
            if reason == "undo":
                self.global_fields.build(self.session)
                self.refresh_modality()

    def refresh_all(self):
        s = self.session
        if not s:
            self.reset_empty()
            return
        self.update_box_controls()
        self.refreshing = True
        try:
            self.welcome.hide()
            for w in (self.tabs, self.files, self.view_row, self.hint_box, self.compact_button):
                w.show()
            self.tools.window_changed()
            self.toggle_compact()
            self.refresh_template()
            self.refresh_status()
            self.refresh_instances()
            self.refresh_points()
            self.refresh_seg()
            self.global_fields.build(s)
            dims = " × ".join(str(n) for n in s.geometry.size)
            spacing = " × ".join(f"{n:.3g}" for n in s.geometry.spacing)
            self.refresh_modality()
            self.image_info.text = tr("Dimensions   {0}\nSpacing   {1} mm", dims, spacing)
            self.refresh_view_action()
        finally:
            self.refreshing = False
        self.update_tab_size()
