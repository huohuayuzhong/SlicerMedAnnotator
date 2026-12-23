"""Source selection, explicit file saves, task switching and quality control."""
import copy
import hashlib
from pathlib import Path
from .activity_ui import command
from .i18n import tr, template_view, language
import qt
import slicer

from . import bundle, demo, model, views
from .model import require
from .scene import Session, modality_of, transformed_copy
from .widgets import (PRIMARY, actions, blocked, busy, button, clear, confirm, credit_label, dialog, fill_combo, label,
                      protect, row, spin)


class Tasks:
    def refresh_volumes(self):
        if self.disposed or self.closing:
            return
        volumes = [v for v in slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode")
                   if not v.IsA("vtkMRMLLabelMapVolumeNode") and v.GetImageData()
                   and v.GetImageData().GetNumberOfScalarComponents() == 1 and not v.GetHideFromEditors()]
        self.volumes = volumes
        for key, old in list(self.sessions.items()):
            if not old.volume.GetScene():
                if old is self.session:
                    self.tools.cancel()
                    self.detach_editor()
                    self.activity_monitor.pause()
                    self.restore_grayscale()
                    self.session = None
                old.active = False
                old.refresh_visibility()
                old.close()
                self.sessions.pop(key)
        if not volumes:
            fill_combo(self.vol_pick, [tr("Choose a loaded image")])
            self.reset_empty()
            return
        if self.lm and self.lm.layout == slicer.vtkMRMLLayoutNode.SlicerLayoutDicomBrowserView:
            self.needs_background = True
            self.sync_volume_pick()
            return
        selected = self.session.volume if self.session else None
        if self.needs_background and self.lm:
            self.needs_background = False
            red = self.lm.sliceWidget("Red")
            uid = red.mrmlSliceCompositeNode().GetBackgroundVolumeID() if red else None
            selected = next((v for v in volumes if v.GetID() == uid), selected)
        if selected not in volumes and not self.session:
            selected = volumes[-1]
        self.sync_volume_pick()
        if selected and (not self.session or self.session.volume != selected):
            self.switch_to(selected)

    @staticmethod
    def volume_state(s):
        if not s or s.closed:
            return tr("Not opened"), ""
        if s.dirty:
            state = tr("Unsaved")
        elif s.case["status"] == "complete":
            state = tr("Complete")
        elif getattr(s, "predicted", False) and not s.path:
            state = tr("To review")
        else:
            state = tr("Draft saved") if s.path else tr("Opened")
        spec, _ = s.point_group()
        linked = s.point_fields()
        total = sum(p.get("required", True) or p["id"] in linked for p in spec["points"])
        if total:
            info = f"{total - len(s.point_missing())}/{total}"
        elif s.items:
            info = tr("1 instance") if len(s.items) == 1 else tr("{0} instances", len(s.items))
        else:
            info = ""
        return state, info

    def volume_row(self, index):
        v = self.volumes[index]
        key = v.GetID()
        if key not in self.volume_numbers:
            self.volume_numbers[key] = len(self.volume_numbers) + 1
        s = self.sessions.get(key)
        state, progress = self.volume_state(s)
        number = f"#{self.volume_numbers[key]:03d}"
        depth = v.GetImageData().GetDimensions()[2]
        size = tr("{0} slices", depth) if depth > 1 else tr("Single frame")
        uid = (v.GetAttribute("DICOM.instanceUIDs") or "").split(None, 1)
        storage = v.GetStorageNode()
        file = storage.GetFileName() if storage and not uid else None
        name = Path(file).name if file else v.GetName()
        if uid:
            code = hashlib.sha256(uid[0].encode()).hexdigest()[:6].upper()
            name = f"{code}  {name}"
        if getattr(s, "dr_queue", None):
            work, position = s.dr_queue
            number = f"#{position+1:03d}"
            name = work.rows[position].key
            text = "  ".join(x for x in (number, name, state, progress) if x)
            details = [text, tr("The number is the position in this batch. Check the case ID.")]
        else:
            text = "  ".join(x for x in (number, state, progress, name, size) if x)
            details = [text, tr("Numbers are local to this scene. Not opened means you have not started a task on this image.")]
        if file and name != v.GetName():
            details.append(tr("Scene name  ") + v.GetName())
        if s:
            details.append(template_view(s.template)["name"])
            if s.point_fields():
                details.append(tr("Reviewed {0}, placed {1}", progress, len(s.case["points"])))
            if s.path:
                details.append(tr("Bundle  ") + Path(s.path).name)
        return text, "\n".join(details), state

    def refresh_volume_row(self, idx=None):
        c = self.vol_pick
        if idx is None:
            idx = c.currentIndex
            if (idx < 0 or idx >= len(self.volumes) or not self.session
                    or self.volumes[idx] != self.session.volume or c.count != len(self.volumes)):
                return
        text, tip, state = self.volume_row(idx)
        dark = c.palette.color(qt.QPalette.Base).lightness() < 128
        colors = ({tr("Complete"): "#64E2CA", tr("Unsaved"): "#FFBA77", tr("Draft saved"): "#91C4FF"} if dark else
                  {tr("Complete"): "#08796E", tr("Unsaved"): "#A7530B", tr("Draft saved"): "#28639E"})
        with blocked(c):
            c.setItemText(idx, text)
            c.setItemData(idx, tip, qt.Qt.ToolTipRole)
            brush = qt.QBrush(qt.QColor(colors[state])) if state in colors else None
            c.setItemData(idx, brush, qt.Qt.ForegroundRole)
            if idx == c.currentIndex:
                c.toolTip = tip

    def sync_volume_pick(self):
        idx = self.volumes.index(self.session.volume) if self.session and self.session.volume in self.volumes else -1
        fill_combo(self.vol_pick, [""] * len(self.volumes) or [tr("Select image")], idx)
        self.vol_pick.toolTip = tr("Choose the image to annotate")
        for row_idx in range(len(self.volumes)):
            self.refresh_volume_row(row_idx)

    def volume_selected(self, idx):
        if not self.refreshing and 0 <= idx < len(self.volumes):
            self.switch_to(self.volumes[idx])

    def confirm_switch(self):
        s = self.session
        if not s or not s.volume.GetScene():
            return True
        if self.tools.move:
            self.tools.cancel()
        self.flush_fields()
        s.sync()
        missing = self.point_omissions()
        if not s.dirty and not missing and not self.tools.mode:
            return True
        intro = ""
        if missing:
            intro = tr("Landmarks still missing in the current image\n") + "\n".join(m[2] for m in missing) + "\n\n"
        if self.tools.mode == "curve" and self.tools.vertices:
            intro += tr("The unfinished path will be discarded.\n")
        return confirm(tr("Switch image"), intro + tr("Your annotations remain in this scene. Save a bundle before closing it."),
                       tr("Switch image"), tr("Go back"))

    def switch_to(self, volume, preferred=None, confirmed=False):
        if self.session and self.session.volume == volume:
            self.sync_volume_pick()
            return True
        old = self.session
        try:
            if not confirmed and not self.confirm_switch():
                if old:
                    views.show_volume(old.volume, fit=False)
                return False
            if volume.GetParentTransformNode():
                if not confirm(tr("Image has a transform"), tr("Create a working copy with the spatial transform applied. Nonlinear resampling may change spacing and pixel values. The source stays unchanged.\n\nSave the corrected image separately. Reopen the same copy to load its annotations."), tr("Create copy")):
                    if old:
                        views.show_volume(old.volume, fit=False)
                    return False
                with busy():
                    volume = transformed_copy(volume)
            with busy():
                if volume not in self.volumes:
                    self.volumes.append(volume)
                session = self.sessions.get(volume.GetID()) or Session.find_saved(volume)
                if not session:
                    mod = modality_of(volume)
                    suggested = preferred or (None if self.preselected else
                                              {"MR": "mr", "DX": "dx", "CT": "general"}.get(mod))
                    t = next((t for t in self.templates if t["id"] == suggested), self.active_template())
                    session = Session(volume, t)
                self.set_active(session)
                views.show_volume(volume)
            if volume.GetAttribute("MedAnnotator.HardenedCopy"):
                self.hint(tr("Using the corrected copy. Save it separately from the Template menu."), True)
            else:
                self.hint(tr("Drag a box on a slice or switch to Image, Mask or Points."))
            return True
        finally:
            self.sync_volume_pick()

    def set_active(self, s):
        self.activity_monitor.pause()
        if self.session and not self.session.closed:
            self.session.flush_masks()
        self.tools.cancel()
        self.detach_editor()
        if self.session and self.session is not s:
            if self.session.volume != s.volume:
                self.restore_grayscale()
            self.stop_surface()
            self.session.active = False
            self.session.callback = None
            self.session.refresh_visibility()
        self.session = s
        self.sessions[s.volume.GetID()] = s
        s.active = True
        self.activity_monitor.refresh()
        s.editing = self.entered and not self.tools.native_window()
        s.callback = self.on_change
        s.refresh_visibility()
        self.template_index = self.add_template(s.template)
        self.refresh_all()
        self.sync_volume_pick()
        if s.template["landmarks"]["points"] and (not s.template["image_fields"] or s.point_fields()):
            self.tabs.currentIndex = self.IMAGE if s.pending_image_fields() else self.POINTS
        elif self.tabs.currentIndex == self.MASKS and not s.items:
            self.tabs.currentIndex = self.INSTANCES

    def open_dicom(self):
        self.cancel_tool()
        self.needs_background = True
        views.show_dicom()

    def open_volume(self):
        path = qt.QFileDialog.getOpenFileName(slicer.util.mainWindow(), tr("Open grayscale image"), self.last_dir,
             tr("Image files (*.nii *.nii.gz *.nrrd *.nhdr *.mha *.mhd *.png *.tif *.tiff *.jpg *.jpeg);;All files (*)"))
        if not path or not self.confirm_switch():
            return
        self.last_dir = str(Path(path).parent)
        with busy():
            volume = slicer.util.loadVolume(path, {"show": False})
        require(volume, tr("Could not read the image"))
        self.switch_to(volume, confirmed=True)

    def practice(self):
        d, form = dialog(tr("Choose a practice task"), 400)
        form.addWidget(label(tr("Follow the Quick start exercises"), True))
        pick = qt.QComboBox()
        pick.objectName = "MedAnnotatorLesson"
        pick.toolTip = tr("Choose a task to load a synthetic image and its template.")
        for n, (_, title, _) in enumerate(demo.lessons(), 1):
            pick.addItem(f"{n:02}　{title}")
        form.addWidget(pick)
        def choice():
            return demo.lessons()[pick.currentIndex]
        draft = button(tr("Resume 5/6"), lambda: d.done(5), tip=tr("Load a draft missing the right ankle center for review."))
        pick.connect("currentIndexChanged(int)", lambda *_: draft.setVisible(choice()[0] == "DR"))
        draft.hide()
        form.addLayout(row(button(tr("Steps"), lambda: self.open_manual("quickstart.html", choice()[2]),
                                   tip=tr("Open this task in the offline guide.")), None, draft,
                           button(tr("View example"), lambda: d.done(4), tip=tr("Open the completed example for inspection or editing.")),
                           button(tr("Start task"), lambda: d.done(3), PRIMARY,
                                  tip=tr("Load an image and a template. The mask task starts with two boxes. Other tasks start empty."))))
        form.addWidget(label(tr("Open a synthetic image"), True))
        filled = qt.QCheckBox(tr("Include example annotations"))
        filled.toolTip = tr("Load the example results for viewing and editing.")
        filled.objectName = "exampleAnnotations"
        form.addWidget(filled)
        form.addLayout(row(button(tr("3D boxes and masks"), d.accept, tip=tr("Practice boxes and masks on a synthetic chest volume.")),
                           button(tr("2D points and paths"), lambda: d.done(2), tip=tr("Practice landmarks and lines on a synthetic radiograph."))))
        form.addLayout(row(label(tr("Synthetic data only. Save your practice results separately.")), None, button(tr("Cancel"), d.reject)))
        option = d.exec_()
        if option in (1, 2):
            self.open_demo(option == 1, filled.checked)
        elif option in (3, 4, 5):
            self.open_lesson("DRDraft" if option == 5 else choice()[0], option != 3)

    def open_lesson(self, key, filled=False):
        """Prepare a new synthetic task without replacing a working volume or save directory."""
        require(key in demo.CASES, tr("Unknown exercise"))
        folder = Path(__file__).resolve().parents[1] / "Resources" / "Examples"
        # Start the segmentation exercise with annotated boxes, but no mask.
        source = "CTBoxes" if key == "CT" and not filled else key
        path = folder / (source + bundle.SUFFIX)
        with bundle.Bundle(path) as reader:
            template = reader.case["template"]
            modality = reader.case["modality"]
        if not self.confirm_switch():
            return
        with busy():
            if key == "MR":
                name = "MR.nrrd"
                volume = slicer.util.loadVolume(str(folder / name), {"show": False})
                require(volume, tr("Could not load the practice image"))
                volume.SetAttribute("MedAnnotator.Modality", modality)
            else:
                volume = demo.legs() if modality == "DX" else demo.chest()
        self.switch_to(volume, template["id"], confirmed=True)
        if filled or key in ("CT", "DRDraft"):
            previous_dir = self.last_dir
            try:
                self.load_path(path)
            finally:
                self.last_dir = previous_dir
        self.tabs.currentIndex = {"MR": self.IMAGE, "DR": self.POINTS, "DRDraft": self.POINTS,
                                  "CT": self.MASKS if filled else self.INSTANCES,
                                  "Axes": self.POINTS if filled else self.INSTANCES}.get(key, self.INSTANCES)
        window = None
        if modality == "CT":
            window = {"name": tr("Lung"), "width": 1500, "level": -600}
        self.apply_window(window, _automatic=True)
        if key == "DRDraft":
            self.hint(tr("Practice  ·  The right ankle center is missing. Click Review to add it."), True)
        elif key == "CT" and not filled:
            self.hint(tr("Practice  ·  Two boxes loaded. Select #01 and click Edit mask."))
        else:
            self.hint((tr("Example  ·  ") if filled else tr("Practice  ·  ")) + template_view(template)["name"])

    def open_demo(self, three, filled=False):
        if not self.confirm_switch():
            return
        with busy():
            volume = demo.chest() if three else demo.legs()
        self.switch_to(volume, "lung" if three else "leg", confirmed=True)
        if filled:
            folder = Path(__file__).resolve().parents[1] / "Resources" / "Examples"
            previous_dir = self.last_dir
            try:
                self.load_path(folder / ("CT.medanno.zip" if three else "DR.medanno.zip"))
            finally:
                self.last_dir = previous_dir
        if three:
            self.tabs.currentIndex = self.INSTANCES
            self.apply_window({"name":tr("Lung"), "width":1500, "level":-600}, _automatic=True)
            self.hint(tr("Practice  ·  Click 3D box and drag a rectangle around a bright spot."))
        else:
            self.tabs.currentIndex = self.POINTS
            self.apply_window(None, _automatic=True)
            self.hint(tr("Practice  ·  Click Fill missing and mark all six circle centers."))
        if filled:
            self.hint(tr("Example  ·  Click a box to switch instances and edit attributes or masks.") if three else
                      tr("Example  ·  Drag a point or clear one and run Review."))

    def active_template(self):
        return self.templates[self.template_index]

    def add_template(self, t):
        model.validate_template(t)
        if t not in self.templates:
            self.templates.append(copy.deepcopy(t))
        return self.templates.index(t)

    def refresh_template(self):
        labels = []
        for t in self.templates:
            title = template_view(t)["name"]
            if title in labels:
                title = f"{title} · {len(labels)+1}"
            labels.append(title)
        fill_combo(self.template_pick, labels, self.template_index)
        self.template_pick.toolTip = template_view(self.active_template())["name"]
        self.fill_classes()
        clear(self.window_layout)
        presets = template_view(self.active_template())["windows"]
        self.window_row.visible = bool(self.session and presets)
        # Long preset names otherwise clip on a narrow sidebar, especially in English.
        metrics = qt.QFontMetrics(self.frame.font)
        count = min(6, len(presets)) + int(len(presets) > 6)
        widest = max((metrics.horizontalAdvance(item["name"]) for item in presets[:6]), default=0)
        columns = count if count * (widest + 20) <= 315 else (4 if count > 6 else 3)
        for index, item in enumerate(presets[:6]):
            b = button(item["name"], lambda preset=item: self.apply_window(preset),
                       tip=tr("Apply {0} with width {1} and level {2}.", item['name'], item['width'], item['level']))
            b.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
            self.window_layout.addWidget(b, index // columns, index % columns)
        if len(presets) > 6:
            more = button(tr("More"), tip=tr("Show the other window presets in this template."))
            menu = qt.QMenu(more)
            menu.setToolTipsVisible(True)
            for preset in presets[6:]:
                action = menu.addAction(preset["name"])
                action.toolTip = tr("Set width to {0} and level to {1}.", preset['width'], preset['level'])
                action.connect("triggered()", protect(lambda p=preset: self.apply_window(p)))
            more.setMenu(menu)
            self.window_layout.addWidget(more, 6 // columns, 6 % columns)
        self.save_copy_action.setVisible(bool(self.session and self.session.volume.GetAttribute("MedAnnotator.HardenedCopy")))

    def template_selected(self, idx):
        if self.refreshing or idx < 0 or idx == self.template_index:
            return
        self.choose_template(self.templates[idx])

    @command
    def choose_template(self, template):
        require(not getattr(self.session, "dr_queue", None), tr("Use Batch to start a different task."))
        idx = self.add_template(template)
        s = self.session
        try:
            if s and s.template != template:
                self.flush_fields()
                populated = bool(s.items or s.case["curves"] or s.case["points"] or s.case["image_values"])
                self.cancel_tool()
                self.detach_editor()
                if populated:
                    if not s.adopt_compatible_template(template):
                        if not confirm(tr("Incompatible template"), tr("The new template cannot keep all classes, attributes or landmarks.\nSwitching will erase this image’s annotations. Cancel and save a draft to keep them."), tr("Clear and switch")):
                            return False
                        new = Session(s.volume, template)
                        self.set_active(new)
                        s.dispose()
                else:
                    s.set_template(template)
            self.preselected = True
            self.template_index = idx
            if self.session:
                self.refresh_all()
                if template["landmarks"]["points"]:
                    needs_image = self.session.point_fields() and self.session.pending_image_fields()
                    self.tabs.currentIndex = self.IMAGE if needs_image else self.POINTS
                elif self.tabs.currentIndex == self.POINTS:
                    self.tabs.currentIndex = self.INSTANCES
                self.hint(tr("Template selected  ·  ") + template_view(template)["name"])
            else:
                self.refresh_template()
            return True
        finally:
            with blocked(self.template_pick):
                self.template_pick.currentIndex = self.template_index

    def edit_template(self):
        from .template_editor import TemplateEditor
        editor = TemplateEditor(self.active_template())
        if editor.dialog.exec_():
            self.choose_template(editor.result)

    def import_template(self):
        p = qt.QFileDialog.getOpenFileName(slicer.util.mainWindow(), tr("Import template"), self.last_dir, tr("Template (*.json)"))
        if p:
            self.choose_template(model.read_template(p))
            self.last_dir = str(Path(p).parent)

    def export_template(self):
        t = self.active_template()
        p = self.save_path(tr("Export template"), t["id"], ".json")
        if p:
            bundle.write_template(p, t)
            self.hint(tr("Template saved  ·  ") + Path(p).name)

    @command
    def fit(self):
        if self.session:
            self.cancel_tool()
            views.show_volume(self.session.volume, layout=self.lm.layout)

    @command
    def single_view(self):
        if self.session:
            self.cancel_tool()
            views.show_volume(self.session.volume, layout=slicer.vtkMRMLLayoutNode.SlicerLayoutOneUpRedSliceView)

    @command
    def multi_view(self):
        if self.session:
            self.cancel_tool()
            views.show_volume(self.session.volume, layout=slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)

    def enable_inversion(self):
        display, old, applied = views.invert_grayscale(self.session.volume)
        observer = display.AddObserver("ModifiedEvent", self.on_display_change)
        self.inverted_display = display, old, applied, observer

    def on_display_change(self, display, event):
        current = self.inverted_display
        if current and current[0] == display and display.GetColorNodeID() != current[2]:
            self.restore_grayscale(restore=False)
            if self.session and not self.disposed and not self.closing:
                self.refresh_view_action()

    def restore_grayscale(self, restore=True):
        """Release the observer and undo only our own display override."""
        current, self.inverted_display = self.inverted_display, None
        if current:
            display, old, applied, observer = current
            display.RemoveObserver(observer)
            scene = display.GetScene()
            if restore and scene and display.GetColorNodeID() == applied and scene.GetNodeByID(old):
                display.SetAndObserveColorNodeID(old)

    def refresh_view_action(self):
        s, b = self.session, self.multi_button
        single = s.geometry.size[2] == 1
        current = self.inverted_display
        if current and (current[0] != s.volume.GetDisplayNode() or current[0].GetColorNodeID() != current[2]):
            self.restore_grayscale()
        b.setCheckable(single)
        b.checked = bool(single and self.inverted_display)
        b.text = tr("Invert") if single else tr("Quad")
        b.toolTip = ((tr("Click to restore the original grayscale with the current width and level.") if b.checked else
                      tr("Invert the grayscale display until you change images. Source pixels and annotations stay intact."))
                     if single else tr("Show three orthogonal slices and the 3D view."))

    @command
    def view_action(self):
        self.require_session()
        s = self.session
        if s.geometry.size[2] != 1:
            return self.multi_view()
        self.tools.pending = None
        try:
            if self.inverted_display:
                self.restore_grayscale()
                self.hint(tr("Grayscale restored. The current window is unchanged."))
            else:
                self.enable_inversion()
                self.hint(tr("Grayscale inverted. Click Invert again to restore it."))
        finally:
            self.refresh_view_action()

    @command
    def apply_window(self, item):
        self.require_session()
        self.tools.pending = None
        if item:
            views.window_level(self.session.volume, item["width"], item["level"])
            self.hint(tr("{0}  ·  Width {1:g}   Level {2:g}", item['name'], item['width'], item['level']))
        else:
            views.window_level(self.session.volume)
            self.hint(tr("Automatic window and level enabled"))

    @command
    def recall_window(self):
        if self.custom_window is None:
            self.adjust_window()
        else:
            self.apply_window(self.custom_window)

    @command
    def adjust_window(self):
        self.require_session()
        self.tools.pending = None
        v = self.session.volume
        display = v.GetDisplayNode()
        old = (display.GetWindow(), display.GetLevel())
        auto = bool(display.GetAutoWindowLevel())
        d, form = dialog(tr("Adjust window and level"), 330)
        w, l = spin(old[0], 0.001, 1e9, 3), spin(old[1], -1e9, 1e9, 3)
        w.objectName, l.objectName = "MedAnnotatorWidth", "MedAnnotatorLevel"
        w.toolTip = tr("Width sets the displayed intensity range. Use a value above zero.")
        l.toolTip = tr("Level sets the center of the displayed intensity range.")
        form.addLayout(row(label(tr("Width")), (w, 1)))
        form.addLayout(row(label(tr("Level")), (l, 1)))
        for control in (w, l):
            control.setKeyboardTracking(True)
            control.connect("valueChanged(double)", lambda *_: views.window_level(v, w.value, l.value))
        saved = self.custom_window
        if saved:
            def restore():
                with blocked(w), blocked(l):
                    w.value, l.value = saved["width"], saved["level"]
                views.window_level(v, w.value, l.value)
            form.addLayout(row(label(tr("Last  {0:g} / {1:g}", saved['width'], saved['level'])), None,
                               button(tr("Use last"), restore, tip=tr("Load the saved width and level for further adjustment."))))
        form.addWidget(label(tr("Recall with Custom for any image until Slicer closes."), wrap=True))
        form.addLayout(actions(d, tr("Apply and remember")))
        if d.exec_():
            item = {"name": tr("Custom"), "width": w.value, "level": l.value}
            self.apply_window(item)
            self.custom_window = item
            self.custom_button.toolTip = (tr("Recall width {0:g} and level {1:g}. Update in W/L. Resets when Slicer closes.", w.value, l.value))
        else:
            views.window_level(v, *old)
            if auto:
                views.window_level(v)

    def flush_fields(self):
        if not self.session or self.session.closed or self.refreshing:
            return
        self.global_fields.flush()
        if self.session.current and self.details.isEnabled():
            self.object_fields.flush()
            self.rename_instance()

    def visits(self):
        self.require_session()
        self.flush_fields()
        require(not self.tools.vertices, tr("Right-click to finish the path or press Esc to cancel it first"))
        self.cancel_tool()
        return self.session

    def show_issues(self, issues, title):
        d, form = dialog(title, 420)
        form.addWidget(label(tr("Missing items"), True))
        details = qt.QPlainTextEdit()
        details.readOnly = True
        details.plainText = "\n\n".join(issues)
        details.setFixedHeight(min(300, max(96, 40*len(issues))))
        form.addWidget(details)
        form.addWidget(label(tr("Save a draft now and finish after filling the missing items."), wrap=True))
        missing = self.point_omissions()
        form.addLayout(row(button(tr("Back"), d.reject, tip=tr("Close the review and continue editing.")), None,
                           button(tr("Save draft"), lambda: d.done(2), tip=tr("Save now and fill in missing information later.")),
                           button(tr("Place missing") if missing else tr("Go to item"), d.accept, PRIMARY,
                                  tr("Go to the first missing required point.") if missing else tr("Go to the first incomplete field or annotation."))))
        answer = d.exec_()
        if answer == 2:
            self.save_draft()
        elif answer and missing:
            self.go_missing(*missing[0][:2])
        elif answer:
            s = self.session
            if s.pending_image_fields():
                self.tabs.currentIndex = self.IMAGE
            else:
                self.tabs.currentIndex = self.INSTANCES
                for obj in s.items:
                    if any(model.caption(s.template, obj) in item for item in issues):
                        s.select(obj["id"])
                        break

    @command
    def quality(self):
        if not self.session:
            return False
        s = self.visits()
        with busy():
            issues = s.issues()
        if issues:
            self.show_issues(issues, tr("Missing landmarks") if self.point_omissions() else tr("There are incomplete items"))
            return False
        self.hint(tr("Review passed  ·  Required fields, landmarks and instance geometry checked"))
        return True

    def save_path(self, title, stem, suffix):
        initial = str(Path(self.last_dir or qt.QDir.homePath()) / (stem + suffix))
        p = qt.QFileDialog.getSaveFileName(slicer.util.mainWindow(), title, initial, f"{title} (*{suffix})")
        if not p:
            return None
        if not p.lower().endswith(suffix):
            if suffix == bundle.SUFFIX and p.lower().endswith(".zip"):
                p = p[:-4]
            p += suffix
            if Path(p).exists() and not confirm(title, tr("This file exists. Replace it?"), tr("Replace")):
                return None
        self.last_dir = str(Path(p).parent)
        return p

    def save_copy(self):
        self.require_session()
        s = self.session
        require(s.volume.GetAttribute("MedAnnotator.HardenedCopy"), tr("Save As is available only for corrected copies"))
        p = self.save_path(tr("Save corrected image"), "corrected-"+s.case["image"]["sha256"][:10], ".nrrd")
        if not p:
            return
        require(not Path(p).exists(), tr("Choose a new, unused file name for the copy"))
        with busy():
            require(slicer.util.exportNode(s.volume, p), tr("Could not save the image copy"))
        self.hint(tr("Copy saved. Keep it with the annotation bundle."))

    def save_draft(self):
        if not self.session:
            return
        self.visits()
        missing = self.point_omissions()
        if missing and not confirm(tr("Missing landmarks"), tr("These landmarks are missing\n") +
                         "\n".join(m[2] for m in missing) + tr("\n\nSave a draft and finish later."), tr("Save anyway"), tr("Return to points")):
            self.go_missing(*missing[0][:2])
            return
        self.write_result(False)

    def finish(self):
        if self.quality(_automatic=True):
            self.write_result(True)

    def write_result(self, complete):
        s = self.session
        if getattr(s, "dr_queue", None):
            from .dr_ui import write_entry
            work, index = s.dr_queue
            entry = work.rows[index]
            if entry.state == "complete" and not confirm(
                    tr("Already complete"), tr("Back up this completed result and replace it?"), tr("Back up and update")):
                return False
            with busy():
                self.activity_monitor.finish_pointer()
                self.activity_monitor.refresh()
                write_entry(s, complete)
            self.refresh_status()
            self.hint(entry.status_text() + "  ·  " + entry.result.name)
            return True
        stem = s.template["id"] + "-" + s.case["image"]["sha256"][:10] + ("-done" if complete else "-draft")
        path = self.save_path(tr("Export") if complete else tr("Save a draft"), stem, bundle.SUFFIX)
        if not path:
            return
        with busy():
            self.activity_monitor.finish_pointer()
            self.activity_monitor.refresh()
            s.save(path, complete)
        self.hint((tr("Completed  ·  ") if complete else tr("Draft saved  ·  ")) + Path(path).name)

    def load_result(self):
        self.require_session()
        p = qt.QFileDialog.getOpenFileName(slicer.util.mainWindow(), tr("Open annotation bundle"), self.last_dir,
                                           tr("Annotations (*.medanno.zip *.zip)"))
        if p:
            self.load_path(p)

    def load_path(self, path):
        require(not getattr(self.session, "dr_queue", None), tr("The batch loads saved annotations automatically."))
        self.flush_fields()
        old = self.session
        if old.dirty and not confirm(tr("Load annotations"), tr("Loading this bundle will replace unsaved changes to the current image."), tr("Replace")):
            return False
        self.cancel_tool()
        with busy():
            new = Session.load(old.volume, path)
            self.set_active(new)
            old.dispose()
        self.last_dir = str(Path(path).parent)
        missing = self.point_omissions()
        self.hint(tr("Annotations loaded") + (tr(". Some required points are missing.") if missing else ""), bool(missing))
        return True

    @staticmethod
    def manual_url(filename="reference.html", anchor=None):
        require(filename in ("quickstart.html", "reference.html", "format.html", "activity.html"), tr("Unknown help page"))
        module = Path(__file__).resolve().parents[1]
        help_dir = module / "Resources" / "Help"
        lang = "zh" if language() == "zh" else "en"
        if filename == "activity.html":
            anchor = lang
        else:
            help_dir = help_dir / lang
        paths = (help_dir / filename,)
        for path in paths:
            if path.is_file():
                url = qt.QUrl.fromLocalFile(str(path))
                if anchor:
                    url.setFragment(anchor)
                return url
        raise model.ValidationError(tr("Cannot find “{0}”. Extract the entire package and try again.", filename))

    def open_manual(self, filename="reference.html", anchor=None):
        url = self.manual_url(filename, anchor)
        require(qt.QDesktopServices.openUrl(url),
                tr("Could not open the browser. Open this file manually — ") + url.toLocalFile())

    def help(self):
        d, form = dialog(tr("MedAnnotator · Quick help"), 490)
        form.setSpacing(6)
        for heading, detail in (
            (tr("Choose an image"), tr("The list shows progress for this scene. Use Batch to open a radiograph folder or ZIP and resume from a results folder.")),
            (tr("W/L and Invert"), tr("Click for a point or drag to adjust W/L. The toolbar pauses annotation. Click Return to annotation to resume. Invert flips a single frame until you change images.")),
            (tr("Drawing and editing boxes"), tr("Draw in Instances. Click inside to select, or click again to cycle overlapping boxes. Drag inside to move or drag handles to resize.")),
            (tr("Slice controls"), tr("Center jumps to the box. Handles toggles editing while keeping the outlines. Follow moves other planes as you drag. Esc restores the previous state.")),
            (tr("Outlines and masks"), tr("Select an instance or start a new mask. Try Box threshold and refine with Paint or Erase. Stop the tool before changing instances.")),
            (tr("Landmarks"), tr("Fill missing skips placed and optional landmarks. Click to add path vertices and right-click to finish.")),
            (tr("Saving"), tr("Drafts can be incomplete. Export checks required fields. Keep the original image with the bundle. Save before clearing the scene or quitting.")),
            (tr("Slice shortcuts"), tr("B 2D box    V 3D box    J / K Next or previous    F Fit\nEsc Cancel    Alt+Z Undo    Alt+S Draft    Alt+Q Review"))):
            form.addWidget(label(heading, True))
            form.addWidget(label(detail, wrap=True))
        quick = button(tr("Quick start"), lambda: self.open_manual("quickstart.html"), PRIMARY,
                       tip=tr("See the steps, screenshots and examples for all six exercises."))
        quick.objectName = "MedAnnotatorQuickStart"
        manual = button(tr("Reference"), self.open_manual, tip=tr("Open the searchable, printable offline reference."))
        manual.objectName = "MedAnnotatorManual"
        parser = button(tr("File format"), lambda: self.open_manual("format.html"),
                        tip=tr("View the bundle format, example JSON and Python parsing code."))
        parser.objectName = "MedAnnotatorFormat"
        report = button(tr("Activity"), lambda: self.open_manual("activity.html"),
                        tip=tr("Review time, steps and voxel changes from local bundles and export CSV."))
        report.objectName = "MedAnnotatorActivity"
        form.addLayout(row(quick, manual, parser, report, None, button(tr("Got it"), d.accept)))
        form.addWidget(credit_label())
        d.exec_()
