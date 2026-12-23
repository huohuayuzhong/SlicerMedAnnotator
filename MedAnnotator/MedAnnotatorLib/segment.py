"""A single embedded native Segment Editor, constructed lazily."""
import qt
import slicer
from .activity_ui import command
from . import model
from .model import require, ValidationError
from .widgets import (PRIMARY, actions, busy, button, combo, confirm, dialog, fill_combo, label,
                      layout, line, row, spin)

from .i18n import tr, template_view


def _adapt_smoothing_flags(editor):
    """Bridge opaque QFlags in the embedded Qt 6 Smoothing effect only.

    Some PythonQt builds accept integer writes but return a non-numeric
    QFlags object. Slicer uses bitwise arithmetic on this property to keep
    the unit prefix and suffix while deriving the range from voxel spacing.
    Leave all spacing math and the global Segment Editor implementation intact.
    """
    effect = editor.effectByName("Smoothing")
    if not effect or not hasattr(effect, "self"):
        return
    widget = effect.self()
    spin = getattr(widget, "kernelSizeMMSpinBox", None)
    method = getattr(type(widget), "setWidgetMinMaxStepFromImageSpacing", None)
    if spin is None or method is None:
        return
    try:
        spin.unitAwareProperties & ~int(slicer.qMRMLSpinBox.Precision)
        return
    except TypeError:
        pass

    class NumericFlags:
        # Smoothing uses fresh length spin boxes. Of their default unit flags
        # only Prefix and Suffix remain after the native effect clears the rest.
        def __init__(self, control):
            object.__setattr__(self, "control", control)

        def __getattr__(self, key):
            if key == "unitAwareProperties":
                return int(slicer.qMRMLSpinBox.Prefix) | int(slicer.qMRMLSpinBox.Suffix)
            return getattr(self.control, key)

        def __setattr__(self, key, value):
            setattr(self.control, key, value)

    def update(instance, control, data):
        return method(instance, NumericFlags(control), data)

    from types import MethodType
    widget.setWidgetMinMaxStepFromImageSpacing = MethodType(update, widget)


def describe_effect_controls(editor):
    """Limit translated hints to the private Segment Editor embedded in this panel."""
    by_id = {
        "applyToAllVisibleSegmentsCheckBox": tr("Apply Scissors to every visible segment."),
        "SegmentEditorFillBetweenSlicesEffectPreview": tr("Calculate or update the preview from outlined slices."),
        "SegmentEditorFillBetweenSlicesEffectApply": tr("Apply the current interpolation preview."),
        "SegmentEditorFillBetweenSlicesEffectCancel": tr("Discard the preview and keep the existing mask."),
        "SegmentEditorSmoothingEffectApply": tr("Smooth mask boundaries with the selected method."),
        "SegmentEditorSmoothingEffectApplyToAllVisibleSegments": tr("Smooth all visible segments."),
        "SegmentEditorIslandsEffectApply": tr("Update the mask using the selected island operation."),
        "SegmentEditorThresholdEffectApply": tr("Apply the intensity range to the selected segment."),
        "SegmentEditorLogicalEffectApply": tr("Apply the selected logical operation.")
    }
    by_text = {
        "Free-form": tr("Drag to trace a freehand region."), "Circle": tr("Drag a circle."), "Rectangle": tr("Drag a rectangle."),
        "Erase inside": tr("Erase the mask inside the selection."), "Erase outside": tr("Erase the mask outside the selection."),
        "Fill inside": tr("Fill inside the selection."), "Fill outside": tr("Fill outside the selection."),
        "Centered": tr("Center the shape where you press the mouse."),
        "Unlimited": tr("Affect all slices along the slice normal."), "Symmetric": tr("Apply the specified depth on both sides of this slice."),
        "Positive": tr("Apply along the positive slice normal only."), "Negative": tr("Apply along the negative slice normal only."),
        "Show 3D": tr("Show or hide the 3D preview."), "Auto-update": tr("Update the preview when outlines change."),
        "Keep largest island": tr("Keep only the largest connected component."), "Remove small islands": tr("Remove islands smaller than the specified voxel count."),
        "Split islands to segments": tr("Separate connected components into individual segments."),
        "Keep selected island": tr("Keep only the island clicked on the slice."),
        "Remove selected island": tr("Remove the island clicked on the slice."), "Add selected island": tr("Add the clicked island to the current mask."),
        "Use for masking": tr("Use this range as the intensity mask for later edits.")
    }
    islands_apply = None
    for b in slicer.util.findChildren(editor):
        if b.inherits("QAbstractButton"):
            tip = by_id.get(b.objectName) or by_text.get(b.text.strip())
            if tip:
                b.toolTip = tip
            if b.objectName == "SegmentEditorIslandsEffectApply":
                islands_apply = b
    return islands_apply


class SegmentPanel:
    @staticmethod
    def effects_catalog():
        return (
            ("Paint", tr("Paint"), tr("Hold the left button and drag to add to the mask.")),
            ("Erase", tr("Erase"), tr("Drag with the left button to erase the current mask.")),
            ("Draw", tr("Draw"), tr("Click along the contour and close it to fill the interior.")),
            ("Scissors", tr("Scissors"), tr("Draw a shape to trim or fill the mask.")),
            ("Level tracing", tr("Trace"), tr("Follow the intensity boundary near the pointer.")),
            ("Fill between slices", tr("Interpolate"), tr("Fill the slices between outlined sections.")),
            ("Smoothing", tr("Smooth"), tr("Reduce jagged edges in the mask.")),
            ("Islands", tr("Islands"), tr("Keep, remove or split connected regions.")),
            ("Threshold", tr("Threshold"), tr("Select voxels by intensity across the image.")))

    def make_segment(self, page):
        self.editor = None
        self.editor_node = None
        self.islands_apply = self.effect_observer = None
        self.bound_session = None
        self.effect_name = ""
        self.seed_settings = None
        pane = layout(page, margin=6, spacing=6)
        self.seg_pick = combo(self.seg_selection)
        pane.addLayout(row(label(tr("Current instance")), (self.seg_pick, 1),
                           button(tr("New"), self.add_mask_dialog, tip=tr("Choose a class for a new mask."))))
        self.layer_bar = qt.QWidget()
        bar = layout(self.layer_bar, horizontal=True)
        bar.addWidget(label(tr("Show masks")))
        self.layers = combo(self.change_layer)
        self.layers.toolTip = tr("Filter the display without changing saved masks. A filter change stops the active tool.")
        bar.addWidget(self.layers, 1)
        pane.addWidget(self.layer_bar)
        self.seg_prompt = label("", wrap=True)
        pane.addWidget(self.seg_prompt)
        self.seg_body = qt.QWidget()
        body = layout(self.seg_body, spacing=6)
        self.roi_threshold_button = button(tr("Box threshold"), self.threshold_dialog, PRIMARY,
                                            tr("Threshold only the current box. Optionally keep the largest component."))
        self.fit_from_seg = button(tr("Fit box to mask"), self.from_mask, tip=tr("Create or replace the box with the bounds of this mask."))
        body.addLayout(row((self.roi_threshold_button, 1), (self.fit_from_seg, 1),
                           button(tr("Center"), self.locate, tip=tr("Center on this instance, using its box if available."))))
        slider = qt.QSlider(qt.Qt.Horizontal)
        slider.setRange(5, 100)
        slider.value = 44
        slider.toolTip = tr("Adjust mask opacity.")
        slider.connect("valueChanged(int)", self.opacity_changed)
        self.opacity_slider = slider
        slider.connect("sliderReleased()", self.activity_monitor.control)
        self.measure_button = button(tr("Volume"), self.measure_mask, tip=tr("Measure the volume of the current mask."))
        self.surface_button = button(tr("3D preview"), self.toggle_surface, checkable=True,
                                     tip=tr("Compute a surface on demand. Editing stops the preview to save memory."))
        body.addLayout(row(label(tr("Opacity")), (slider, 1), self.measure_button, self.surface_button))
        body.addWidget(line())
        grid = qt.QGridLayout()
        grid.setSpacing(4)
        self.effects = {}
        for i, (name, caption, tip) in enumerate(self.effects_catalog()):
            b = button(caption, lambda key=name: self.toggle_effect(key), tip=tip, checkable=True)
            grid.addWidget(b, i//3, i % 3)
            self.effects[name] = b
        body.addLayout(grid)
        self.seg_undo = button(tr("Undo mask"), lambda: self.history_seg(False), tip=tr("Undo the last mask edit."))
        self.seg_redo = button(tr("Redo"), lambda: self.history_seg(True), tip=tr("Restore the last undone mask edit."))
        self.effect_off = button(tr("Stop tool"), self.end_effect, tip=tr("Exit the active tool and keep applied edits."))
        body.addLayout(row((self.seg_undo, 1), self.seg_redo, self.effect_off))
        self.brush_panel = qt.QWidget()
        brush_layout = layout(self.brush_panel, spacing=5)
        self.diameter = spin(5, 0.05, 200, 2, " mm")
        self.diameter.connect("valueChanged(double)", self.brush_changed)
        self.last_diameter = self.diameter.value
        self.diameter.connect("editingFinished()", self.record_diameter)
        self.sphere = qt.QCheckBox(tr("3D sphere"))
        self.sphere.toolTip = tr("Paint adjacent slices with a spherical brush. Turn off to edit only this slice.")
        self.sphere.connect("clicked()", self.brush_changed)
        self.sphere.connect("clicked()", self.activity_monitor.control)
        brush_layout.addLayout(row(label(tr("Brush diameter")), (self.diameter, 1), self.sphere))
        brush_layout.addLayout(row(*(button(f"{n} mm", lambda size=n: self.set_diameter(size),
                                              tip=tr("Set brush diameter to {0} mm.", n))
                                      for n in (1, 3, 5, 10, 20))))
        self.brush_panel.hide()
        body.addWidget(self.brush_panel)
        self.native_block = qt.QScrollArea()
        self.native_block.setWidgetResizable(True)
        self.native_block.setFrameShape(qt.QFrame.NoFrame)
        self.native_block.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Preferred)
        self.native_block.setMinimumHeight(120)
        self.native_block.setMaximumHeight(300)
        native = qt.QWidget()
        self.native_layout = layout(native)
        self.native_block.setWidget(native)
        self.native_block.hide()
        body.addWidget(self.native_block)
        body.addWidget(label(tr("Paint edits the current instance only. Masks can overlap. Interpolate fills gaps between outlined slices."), wrap=True))
        pane.addWidget(self.seg_body)
        pane.addStretch(1)

    def in_editor(self):
        return bool(self.effect_name)

    @command
    def add_mask_dialog(self):
        self.require_session()
        d, form = dialog(tr("New mask instance"), 300)
        pick = combo()
        fill_combo(pick, [c["name"] for c in template_view(self.session.template)["classes"]], self.new_class.currentIndex)
        form.addLayout(row(label(tr("Class")), (pick, 1)))
        form.addLayout(actions(d, tr("Start painting")))
        if d.exec_():
            self.new_class.currentIndex = pick.currentIndex
            self.new_mask()

    def seg_selection(self, index):
        s = self.session
        if s and 0 <= index < len(s.items) and s.items[index]["id"] != s.selected:
            self.tools.cancel()
            self.stop_effect()
            s.select(s.items[index]["id"])

    def change_layer(self, index):
        s = self.session
        if not s or self.refreshing or not 0 <= index < len(self.layer_ids):
            return
        self.stop_effect()
        self.tools.cancel()
        s.layer_mode = self.layer_ids[index]
        if s.layer_mode.startswith("class:") and (not s.current or not s.show_layer(s.selected)):
            candidate = next((item["id"] for item in s.items
                              if item["id"] not in s.hidden and s.show_layer(item["id"])), None)
            if candidate:
                s.select(candidate)
        s.refresh_visibility()
        self.refresh_seg()

    def refresh_seg(self):
        s = self.session
        editable = bool(s and s.current and s.selected not in s.hidden and s.selected not in s.locked)
        choices = [model.caption(s.template, obj) for obj in s.items] if s else []
        index = s.items.index(s.current) if s and s.current else 0
        fill_combo(self.seg_pick, choices or [tr("No instances")], index)
        self.layer_bar.visible = bool(s and (len(s.items) > 1 or s.layer_mode != "all"))
        if s:
            present = {item["class_id"] for item in s.items}
            classes = [c for c in template_view(s.template)["classes"] if c["id"] in present]
            self.layer_ids = ["all", "selected", "none"] + ["class:" + c["id"] for c in classes]
            if s.layer_mode not in self.layer_ids:
                s.layer_mode = "all"
                s.refresh_visibility()
            options = [tr("All masks"), tr("Selected only"), tr("Hide masks")]
            options.extend(tr("Class · {0}", c["name"]) for c in classes)
            fill_combo(self.layers, options, self.layer_ids.index(s.layer_mode))
            editable = editable and s.show_layer(s.selected)
        self.seg_body.setEnabled(editable)
        self.seg_pick.setEnabled(bool(choices))
        if editable:
            self.seg_prompt.text = tr("Select a tool and edit directly on a slice.")
        else:
            self.seg_prompt.text = tr("Show and unlock this instance first.") if choices else tr("Create a mask here or draw a box on the Instances tab first.")
        self.roi_threshold_button.setEnabled(editable and bool(s.current["box"]))
        self.effects["Fill between slices"].setEnabled(bool(s and s.geometry.size[2] > 1))
        single = bool(s and s.geometry.size[2] == 1)
        self.measure_button.text = tr("Area") if single else tr("Volume")
        self.measure_button.toolTip = tr("Measure the area of the current mask.") if single else tr("Measure the volume of the current mask.")
        self.surface_button.visible = not single
        self.surface_button.checked = bool(s and s.segmentation and
             s.segmentation.GetSegmentation().ContainsRepresentation("Closed surface"))
        self.reflect_tools()
        if s and s.segmentation and s.segmentation.GetScene():
            self.opacity_changed(self.opacity_slider.value)

    def opacity_changed(self, value):
        s = self.session
        if s and s.segmentation and s.segmentation.GetDisplayNode():
            s.segmentation.GetDisplayNode().SetOpacity2DFill(1-value/100.0)

    def reflect_tools(self):
        for name, b in self.effects.items():
            b.checked = self.effect_name == name
        self.effect_off.enabled = bool(self.effect_name)
        self.seg_undo.enabled = self.seg_redo.enabled = bool(self.editor and self.session is self.bound_session)
        brush = self.effect_name in ("Paint", "Erase")
        self.brush_panel.visible = brush
        self.native_block.visible = bool(self.effect_name) and not brush
        self.sphere.enabled = bool(self.session and self.session.geometry.size[2] > 1)
        if not self.sphere.enabled:
            self.sphere.checked = False

    def set_diameter(self, size):
        self.diameter.setValue(size)
        self.record_diameter()

    def record_diameter(self):
        if self.diameter.value != self.last_diameter:
            self.last_diameter = self.diameter.value
            self.activity_monitor.control()

    def brush_changed(self, *_):
        if self.editor and self.effect_name in ("Paint", "Erase"):
            effect = self.editor.activeEffect()
            if not effect:
                return
            effect.setCommonParameter("BrushDiameterIsRelative", "0")
            effect.setCommonParameter("BrushAbsoluteDiameter", str(self.diameter.value))
            effect.setCommonParameter("BrushSphere", "1" if self.sphere.checked else "0")
            effect.setParameter("EraseAllSegments", "0")

    def bind_editor(self):
        s = self.session
        require(s and s.current, tr("Select an instance first"))
        s.writable(s.selected)
        require(s.show_layer(s.selected), tr("Choose a visible mask to edit."))
        self.stop_surface()
        if self.bound_session is not s:
            self.detach_editor()
        existing = s.selected in s._seg_ids
        if self.editor and not existing:
            # Native undo snapshots contain the segment list as well as the voxel data.
            self.detach_editor()
        seg = s.ensure_segment(s.selected)
        self.opacity_changed(self.opacity_slider.value)
        if not self.editor:
            import qSlicerSegmentationsModuleWidgetsPythonQt as widgets
            editor = self.editor = widgets.qMRMLSegmentEditorWidget()
            self.editor_node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentEditorNode", tr("MedAnnotator editor"))
            self.editor_node.SetSaveWithScene(False)
            self.editor_node.SetOverwriteMode(slicer.vtkMRMLSegmentEditorNode.OverwriteNone)
            editor.setMaximumNumberOfUndoStates(5)
            editor.setUndoEnabled(True)
            editor.setAutoShowSourceVolumeNode(False)
            editor.setMRMLSegmentEditorNode(self.editor_node)
            editor.setMRMLScene(slicer.mrmlScene)
            _adapt_smoothing_flags(editor)
            editor.setSegmentationNodeSelectorVisible(False)
            editor.setSourceVolumeNodeSelectorVisible(False)
            editor.setAddRemoveSegmentButtonsVisible(False)
            editor.setMaskingSectionVisible(False)
            editor.setShow3DButtonVisible(False)
            editor.setSpecifyGeometryButtonVisible(False)
            editor.setSwitchToSegmentationsButtonVisible(False)
            editor.setSegmentationNode(seg)
            editor.setSourceVolumeNode(s.volume)
            for child in editor.children():
                if child.objectName in ("EffectsGroupBox", "UndoRedoGroupBox", "SegmentsTableResizableFrame"):
                    child.hide()
            self.islands_apply = describe_effect_controls(editor)
            # Islands clears the Apply hint when the selected operation changes.
            self.effect_observer = self.editor_node.AddObserver(
                self.editor_node.EffectParameterModified, self.refresh_effect_hint, -1.0)
            self.native_layout.addWidget(editor)
            self.bound_session = s
        self.editor.setCurrentSegmentID(s.selected)
        self.editor_node.SetOverwriteMode(slicer.vtkMRMLSegmentEditorNode.OverwriteNone)
        require(self.editor.currentSegmentID() == s.selected, tr("Could not select the target segment"))
        self.reflect_tools()
        return self.editor

    def refresh_effect_hint(self, *_):
        if self.effect_name == "Islands" and self.islands_apply:
            self.islands_apply.toolTip = (tr("Update the mask using the selected island operation.") if self.islands_apply.enabled
                                          else tr("Click the connected region on a slice."))

    @command
    def toggle_effect(self, name):
        if self.effect_name == name:
            self.stop_effect()
        else:
            self.activate_effect(name)

    def activate_effect(self, name):
        self.tools.cancel()
        self.tools.leave_native_window()
        self.stop_effect()
        try:
            editor = self.bind_editor()
            require(editor.effectByName(name), tr("This tool is unavailable in your Slicer installation"))
            editor.setupViewObservations()
            self.session.editing = False
            self.session.refresh_visibility()
            editor.setActiveEffectByName(name)
            require(editor.activeEffect(), tr("Could not start the segmentation tool"))
            self.effect_name = name
            self.refresh_effect_hint()
            self.brush_changed()
            self.hint(tr("Tool  ·  ") + self.effects[name].text + tr("    Esc to stop"))
        except Exception:
            self.stop_effect()
            raise
        finally:
            self.reflect_tools()

    @command
    def end_effect(self):
        self.stop_effect()

    def stop_effect(self):
        was_active = bool(self.effect_name)
        self.effect_name = ""
        if self.editor:
            self.editor.setActiveEffect(None)
            self.editor.removeViewObservations()
        if self.session and not self.session.closed and not slicer.mrmlScene.IsClosing():
            self.session.flush_masks()
            self.session.editing = self.entered and not self.tools.native_window()
            self.session.refresh_visibility()
        self.reflect_tools()
        if was_active:
            self.hint(tr("Tool stopped"))

    def detach_editor(self):
        if not self.editor:
            return
        if self.editor_node and self.effect_observer is not None:
            self.editor_node.RemoveObserver(self.effect_observer)
        self.islands_apply = self.effect_observer = None
        self.stop_effect()
        self.editor.setSegmentationNode(None)
        self.editor.setMRMLSegmentEditorNode(None)
        self.editor.setMRMLScene(None)
        self.native_layout.removeWidget(self.editor)
        self.editor.hide()
        self.editor.deleteLater()
        if self.editor_node and self.editor_node.GetScene() and not slicer.mrmlScene.IsClosing():
            slicer.mrmlScene.RemoveNode(self.editor_node)
        self.editor_node = self.editor = self.bound_session = None
        self.reflect_tools()

    @command
    def history_seg(self, redo):
        if self.editor:
            self.stop_effect()
            self.session.flush_masks()
            if redo:
                self.editor.redo()
            else:
                self.editor.undo()
            self.session.flush_masks(force=True, step="redo" if redo else "undo")
            self.session.refresh_visibility()

    @command
    def measure_mask(self):
        s = self.session
        crop = s.mask(s.selected)
        require(crop is not None, tr("This instance has no mask yet"))
        count = int(crop[1].sum())
        dx, dy, dz = s.geometry.spacing
        if s.geometry.size[2] == 1:
            self.hint(tr("{0:,} pixels  ·  Area {1:.2f} mm²", count, count*dx*dy))
        else:
            self.hint(tr("{0:,} voxels  ·  Volume {1:.3f} mL", count, count*dx*dy*dz/1000))

    def stop_surface(self):
        s = self.session
        if s and s.segmentation and s.segmentation.GetScene() and not slicer.mrmlScene.IsClosing():
            if s.segmentation.GetSegmentation().ContainsRepresentation("Closed surface"):
                with s.quiet():
                    s.segmentation.RemoveClosedSurfaceRepresentation()
        self.surface_button.checked = False

    @command
    def toggle_surface(self):
        s = self.session
        if not self.surface_button.checked:
            self.stop_surface()
            self.hint(tr("3D preview off"))
            return
        self.stop_effect()
        try:
            require(s and s.current and s.mask(s.selected) is not None, tr("Draw a mask for this instance first"))
            if self.lm.layout == slicer.vtkMRMLLayoutNode.SlicerLayoutOneUpRedSliceView:
                self.multi_view()
            with busy(), s.quiet():
                require(s.segmentation.CreateClosedSurfaceRepresentation(), tr("Could not compute a surface from this mask"))
                s.segmentation.GetDisplayNode().SetVisibility3D(True)
                slicer.util.resetThreeDViews()
            self.hint(tr("Surface visible. Editing will close the preview."))
        except Exception:
            self.stop_surface()
            raise

    @command
    def from_mask(self):
        self.stop_effect()
        s = self.session
        if s.current["box"] and not confirm(tr("Fit box to mask"), tr("Replace the current box with the bounds of the mask?"), tr("Replace")):
            return
        s.box_from_mask(s.selected)
        self.hint(tr("Box fitted to the current mask"))

    def start_seed(self, low, high):
        require(low <= high, tr("The lower threshold cannot exceed the upper threshold"))
        self.stop_effect()
        self.seed_settings = (self.session.selected, low, high)
        self.tools.start("seed")
        self.hint(tr("Click a seed in the box  ·  Intensity {0:g} to {1:g}. Right-click to cancel.", low, high))

    def commit_seed(self, pos):
        sid, low, high = self.seed_settings
        require(self.session.selected == sid, tr("Instance changed. Choose the thresholds again."))
        try:
            self.apply_threshold(low, high, False, pos)
        except ValidationError as exc:
            self.hint(str(exc), True)
            return
        self.tools.cancel()

    def apply_threshold(self, low, high, largest, seed=None):
        s = self.session
        self.stop_effect()
        def save_state():
            self.bind_editor().saveStateForUndo()
        with busy():
            count = s.threshold(s.selected, low, high, largest, seed, save_state)
        self.hint(tr("Wrote {0:,} voxels. Use Undo mask to revert.", count))
        self.reflect_tools()

    @command
    def threshold_dialog(self):
        self.tools.cancel()
        s = self.session
        require(s and s.current and s.current["box"], tr("Create a box first"))
        self.stop_effect()
        from .geometry import slices_for
        import numpy as np
        b = s.current["box"]
        lo = b["min_ijk"]
        size = [v-u for u, v in zip(lo, b["max_ijk_exclusive"])]
        data = slicer.util.arrayFromVolume(s.volume)[slices_for(lo, size)]
        small = data[::max(1, size[2]//32), ::max(1, size[1]//128), ::max(1, size[0]//128)]
        minimum, maximum = float(np.nanmin(data)), float(np.nanmax(data))
        d, form = dialog(tr("Threshold inside a box"))
        form.addWidget(label(tr("This replaces the entire mask of the current instance with the result inside its box. Other instances stay unchanged."), wrap=True))
        form.addWidget(label(tr("Intensity in box  {0:g} – {1:g}", minimum, maximum)))
        low = spin(float(np.nanpercentile(small, 70)), -1e9, 1e9, 2)
        high = spin(maximum, -1e9, 1e9, 2)
        form.addLayout(row(label(tr("Lower")), (low, 1), label(tr("Upper")), (high, 1)))
        largest = qt.QCheckBox(tr("Keep largest connected region"))
        largest.toolTip = tr("Discard other connected regions after thresholding.")
        largest.checked = True
        form.addWidget(largest)
        estimate = label()
        form.addWidget(estimate)
        form.addWidget(label(tr("For similar regions, place a seed to keep only the connected region containing that point."), wrap=True))
        def update(*_):
            pct = 100*float(np.mean((small >= low.value) & (small <= high.value)))
            estimate.text = tr("Estimated {0:.1f}% of box voxels before filtering connected regions", pct)
        for c in (low, high):
            c.connect("valueChanged(double)", update)
        update()
        def commit():
            self.apply_threshold(low.value, high.value, largest.checked)
            d.accept()
        def seed():
            self.start_seed(low.value, high.value)
            d.accept()
        form.addLayout(row(button(tr("Cancel"), d.reject), None, button(tr("Pick seed"), seed, tip=tr("Click inside the target to keep only its connected region.")),
                           button(tr("Apply now"), commit, PRIMARY, tr("Create a mask within the box using these thresholds."))))
        d.exec_()
