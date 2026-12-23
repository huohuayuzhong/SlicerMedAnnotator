"""Instance list, properties, and voxel-precise ROI editing."""
import qt

from .activity_ui import command
from . import model, masks, views
from .model import require
from .widgets import (DANGER, Fields, actions, blocked, button, combo, confirm, dialog,
                      label, layout, line, list_widget, protect, row, spin, swatch)

from .i18n import tr, template_view


class InstancePanel:
    def make_instances(self, page):
        pane = layout(page, margin=6)
        self.new_class = combo()
        self.depth = spin(20, 0.1, 1000, 1, " mm")
        self.depth.toolTip = tr("Initial depth of a 3D box along the slice normal. You can adjust it later.")
        self.depth_title = label(tr("Depth"))
        self.long_class_names = False
        self.create_row = row(label(tr("New")), (self.new_class, 1), self.depth_title, self.depth)
        pane.addLayout(self.create_row)
        self.draw2 = button(tr("2D box"), lambda: self.draw(False), tip=tr("Drag a single-slice box  [B]"), checkable=True)
        self.draw3 = button(tr("3D box"), lambda: self.draw(True), tip=tr("Drag a 3D box on a slice  [V]"), checkable=True)
        self.new_mask_button = button(tr("New mask"), self.new_mask, tip=tr("Create a segmentation instance without a box"))
        self.draw_row = row((self.draw2, 1), (self.draw3, 1), (self.new_mask_button, 1))
        pane.addLayout(self.draw_row)
        self.instance_tree = list_widget([tr("Instances"), tr("Labels"), tr("Fields")], 136)
        self.instance_tree.connect("itemSelectionChanged()", protect(self.pick_row))
        self.instance_tree.connect("itemDoubleClicked(QTreeWidgetItem*,int)", protect(lambda *_: self.locate()))
        self.instance_tree.toolTip = tr("Click to select, double-click to center. Click inside a box to select it and drag a selected box to move it.")
        pane.addWidget(self.instance_tree)
        self.instance_actions = qt.QWidget()
        controls = layout(self.instance_actions, horizontal=True, spacing=4)
        self.visibility = button(tr("Hide"), self.toggle_hidden, tip=tr("Hide the current instance and its annotations."))
        self.lock_button = button(tr("Lock"), self.toggle_lock, tip=tr("Protect the current instance from accidental edits."))
        self.delete_button = button(tr("Delete"), self.delete_selected, DANGER, tr("Delete the current instance and its annotations after confirmation."))
        for b in (button(tr("Center"), self.locate, tip=tr("Center the slices on the current instance. You can also double-click its row.")),
                  self.visibility, self.lock_button, self.delete_button):
            controls.addWidget(b)
        pane.addWidget(self.instance_actions)
        self.details = qt.QWidget()
        edit = layout(self.details, spacing=6)
        edit.addWidget(line())
        self.current_title = label(tr("Current"), bold=True)
        self.class_pick = combo(self.change_class)
        self.instance_name = qt.QLineEdit()
        self.instance_name.maxLength = 80
        self.instance_name.placeholderText = tr("Custom name")
        self.instance_name.connect("editingFinished()", protect(self.rename_instance))
        self.class_row = row(self.current_title, (self.class_pick, 1), (self.instance_name, 1))
        edit.addLayout(self.class_row)
        self.roi_info = label("", wrap=True)
        self.roi_more = button(tr("Edit box"), self.adjust_box, tip=tr("Adjust box bounds by voxel number, redraw or remove the box."))
        self.roi_new = button(tr("Add box"), self.attach_box, tip=tr("Draw a box for this instance and keep its mask."))
        self.go_seg = button(tr("Edit mask"), self.edit_mask, tip=tr("Open the Mask tab to edit this instance."))
        edit.addLayout(row((self.roi_info, 1), self.roi_more, self.roi_new, self.go_seg))
        self.object_fields = Fields()
        edit.addWidget(self.object_fields)
        pane.addWidget(self.details)
        self.show_box_tag = qt.QCheckBox(tr("Show numbered buttons outside boxes"))
        self.show_box_tag.checked = True
        self.show_box_tag.toolTip = tr("Show box IDs and center buttons when Handles is on in the lower right.")
        self.show_box_tag.connect("toggled(bool)", self.tools.box_tags.schedule)
        pane.addWidget(self.show_box_tag)
        self.empty_message = label(tr("Choose a class and drag with the left button, or create a mask directly."), wrap=True)
        pane.addWidget(self.empty_message)
        pane.addStretch(1)
        self.redraw_id = None

    def fill_classes(self):
        choices = template_view(self.active_template())["classes"]
        # Put thickness next to the drawing buttons if it would crowd a long label.
        metrics = qt.QFontMetrics(self.frame.font)
        long_names = any(metrics.horizontalAdvance(c["name"]) > 100 for c in choices)
        if long_names != self.long_class_names:
            previous, target = (self.create_row, self.draw_row) if long_names else (self.draw_row, self.create_row)
            for control in (self.depth_title, self.depth):
                previous.removeWidget(control)
                target.addWidget(control)
            target.removeWidget(self.new_mask_button)
            previous.addWidget(self.new_mask_button, 0 if long_names else 1)
            self.class_row.setStretch(1, 3 if long_names else 1)
            self.long_class_names = long_names
        for c in (self.new_class, self.class_pick):
            with blocked(c):
                c.clear()
                for item in choices:
                    c.addItem(swatch(item["color"]), item["name"])
                    c.setItemData(c.count-1, item["name"], qt.Qt.ToolTipRole)

    def pending_class(self):
        return self.session.template["classes"][max(0, self.new_class.currentIndex)]["id"]

    def depth_mm(self):
        return self.depth.value

    @command
    def draw(self, three, existing=False):
        self.require_session()
        s = self.session
        require(not three or s.geometry.size[2] > 1, tr("Use a 2D box for single-frame images"))
        if existing:
            require(s.selected, tr("Select an instance first"))
            s.writable(s.selected)
        self.tabs.currentIndex = self.INSTANCES
        mode = "box3" if three else "box2"
        if self.tools.mode == mode and not existing:
            self.tools.cancel()
            return
        self.tools.start(mode)
        self.redraw_id = s.selected if existing else None
        action = tr("Redraw box") if existing else tr("3D box") if three else tr("2D box")
        self.hint(action + tr("  ·  Drag with the left button. Right-click to cancel."))

    def commit_box(self, box):
        s = self.session
        if self.redraw_id:
            s.set_box(self.redraw_id, box)
            self.redraw_id = None
        else:
            s.add_instance(self.pending_class(), box)
        self.hint(self.box_hint())

    def box_hint(self):
        if not self.tools.mpr.show_handles:
            return tr("Handles are hidden. Turn on Handles in a slice view to drag boxes.")
        if self.tools.mpr.follow and self.session and self.session.geometry.size[2] > 1:
            return tr("Follow is on. Other planes track the pointer as you move or resize a box.")
        return tr("Drag inside to move, drag an edge or corner to resize, or click Center.")

    def attach_box(self):
        self.draw(self.session.geometry.size[2] != 1, existing=True)

    @command
    def edit_mask(self):
        self.require_session()
        self.session.writable(self.session.selected)
        if not self.session.show_layer(self.session.selected):
            self.session.layer_mode = "selected"
            self.session.refresh_visibility()
            self.refresh_seg()
        self.tabs.currentIndex = self.MASKS

    @command
    def new_mask(self):
        self.require_session()
        self.tools.cancel()
        self.stop_effect()
        self.session.add_instance(self.pending_class())
        self.tabs.currentIndex = self.MASKS
        self.activate_effect("Paint")

    def refresh_list(self):
        s = self.session
        tree = self.instance_tree
        with blocked(tree):
            tree.clear()
            if not s:
                return
            tree.setFixedHeight(min(142, max(64, 35 + 27*len(s.items))))
            for obj in s.items:
                sid, box = obj["id"], obj["box"]
                shape = ("2D" if box["slice_axis"] is not None else "3D") if box else ""
                content = [word for word in (shape, tr("Mask") if masks.has_voxels(s.segmentation, sid) else "",
                                              tr("Pts") if obj["points"] else "") if word]
                req = [f for f in model.applicable_fields(s.template, obj["class_id"]) if f.get("required")]
                done = sum(f["id"] in obj["values"] for f in req)
                status = f"{done}/{len(req)}" if req else str(len(obj["values"]))+tr(" fields")
                title = model.caption(s.template, obj)
                if sid in s.locked:
                    status = tr("Locked")
                if sid in s.hidden:
                    status = tr("Hidden")
                c = model.class_info(template_view(s.template), obj["class_id"])
                item = qt.QTreeWidgetItem([title, " · ".join(content) or tr("Pending"), status])
                item.setIcon(0, swatch(c["color"]))
                item.setToolTip(0, title + "  ·  " + c["name"])
                if done < len(req):
                    item.setForeground(2, qt.QBrush(qt.QColor("#c66c26")))
                tree.addTopLevelItem(item)
                if sid == s.selected:
                    tree.setCurrentItem(item)
                    tree.scrollToItem(item)

    def refresh_instances(self):
        self.tools.box_tags.schedule()
        self.refresh_list()
        s = self.session
        obj = s.current if s else None
        single = bool(s and s.geometry.size[2] == 1)
        for control in (self.draw3, self.depth, self.depth_title):
            control.setVisible(not single)
        self.instance_actions.visible = bool(obj)
        self.details.visible = bool(obj)
        self.show_box_tag.visible = bool(obj and obj["box"])
        self.empty_message.visible = not obj
        if not obj:
            self.object_fields.build(None)
            return
        sid = s.selected
        editable = sid not in s.locked and sid not in s.hidden
        self.details.setEnabled(editable)
        self.delete_button.setEnabled(editable)
        self.visibility.text = tr("Show") if sid in s.hidden else tr("Hide")
        self.lock_button.text = tr("Unlock") if sid in s.locked else tr("Lock")
        self.visibility.toolTip = tr("Show this instance and its annotations again.") if sid in s.hidden else tr("Hide the current instance and its annotations.")
        self.lock_button.toolTip = tr("Allow edits to this instance.") if sid in s.locked else tr("Protect the current instance from accidental edits.")
        self.current_title.text = f"#{obj['number']:02d}"
        index = [c["id"] for c in s.template["classes"]].index(obj["class_id"])
        with blocked(self.class_pick):
            self.class_pick.currentIndex = index
        with blocked(self.instance_name):
            self.instance_name.text = obj["name"]
        b = obj["box"]
        self.roi_more.visible = bool(b)
        self.roi_new.visible = not b
        if b:
            counts = [v-u for u, v in zip(b["min_ijk"], b["max_ijk_exclusive"])]
            lengths = [v*step for v, step in zip(counts, s.geometry.spacing)]
            dims = " × ".join(f"{length:.1f}" for i, length in enumerate(lengths) if i != b["slice_axis"])
            self.roi_info.text = f"{dims} mm"
            self.roi_info.toolTip = " × ".join(str(n) for n in counts) + tr(" voxels")
        else:
            self.roi_info.text = tr("No box")
        self.object_fields.build(s, sid)

    def pick_row(self):
        s, tree = self.session, self.instance_tree
        if s and tree.currentItem():
            idx = tree.indexOfTopLevelItem(tree.currentItem())
            if 0 <= idx < len(s.items) and s.items[idx]["id"] != s.selected:
                self.tools.cancel()
                s.select(s.items[idx]["id"])

    @command
    def next_instance(self, direction):
        s = self.session
        if not s or not s.items:
            return
        self.flush_fields()
        self.tools.cancel()
        i = s.items.index(s.current) if s.current else 0
        s.select(s.items[(i+direction) % len(s.items)]["id"])
        self.locate()

    @command
    def toggle_hidden(self):
        s = self.session
        self.tools.cancel()
        s.hidden.symmetric_difference_update({s.selected})
        s.refresh_visibility()
        self.refresh_instances()
        self.refresh_seg()

    @command
    def toggle_lock(self):
        s = self.session
        self.tools.cancel()
        s.locked.symmetric_difference_update({s.selected})
        s.refresh_visibility()
        self.refresh_instances()
        self.refresh_seg()

    @command
    def locate(self):
        s = self.session
        obj = s.current
        if not obj:
            return
        if s.selected in s.hidden:
            self.toggle_hidden()
        if obj["box"]:
            b = obj["box"]
            point = [(a+c-1)/2 for a, c in zip(b["min_ijk"], b["max_ijk_exclusive"])]
        elif obj["points"]:
            point = next(iter(obj["points"].values()))
        else:
            crop = s.mask(s.selected)
            require(crop is not None, tr("This instance has no spatial annotations yet"))
            point = [a+(n-1)/2 for a, n in zip(crop[0], crop[1].shape[::-1])]
        views.jump(s.geometry, point, centered=bool(obj["box"]))

    @command
    def delete_selected(self):
        s = self.session
        if not s.current:
            return
        msg = tr("Delete ") + model.caption(s.template, s.current) + tr(" and its box, fields, landmarks and mask?")
        if s.mask(s.selected) is not None:
            msg += tr("\nDeleting an instance with a mask cannot be undone.")
        if confirm(tr("Delete instance"), msg, tr("Delete")):
            self.tools.cancel()
            self.detach_editor()
            s.delete_instance(s.selected)

    def rename_instance(self):
        s = self.session
        if s and s.current and not self.refreshing:
            s.rename(s.selected, self.instance_name.text)

    def change_class(self, index):
        s = self.session
        if not (s and s.current and index >= 0) or self.refreshing:
            return
        cid = s.template["classes"][index]["id"]
        keys = {f["id"] for f in model.applicable_fields(s.template, cid)}
        if set(s.current["values"]) - keys and not confirm(
                tr("Change class"), tr("The new class omits some completed fields. Continuing will clear them."), tr("Change")):
            self.refresh_instances()
            return
        s.set_class(s.selected, cid)

    @command
    def adjust_box(self):
        s, sid = self.session, self.session.selected
        b = s.current["box"]
        axis = b["slice_axis"]
        d, form = dialog(tr("Adjust box bounds"))
        form.addWidget(label(tr("Enter voxel numbers from 1. Both the start and end voxels are included."), wrap=True))
        grid = qt.QGridLayout()
        grid.addWidget(label(tr("Start")), 0, 1)
        grid.addWidget(label(tr("End")), 0, 2)
        lo, hi = [], []
        for i, n in enumerate(s.geometry.size):
            lo.append(spin(b["min_ijk"][i]+1, 1, n))
            hi.append(spin(b["max_ijk_exclusive"][i], 1, n))
            lo[i].objectName, hi[i].objectName = "lower"+"IJK"[i], "upper"+"IJK"[i]
            grid.addWidget(label("IJK"[i] + (tr("  one slice") if axis == i else "")), i+1, 0)
            grid.addWidget(lo[i], i+1, 1)
            grid.addWidget(hi[i], i+1, 2)
            if i == axis:
                hi[i].enabled = False
                lo[i].connect("valueChanged(int)", hi[i].setValue)
        form.addLayout(grid)
        action = [None]
        def choose(key):
            action[0] = key
            d.accept()
        form.addLayout(row(button(tr("Redraw"), lambda: choose("draw"), tip=tr("Draw a new box for this instance on a slice.")),
                           button(tr("Remove box"), lambda: choose("delete"), DANGER, tr("Remove only the box. Keep the instance and other annotations.")), None))
        def accept():
            data = {"slice_axis": axis, "min_ijk": [x.value-1 for x in lo],
                    "max_ijk_exclusive": [x.value for x in hi]}
            model.validate_box(data, s.geometry.size)
            s.set_box(sid, data)
            d.accept()
        form.addLayout(actions(d, tr("Apply"), accept))
        if d.exec_():
            if action[0] == "draw":
                self.draw(axis is None, True)
            elif action[0] == "delete":
                s.set_box(sid, None)
