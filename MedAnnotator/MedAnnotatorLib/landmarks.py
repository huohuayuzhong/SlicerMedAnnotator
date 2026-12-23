"""Ordered point placement, missing-point navigation and free skeletons."""
import qt

from .activity_ui import command
from . import model, views
from .model import require
from .widgets import (DANGER, PRIMARY, blocked, button, combo, confirm, fill_combo, label, layout,
                      line, list_widget, protect, row)

from .i18n import tr


class PointPanel:
    def make_landmarks(self, page):
        pane = layout(page, margin=6)
        self.scope_pick = combo(self.scope_changed)
        self.point_progress = label("", True)
        pane.addLayout(row((self.scope_pick, 1), self.point_progress))
        self.points_tree = list_widget([tr("Landmarks"), tr("Rule"), tr("Progress")], 175)
        self.points_tree.connect("itemDoubleClicked(QTreeWidgetItem*,int)", protect(lambda *_: self.start_point()))
        self.points_tree.connect("itemSelectionChanged()", protect(self.point_selected))
        pane.addWidget(self.points_tree)
        self.no_points = label(tr("This template has no predefined landmarks. Draw a path or add landmarks to the template."), wrap=True)
        pane.addWidget(self.no_points)
        self.place_button = button(tr("Place point"), self.start_point, tip=tr("Click a slice to place the selected landmark."), checkable=True)
        self.sequence_button = button(tr("Fill missing"), self.start_series, PRIMARY, tr("Place missing required landmarks in template order."))
        self.jump_point = button(tr("Center"), self.locate_point, tip=tr("Jump to the selected landmark."))
        self.clear_point = button(tr("Clear"), self.delete_point, DANGER, tr("Remove the coordinates so you can place this landmark again."))
        pane.addLayout(row((self.sequence_button, 1), (self.place_button, 1), self.jump_point, self.clear_point))
        self.armed_state = None
        self.status_bar = qt.QWidget()
        self.status_row = layout(self.status_bar, horizontal=True, spacing=3)
        self.status_buttons = {}
        tips = (tr("Place a visible point or mark the current coordinate visible."),
                tr("Click an estimated position or flag an existing point as estimated."),
                tr("The target is outside the field of view. No coordinate."),
                tr("The target cannot be located reliably. No coordinate."))
        for code, tip in zip(model.POINT_STATES, tips):
            b = button("", lambda state=code: self.choose_state(state), tip=tip, checkable=True)
            b.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
            self.status_buttons[code] = b
            self.status_row.addWidget(b, 1)
        self.status_bar.hide()
        pane.addWidget(self.status_bar)
        self.guide_toggle = qt.QCheckBox(tr("Show landmarks and paths"))
        self.guide_toggle.toolTip = tr("Toggle points and lines without clearing their coordinates.")
        self.guide_toggle.checked = True
        self.guide_toggle.connect("clicked()", protect(self.toggle_guides))
        pane.addLayout(row(self.guide_toggle, None, button(tr("Check points"), self.check_points,
                                                       tip=tr("Find missing required landmarks across the image and all instances."))))
        pane.addWidget(line())
        pane.addWidget(label(tr("Free paths"), bold=True))
        self.curve_name = qt.QLineEdit()
        self.curve_name.maxLength = 80
        self.curve_name.placeholderText = tr("Path name (optional)")
        self.curve_button = button(tr("Start path"), self.start_curve, tip=tr("Click each vertex. Right-click to finish."), checkable=True)
        pane.addLayout(row((self.curve_name, 1), self.curve_button))
        self.curve_picker = combo()
        self.jump_curve = button(tr("Center"), self.locate_curve, tip=tr("Jump to the first vertex of the selected path."))
        self.remove_curve = button(tr("Delete"), self.remove_line, DANGER, tr("Delete the entire selected path."))
        pane.addLayout(row((self.curve_picker, 1), self.jump_curve, self.remove_curve))
        pane.addWidget(label(tr("Click to add vertices and scroll between slices. Right-click to finish or press Backspace to remove a vertex. Drag to adjust it later."), wrap=True))
        pane.addStretch(1)
        self.scopes = []
        self.point_key = None
        self.series = False
        self.point_sid = None

    @command
    def toggle_guides(self):
        if self.session:
            self.session.show_guides = self.guide_toggle.checked
            if not self.guide_toggle.checked:
                self.tools.cancel()
            self.session.refresh_visibility()

    def ensure_guides(self):
        self.guide_toggle.checked = True
        self.toggle_guides(_automatic=True)

    def scope(self):
        i = self.scope_pick.currentIndex
        return self.scopes[i] if 0 <= i < len(self.scopes) else None

    def scope_changed(self, index):
        if self.refreshing or not self.session:
            return
        self.tools.cancel()
        sid = self.scope()
        if sid and sid != self.session.selected:
            self.session.select(sid)
        else:
            self.refresh_points(sid)

    def refresh_points(self, requested="current", key=None):
        s = self.session
        if not s:
            return
        self.guide_toggle.checked = s.show_guides
        instance_spec = s.template.get("instance_landmarks", model.EMPTY_LANDMARKS)
        image_pts = s.template["landmarks"]["points"]
        previous = self.scope()
        old_index = self.points_tree.indexOfTopLevelItem(self.points_tree.currentItem()) if (
            self.points_tree.currentItem()) else -1
        self.scopes = [None] if image_pts or not instance_spec["points"] else []
        scopes = [tr("Image landmarks")] if self.scopes else []
        if instance_spec["points"]:
            scopes.extend(model.caption(s.template, obj) for obj in s.items)
            self.scopes.extend(obj["id"] for obj in s.items)
        sid = (s.selected if instance_spec["points"] and (previous or not image_pts) else None
               ) if requested == "current" else requested
        idx = self.scopes.index(sid) if sid in self.scopes else 0
        fill_combo(self.scope_pick, scopes or [tr("Create an instance first")], idx)
        sid = self.scope()
        spec, marked = s.point_group(sid)
        schema = spec["points"]
        linked = s.point_fields(sid)
        values = s.point_values(sid)
        required = [p for p in schema if p.get("required", True) or p["id"] in linked]
        miss = s.point_missing(sid)
        self.point_progress.text = (tr("Required {0} / {1}", len(required)-len(miss), len(required)) if required
                                    else tr("Placed {0} / {1}", len(marked), len(schema)))
        if linked:
            self.point_progress.text = tr("Reviewed {0}/{1} · {2} placed", len(required) - len(miss), len(required), len(marked))
        all_linked = bool(linked) and len(linked) == len(schema)
        self.points_tree.setColumnHidden(1, all_linked)
        self.points_tree.headerItem().setText(2, tr("Status") if all_linked else tr("Progress"))
        self.points_tree.setFixedHeight(245 if linked else 175)
        self.points_tree.visible = bool(schema)
        self.no_points.visible = not schema
        self.no_points.text = (tr("This template uses instance landmarks. Create an object on the Instances tab first.")
                               if instance_spec["points"] and not s.items else
                               tr("No landmarks are defined. Draw a free path or add landmarks to the template."))
        self.sequence_button.enabled = bool(miss)
        self.place_button.enabled = bool(schema)
        with blocked(self.points_tree):
            self.points_tree.clear()
            selected = None
            for i, p in enumerate(schema):
                exists = p["id"] in marked
                item = qt.QTreeWidgetItem([f"P{i+1}   {p['name']}", tr("Required") if p.get("required", True) else tr("Optional"),
                                           tr("Placed") if exists else tr("Pending")])
                item.setForeground(2, qt.QBrush(qt.QColor("#18a38b" if exists else "#c77826")))
                if p["id"] in linked:
                    field = linked[p["id"]]
                    state = values.get(field["id"])
                    names = {o["id"]: o["name"] for o in field["options"]}
                    item.setText(1, tr("Status"))
                    item.setText(2, names.get(state, tr("Pending")) if p not in miss or not state else tr("Check"))
                    tone = {"visible": "#18a38b", "estimated": "#b37b14",
                            "out_of_fov": "#5487c5", "unlocalizable": "#9473ba"}
                    item.setForeground(2, qt.QBrush(qt.QColor("#c77826" if p in miss else tone[state])))
                    item.setToolTip(2, p["id"] + " · " + item.text(2))
                if exists:
                    item.setToolTip(0, "IJK  " + ", ".join(f"{q:.2f}" for q in marked[p["id"]]))
                self.points_tree.addTopLevelItem(item)
                if key == p["id"] or (key is None and previous == sid and old_index == i):
                    selected = item
            if schema:
                if not selected:
                    first = schema.index(miss[0]) if miss else 0
                    selected = self.points_tree.topLevelItem(first)
                self.points_tree.setCurrentItem(selected)
                self.points_tree.scrollToItem(selected)
        self.update_point_buttons()
        curves = s.case["curves"]
        current = max(0, min(len(curves)-1, self.curve_picker.currentIndex))
        fill_combo(self.curve_picker, [tr("{0}  ·  {1} points", c['name'], len(c['points_ijk'])) for c in curves]
                   or [tr("No paths")], current)
        for button_ in (self.remove_curve, self.jump_curve, self.curve_picker):
            button_.enabled = bool(curves)

    @command
    def point_selected(self):
        if self.tools.mode == "point":
            self.tools.cancel()
        self.update_point_buttons()

    def active_point(self):
        if not self.session or not self.points_tree.currentItem():
            return None
        idx = self.points_tree.indexOfTopLevelItem(self.points_tree.currentItem())
        points = self.session.point_group(self.scope())[0]["points"]
        return points[idx] if 0 <= idx < len(points) else None

    def update_point_buttons(self):
        p = self.active_point()
        done = bool(p and p["id"] in self.session.point_group(self.scope())[1])
        self.jump_point.enabled = self.clear_point.enabled = done
        if p and p["id"] in self.session.point_fields(self.scope()):
            key = self.session.point_fields(self.scope())[p["id"]]["id"]
            self.clear_point.enabled = done or key in self.session.point_values(self.scope())
            self.clear_point.toolTip = tr("Clear the decision and coordinate. Mark the point pending again.")
        else:
            self.clear_point.toolTip = tr("Remove the coordinates so you can place this landmark again.")
        self.update_status_buttons()
        self.place_button.text = tr("Reposition") if done else tr("Place point")
        self.place_button.toolTip = tr("Click a slice to move this landmark.") if done else tr("Click a slice to place the selected landmark.")

    def update_status_buttons(self):
        p = self.active_point()
        sid = self.scope()
        field = self.session.point_fields(sid).get(p["id"]) if p else None
        self.status_bar.visible = bool(field)
        if not field:
            return
        current = self.session.point_values(sid).get(field["id"])
        if self.tools.mode == "point" and self.point_key == p["id"] and self.point_sid == sid:
            current = self.armed_state
        names = {o["id"]: o["name"] for o in field["options"]}
        for i, (code, b) in enumerate(self.status_buttons.items()):
            b.text = names[code]
            b.checked = code == current
            self.status_row.setStretch(i, max(62, b.sizeHint.width()))

    @command
    def choose_state(self, state):
        p, sid, s = self.active_point(), self.scope(), self.session
        if not p or p["id"] not in s.point_fields(sid):
            return
        key = p["id"]
        pos = s.point_group(sid)[1].get(key)
        placing = self.tools.mode == "point" and (self.point_sid, self.point_key) == (sid, key)
        try:
            if state in model.LOCATED:
                if pos is not None and not placing:
                    s.set_point(sid, key, pos, state)
                    self.hint(tr("Status updated. The position has not moved."))
                else:
                    if not placing:
                        self.start_point()
                    self.armed_state = state
                    self.hint(tr("Click to place {0} ({1})", p["name"], self.status_buttons[state].text))
                return
            if pos is not None and not confirm(tr("Remove the coordinate?"),
                    tr("Mark {0} as {1} and remove its coordinate? You can undo this change.", p["name"], self.status_buttons[state].text),
                    tr("Confirm")):
                return
            if not placing:
                self.tools.cancel()
            s.set_point(sid, key, None, state)
            self.after_point(sid, key, placing and self.series)
        finally:
            self.update_status_buttons()

    @command
    def start_point(self, series=False):
        self.require_session()
        p = self.active_point()
        require(p, tr("Select a landmark first"))
        sid = self.scope()
        self.session.writable(sid)
        self.ensure_guides()
        self.series, self.point_sid, self.point_key = series, sid, p["id"]
        self.tools.start("point")
        field = self.session.point_fields(sid).get(p["id"])
        current = self.session.point_values(sid).get(field["id"]) if field else None
        self.armed_state = (current if current in model.LOCATED else "visible") if field else None
        self.update_status_buttons()
        self.hint(tr("Click for “{0}” · Drag for W/L · Right-click to cancel", p['name']))

    @command
    def start_series(self):
        sid = self.scope()
        missing = self.session.point_missing(sid)
        require(missing, tr("All required landmarks in this group are complete"))
        self.refresh_points(sid, missing[0]["id"])
        self.start_point(True)

    def commit_point(self, pos):
        s, sid = self.session, self.point_sid
        key = self.point_key
        s.set_point(sid, key, pos, self.armed_state)
        self.after_point(sid, key, self.series)

    def after_point(self, sid, key, series):
        missing = self.session.point_missing(sid)
        if series and missing:
            next_pt = missing[0]
            self.point_key = next_pt["id"]
            self.armed_state = "visible" if self.point_key in self.session.point_fields(sid) else None
            self.refresh_points(sid, self.point_key)
            self.hint(tr("Next “{0}” · {1} left · Drag for W/L", next_pt['name'], len(missing)))
        else:
            self.tools.cancel()
            self.refresh_points(sid, key)
            self.hint(tr("Required landmarks complete") if not missing else tr("Recorded. {0} required points left.", len(missing)))

    @command
    def locate_point(self):
        p = self.active_point()
        if p:
            views.jump(self.session.geometry, self.session.point_group(self.scope())[1][p["id"]])

    def delete_point(self):
        p = self.active_point()
        if p:
            self.tools.cancel()
            self.session.set_point(self.scope(), p["id"], None)

    def point_omissions(self):
        s = self.session
        result = []
        for sid in [None] + [obj["id"] for obj in s.items]:
            miss = s.point_missing(sid)
            if miss:
                name = model.caption(s.template, s.instance(sid)) if sid else tr("Image")
                result.append((sid, miss[0]["id"], name + " · " + tr(", ").join(p["name"] for p in miss)))
        return result

    def go_missing(self, sid, key):
        self.tools.cancel()
        self.tabs.currentIndex = self.POINTS
        if sid and sid != self.session.selected:
            self.session.select(sid)
        self.refresh_points(sid, key)
        if sid in self.session.hidden or sid in self.session.locked:
            self.hint(tr("Show and unlock this instance on the Instances tab"), True)
        else:
            self.start_point(True, _automatic=True)

    @command
    def check_points(self):
        self.require_session()
        self.session.sync()
        missing = self.point_omissions()
        if not missing:
            self.hint(tr("All required landmarks are complete"))
        elif confirm(tr("Missing landmarks"), tr("These landmarks are still required\n\n") + "\n".join(m[2] for m in missing),
                     tr("Place missing"), tr("Later")):
            self.go_missing(*missing[0][:2])

    @command
    def start_curve(self):
        self.require_session()
        if self.tools.mode == "curve":
            if len(self.tools.vertices) >= 2:
                self.tools.finish_line()
            else:
                self.tools.cancel()
            return
        self.ensure_guides()
        self.tools.start("curve")
        self.hint(tr("Click to add a vertex  ·  Right-click to finish, Esc to cancel"))

    def commit_curve(self, vertices):
        self.session.add_curve(self.curve_name.text, vertices)
        self.curve_name.text = ""
        self.curve_picker.currentIndex = len(self.session.case["curves"])-1
        self.hint(tr("Path added. Drag individual vertices to adjust."))

    @command
    def locate_curve(self):
        curve = self.session.case["curves"][self.curve_picker.currentIndex]
        self.ensure_guides()
        views.jump(self.session.geometry, curve["points_ijk"][0])

    def remove_line(self):
        if confirm(tr("Delete path"), tr("Delete the entire selected path?"), tr("Delete")):
            curve = self.session.case["curves"][self.curve_picker.currentIndex]
            self.session.delete_curve(curve["id"])
