"""Local, visual template authoring. Field and option IDs are independent of display text."""
import copy
from pathlib import Path
import qt
from . import model, bundle
from .model import require
from .widgets import (PRIMARY, DANGER, actions, button, combo, confirm, dialog,
                      fill_combo, label, layout, list_widget, protect, row, spin, swatch)

from .i18n import tr, template_view


def text_input(value="", limit=80):
    control = qt.QLineEdit()
    control.maxLength = limit
    control.text = str(value)
    return control


def field_types():
    return {"choice": tr("Single choice"), "multi": tr("Multiple choice"), "number": tr("Number"), "text": tr("Text")}


def supported_modalities():
    return {"ANY": tr("Any"), "CT": "CT", "MR": "MR", "DX": "DR / DX"}


class Records(qt.QWidget):
    """Editable collection. A draft is committed only after the editor accepts it."""
    def __init__(self, records, kind, height=234, source=None):
        super().__init__()
        self.items = records
        self.kind = kind
        self.source = source
        headings = {
            "class": [tr("Class name"), "ID", tr("Color")],
            "field": [tr("Field name"), "ID", tr("Type"), tr("Required field"), tr("Options")],
            "option": [tr("Option name"), "ID"],
            "point": [tr("Landmark name"), "ID", tr("Required")],
            "edge": [tr("From"), tr("To")],
            "window": [tr("Window preset"), tr("Width"), tr("Level")]
        }
        box = layout(self)
        self.table = list_widget(headings[kind], height)
        self.table.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarAsNeeded)
        self.table.connect("itemDoubleClicked(QTreeWidgetItem*,int)", protect(lambda *_: self.edit()))
        box.addWidget(self.table)
        self.add_button = button(tr("Add"), lambda: self.edit(True), PRIMARY, tr("Add an entry to this list."))
        self.extra = row(self.add_button, button(tr("Edit"), self.edit, tip=tr("Edit the selected entry.")),
                         button(tr("Move up"), lambda: self.move(-1), tip=tr("Move the selection up one position.")),
                         button(tr("Move down"), lambda: self.move(1), tip=tr("Move the selection down one position.")), None,
                         button(tr("Remove"), self.remove, DANGER, tr("Remove this entry from the template.")))
        box.addLayout(self.extra)
        self.refresh(0)

    def current(self):
        t = self.table
        return t.indexOfTopLevelItem(t.currentItem()) if t.currentItem() else -1

    def describe(self, record):
        if self.kind == "edge":
            mapping = {p["id"]: p["name"] for p in self.source}
            return [mapping.get(key, tr("Undefined · ")+key) for key in record]
        if self.kind == "window":
            return [record["name"], str(record["width"]), str(record["level"])]
        values = [record["name"], record["id"]]
        if self.kind == "class":
            values.append(record["color"])
        if self.kind == "field":
            values.extend([field_types()[record["type"]], tr("Yes") if record.get("required") else tr("No"),
                           str(len(record["options"])) if "options" in record else "—"])
        if self.kind == "point":
            values.append(tr("Yes") if record.get("required", True) else tr("No"))
        return values

    def refresh(self, idx=0):
        self.table.clear()
        for i, record in enumerate(self.items):
            item = qt.QTreeWidgetItem(self.describe(record))
            if self.kind == "class":
                item.setIcon(0, swatch(record["color"]))
            self.table.addTopLevelItem(item)
            if i == idx:
                self.table.setCurrentItem(item)
                self.table.scrollToItem(item)

    def linked_field(self, index):
        if self.kind == "point" and hasattr(self, "status_table") and index >= 0:
            pt = self.items[index]
            return model.status_fields({"points": [pt]}, self.status_table.items).get(pt["id"])
        return None

    def remove(self):
        i = self.current()
        if i >= 0:
            field = self.linked_field(i)
            if field:
                self.status_table.items.remove(field)
                self.status_table.refresh()
            if self.kind == "point" and self.source is not None:
                key = self.items[i]["id"]
                self.source.items[:] = [edge for edge in self.source.items if key not in edge]
                self.source.refresh()
            self.items.pop(i)
            self.refresh(max(0, i-1))

    def move(self, offset):
        i = self.current()
        if i >= 0 and 0 <= i+offset < len(self.items):
            self.items.insert(i+offset, self.items.pop(i))
            self.refresh(i+offset)

    def free_id(self):
        seen = {r.get("id") for r in self.items if isinstance(r, dict)}
        i = 1
        while self.kind+"_"+str(i) in seen:
            i += 1
        return self.kind+"_"+str(i)

    def edit(self, new=False):
        index = -1 if new else self.current()
        require(new or index != -1, tr("Select an entry first"))
        data = {} if new else copy.deepcopy(self.items[index])
        if self.kind == "edge":
            return self.edit_edge(index, data)
        titles = {"point": tr("Landmarks"), "class": tr("Instance classes"), "field": tr("Fields"), "window": tr("Window and level"), "option": tr("Choices")}
        d, form = dialog((tr("Add") if new else tr("Edit"))+titles[self.kind], 430 if self.kind == "field" else 350)
        name = text_input(data.get("name", ""), 20 if self.kind == "window" else 80)
        name.objectName = "recordName"
        form.addLayout(row(label(tr("Name")), (name, 1)))
        ident = text_input(data.get("id", self.free_id()), 64)
        ident.objectName = "recordId"
        if self.kind != "window":
            ident.toolTip = tr("Use a stable code. If you change an ID, update the edges and fields that refer to it.")
            form.addLayout(row(label("ID"), (ident, 1)))
        else:
            width = spin(data.get("width", 400), 0.001, 1e9, 3)
            level = spin(data.get("level", 40), -1e9, 1e9, 3)
            form.addLayout(row(label(tr("Width")), (width, 1), label(tr("Level")), (level, 1)))
        if self.kind == "class":
            color = text_input(data.get("color", "#19c7ae"), 7)
            def choose_color():
                c = qt.QColorDialog.getColor(qt.QColor(color.text), d, tr("Class color"))
                if c.isValid():
                    color.text = c.name()
            form.addLayout(row(label(tr("Color")), (color, 1), button(tr("Choose color"), choose_color, tip=tr("Choose the annotation color for this class."))))
        if self.kind in ("field", "point"):
            compulsory = qt.QCheckBox(tr("Required") if self.kind == "point" else tr("Required field"))
            compulsory.toolTip = tr("Require this item before exporting a completed bundle.")
            compulsory.checked = data.get("required", self.kind == "point")
            form.addWidget(compulsory)
        if self.kind == "field":
            kind = combo()
            kind.objectName = "recordType"
            fill_combo(kind, field_types().values(), list(field_types()).index(data.get("type", "choice")))
            form.addLayout(row(label(tr("Type")), (kind, 1)))
            options = Records(data.get("options", []), "option", 146)
            form.addWidget(options)
            bounds = qt.QWidget()
            number_box = layout(bounds)
            minimum, maximum = text_input(data.get("min", "")), text_input(data.get("max", ""))
            unit = text_input(data.get("unit", ""), 16)
            minimum.placeholderText = maximum.placeholderText = tr("Any")
            number_box.addLayout(row(label(tr("Minimum")), (minimum, 1), label(tr("Maximum")), (maximum, 1)))
            number_box.addLayout(row(label(tr("Unit")), (unit, 1)))
            form.addWidget(bounds)
            def switch(idx):
                options.visible = idx in (0, 1)
                bounds.visible = idx == 2
                d.adjustSize()
            kind.connect("currentIndexChanged(int)", switch)
            switch(kind.currentIndex)
            classes = {}
            if self.source is not None:
                form.addWidget(label(tr("Classes (leave all unchecked for every class)")))
                all_classes = qt.QWidget()
                grid = qt.QGridLayout(all_classes)
                grid.setContentsMargins(2, 0, 2, 0)
                for i, obj in enumerate(self.source):
                    box = qt.QCheckBox(obj["name"])
                    box.toolTip = tr("Use the field for “{0}”. Clear all checkboxes to use it for every class.", obj['name'])
                    box.checked = obj["id"] in data.get("classes", [])
                    classes[obj["id"]] = box
                    grid.addWidget(box, i//3, i % 3)
                form.addWidget(all_classes)

        def accept():
            obj = {"name": name.text.strip()}
            require(obj["name"], tr("Enter a name"))
            if self.kind == "window":
                obj.update(width=width.value, level=level.value)
            else:
                obj["id"] = model._id(ident.text.strip(), tr("Entry"))
                require(not any(i != index and r["id"] == obj["id"] for i, r in enumerate(self.items)),
                        tr("This ID is already in use. Choose a different ID."))
            if self.kind in ("field", "point"):
                obj["required"] = compulsory.checked
            if self.kind == "class":
                require(model.COLOR.fullmatch(color.text), tr("Enter a color in #RRGGBB format"))
                obj["color"] = color.text
            if self.kind == "field":
                obj["type"] = list(field_types())[kind.currentIndex]
                if obj["type"] in ("choice", "multi"):
                    require(options.items, tr("Add at least one option"))
                    obj["options"] = options.items
                if obj["type"] == "number":
                    for key, w in (("min", minimum), ("max", maximum)):
                        if w.text.strip():
                            obj[key] = model.parse_number(w.text.strip(), {"name": obj["name"]})
                    if unit.text.strip():
                        obj["unit"] = unit.text.strip()
                for cid, checkbox in classes.items():
                    if checkbox.checked:
                        obj.setdefault("classes", []).append(cid)
                model._fields([obj], tr("Fields"), set(classes) if classes else None)
            self.store(index, obj)
            d.accept()
        form.addLayout(actions(d, tr("OK"), accept))
        name.setFocus()
        d.exec_()

    def store(self, index, value):
        field = self.linked_field(index)
        if field:
            new_id = "status_" + value["id"]
            require(len(new_id) <= 64 and all(f is field or f["id"] != new_id for f in self.status_table.items),
                    tr("Use point IDs up to 57 characters without conflicting status fields."))
            require(not value.get("required", True),
                    tr("Remove its status field first to require a coordinate instead."))
            field["id"] = new_id
            field["name"] = value["name"]
            self.status_table.refresh()
        if self.kind == "point" and index >= 0 and self.source is not None:
            old = self.items[index]["id"]
            self.source.items[:] = [[value["id"] if key == old else key for key in edge]
                                    for edge in self.source.items]
        if index < 0:
            index = len(self.items)
            self.items.append(value)
        else:
            self.items[index] = value
        self.refresh(index)
        if self.kind == "point" and self.source is not None:
            self.source.refresh()

    def edit_edge(self, index, data):
        require(len(self.source) >= 2, tr("Add at least two landmarks first"))
        d, form = dialog(tr("Edit edge"))
        controls = []
        ids = [p["id"] for p in self.source]
        for i, text in enumerate((tr("From"), tr("To"))):
            c = combo()
            selected = data[i] if data else None
            fill_combo(c, [f"{p['name']}  ·  {p['id']}" for p in self.source],
                       ids.index(selected) if selected in ids else i)
            form.addLayout(row(label(text), (c, 1)))
            controls.append(c)
        def accept():
            edge = [ids[c.currentIndex] for c in controls]
            require(edge[0] != edge[1], tr("Choose two different points"))
            require(not any(set(v) == set(edge) for i, v in enumerate(self.items) if i != index), tr("This edge already exists"))
            self.store(index, edge)
            d.accept()
        form.addLayout(actions(d, tr("OK"), accept))
        d.exec_()


class TemplateEditor:
    def __init__(self, template):
        self.result = None
        self.original = template
        self.data = t = copy.deepcopy(template_view(template))
        self.dialog, panel = dialog(tr("Edit annotation template"), 740)
        self.name, self.ident = text_input(t["name"]), text_input(t["id"], 64)
        self.modality = combo()
        fill_combo(self.modality, supported_modalities().values(), list(supported_modalities()).index(t["modality"]))
        panel.addLayout(row(label(tr("Template name")), (self.name, 3), label("ID"), (self.ident, 2),
                            label(tr("Modality")), (self.modality, 1)))
        tabs = qt.QTabWidget()
        panel.addWidget(tabs)
        self.tables = {}
        for key, title, kind in (("image_fields", tr("Image"), "field"), ("classes", tr("Classes"), "class"),
                                 ("instance_fields", tr("Attributes"), "field"), ("landmarks", tr("Image points"), "point"),
                                 ("instance_landmarks", tr("Instance points"), "point"), ("windows", tr("Presets"), "window")):
            page = qt.QWidget()
            pane = layout(page, margin=8)
            tabs.setTabToolTip(tabs.addTab(page, title), tr("Configure {0} and their order.", title))
            if kind == "point":
                spec = t.setdefault(key, {"points": [], "edges": []})
                pane.addWidget(label(tr("Landmark order determines placement order. Edges appear once both points are placed."), wrap=True))
                pts = Records(spec["points"], "point", 238)
                edges = Records(spec["edges"], "edge", 238, spec["points"])
                pts.source = edges
                pane.addLayout(row((pts, 1), (edges, 1), spacing=14))
                group = "image_fields" if key == "landmarks" else "instance_fields"
                pts.status_table = self.tables[group]
                enable = button(tr("Enable point status"), lambda scope=key: self.enable_states(scope),
                                tip=tr("Add a required status per landmark. Two states allow no coordinate."))
                pane.addLayout(row(enable, None, button(tr("Link in order"), lambda e=edges: self.chain(e),
                                                  tip=tr("Replace this group’s edges with links between consecutive points."))))
                self.tables[key] = (pts, edges)
            else:
                if key == "instance_fields":
                    pane.addWidget(label(tr("Make fields common to every class or select specific classes."), wrap=True))
                if key == "classes":
                    pane.addWidget(label(tr("Each instance has one class and its own attributes. Keep at least one class."), wrap=True))
                if key == "windows":
                    pane.addWidget(label(tr("The first six presets are buttons. Find the rest under More."), wrap=True))
                table = Records(t[key], kind, 250, t["classes"] if key == "instance_fields" else None)
                self.tables[key] = table
                pane.addWidget(table)
            pane.addStretch(1)
        panel.addWidget(label(tr("IDs link annotations to their fields. Keep IDs when renaming items. Save JSON to share a template."), wrap=True))
        self.feedback = label("", wrap=True)
        panel.addWidget(self.feedback)
        panel.addLayout(row(button(tr("Validate"), self.validate, tip=tr("Check the template structure, IDs and edge references.")),
                            button(tr("Save JSON"), self.save, tip=tr("Save a validated template locally.")), None,
                            button(tr("Cancel"), self.dialog.reject), button(tr("Use template"), self.accept, PRIMARY,
                                                                  tr("Validate and use this template."))))

    def enable_states(self, scope):
        pts, _ = self.tables[scope]
        table = pts.status_table
        require(pts.items, tr("Add landmarks first."))
        linked = model.status_fields({"points": pts.items}, table.items)
        new = [p for p in pts.items if p["id"] not in linked]
        require(len(table.items) + len(new) <= 48, tr("A group can have at most 48 fields including point statuses."))
        existing = {f["id"] for f in table.items}
        for p in new:
            require(len(p["id"]) <= 57 and "status_" + p["id"] not in existing,
                    tr("Use point IDs up to 57 characters without conflicting status fields."))
        for p in new:
            p["required"] = False
            table.items.append(model.status_field(p))
        table.refresh()
        pts.refresh()
        self.feedback.text = tr("Status required for each point. Out of view and Unlocatable have no coordinates.")

    @staticmethod
    def chain(edges):
        ids = [p["id"] for p in edges.source]
        require(len(ids) >= 2, tr("Define at least two points"))
        if edges.items and not confirm(tr("Relink points"), tr("Replace all edges in this group with links in point order?"), tr("Replace")):
            return
        edges.items[:] = [[a, b] for a, b in zip(ids, ids[1:])]
        edges.refresh()

    def validate(self):
        self.data.update(name=self.name.text.strip(), id=self.ident.text.strip(),
                         modality=list(supported_modalities())[self.modality.currentIndex])
        result = copy.deepcopy(self.data)
        if result.get("instance_landmarks") == model.EMPTY_LANDMARKS:
            result.pop("instance_landmarks")
        self.feedback.text = ""
        model.validate_template(result)
        self.feedback.text = tr("Template validated")
        # A no-op edit must not turn localized display labels into data.
        return copy.deepcopy(self.original) if result == template_view(self.original) else result

    def accept(self):
        self.result = self.validate()
        self.dialog.accept()

    def save(self):
        t = self.validate()
        path = qt.QFileDialog.getSaveFileName(self.dialog, tr("Save template as"), t["id"]+".json", tr("Template (*.json)"))
        if path:
            if not path.lower().endswith(".json"):
                path += ".json"
                if Path(path).exists() and not confirm(tr("Save template as"), tr("Replace the existing file?"), tr("Replace")):
                    return
            bundle.write_template(path, t)
            self.feedback.text = tr("Saved template  ·  ") + Path(path).name
