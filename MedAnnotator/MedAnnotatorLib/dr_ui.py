"""A local DR queue loads one image at a time and resumes verified work before predictions."""

import csv
import io
from pathlib import Path
import shutil
import uuid

import qt
import slicer

from . import bundle, dr_batch, model, views
from .i18n import tr, template_view
from .model import require, ValidationError
from .scene import Session
from .widgets import (
    PRIMARY,
    blocked,
    busy,
    button,
    combo,
    confirm,
    dialog,
    fill_combo,
    label,
    layout,
    list_widget,
    protect,
    row,
)


def remove_volume(v):
    scene = v.GetScene()
    if scene:
        display = v.GetDisplayNode()
        scene.RemoveNode(v)
        if display and display.GetScene():
            scene.RemoveNode(display)


def prepare(work, index, template):
    """Finish validation before changing the selected task or disposing any previous data."""
    entry = work.rows[index]
    require(template["id"] == work.task, tr("Batch template mismatch."))
    a, m, preset, inverse, crops = work.read(index)
    v = slicer.util.addVolumeFromArray(a, m, entry.key)
    s = None
    try:
        v.SetAttribute("MedAnnotator.Modality", "DX")
        v.SetAttribute("MedAnnotator.Batch", "1")
        if preset:
            views.window_level(v, *preset)
        if inverse:
            table = slicer.mrmlScene.GetNodeByID(views.INVERTED_GREY)
            require(table, tr("The inverted grayscale table for MONOCHROME1 is missing."))
            v.GetDisplayNode().SetAndObserveColorNodeID(table.GetID())
        if entry.signature is not None:
            s = Session.load(v, entry.result)
            require(s.template == template, tr("The saved template differs. Choose another results folder."))
        else:
            s = Session(v, template)
            for k, (offset, data) in crops:
                obj = model.new_instance(s.case, k)
                s.items.append(obj)
                s.set_mask(obj["id"], offset, data, notify=False)
                obj["mask"] = bundle.describe_mask(offset, data)
            if crops:
                s.selected = s.items[0]["id"]
                s.predicted = True
                s.persist()
        if s.items:
            s.layer_mode = "selected" if len(s.items) > 1 else "all"
            if not s.current:
                s.selected = s.items[0]["id"]
            s.refresh_visibility()
        s.dr_queue = (work, index)
        return s
    except Exception:
        if s:
            s.dispose()
        remove_volume(v)
        raise


def write_entry(s, complete):
    work, index = s.dr_queue
    entry = work.rows[index]
    dest = entry.result
    require(s.template["id"] == work.task, tr("The task changed."))

    def check_revision():
        require(
            not dest.is_symlink() and dest.parent.resolve() == work.output, tr("The results path changed.")
        )
        require(
            dr_batch.stamp(dest) == entry.signature,
            tr("The result was moved or edited. Reopen the batch. No file was overwritten."),
        )

    check_revision()
    if entry.signature is not None:
        # Back up the previous revision away from the active results folder.
        history = work.output.parent / (work.output.name + "_history")
        history.mkdir(exist_ok=True)
        require(
            not history.is_symlink() and history.resolve().parent == work.output.parent,
            tr("Invalid backup path."),
        )
        backup = history / (dest.name[: -len(bundle.SUFFIX)] + "-" + uuid.uuid4().hex[:12] + bundle.SUFFIX)
        with dest.open("rb") as src, backup.open("xb") as target:
            shutil.copyfileobj(src, target)
    # Recheck immediately before atomic publication, including slow mask writes.
    s.save(dest, complete, before_replace=check_revision)
    entry.signature = dr_batch.stamp(dest)
    entry.state = "complete" if complete else "draft"


class DRQueue:
    def batch_header(self):
        self.batch_button = button(
            tr("Batch"),
            self.batch_setup,
            tip=tr("Open a ZIP or folder of radiographs and optional segmentations."),
        )
        self.batch_bar = qt.QWidget()
        h = layout(self.batch_bar, horizontal=True, spacing=4)
        self.batch_pick = button(
            "", self.batch_list, tip=tr("Open the worklist to select a case or review progress and errors.")
        )
        self.batch_pick.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
        h.addWidget(self.batch_pick, 1)
        self.batch_prev = button(
            tr("Prev"), lambda: self.batch_step(-1), tip=tr("Go to the previous available case.")
        )
        self.batch_next = button(
            tr("Next"),
            lambda: self.batch_step(1),
            tip=tr("Open the next available case. Save any edits as a draft first."),
        )
        self.batch_todo = button(
            tr("Next pending"),
            lambda: self.batch_step(1, True),
            tip=tr("Find the next unfinished case, skipping errors and completed results."),
        )
        for b in (self.batch_prev, self.batch_next, self.batch_todo):
            h.addWidget(b)
        self.batch_bar.hide()
        self.main.addWidget(self.batch_bar)

    def batch_setup(self):
        d, form = dialog(tr("Radiograph batch"), 525)
        form.addWidget(label(tr("1   Choose a template"), True))
        tasks = [t for t in self.templates if t["modality"] in ("ANY", "DX")]
        pick = combo()

        def refresh_choices(selected):
            titles = [f"{template_view(t)['name']}  ·  {t['id']}" for t in tasks]
            fill_combo(pick, titles, tasks.index(selected) if selected in tasks else 0)

        default = next((t for t in tasks if t["id"] == "dx"), tasks[0])
        refresh_choices(self.active_template() if self.preselected or self.session else default)

        def load():
            path = qt.QFileDialog.getOpenFileName(
                d, tr("Import template"), self.last_dir, tr("Template (*.json)")
            )
            if path:
                task = model.read_template(path)
                require(task["modality"] in ("ANY", "DX"), tr("Choose a DX or general template."))
                if task not in tasks:
                    tasks.append(task)
                refresh_choices(task)

        form.addLayout(
            row((pick, 1), button(tr("Import…"), load, tip=tr("Choose a DX or general template.")))
        )
        include = qt.QCheckBox(tr("Load matching .seg.nrrd masks when present"))
        include.checked = True
        include.toolTip = tr("Use the template class ID as the segment name. Clear this for images only.")
        form.addWidget(include)
        form.addWidget(label(tr("2   Select a ZIP file or a folder"), True))
        source, output = qt.QLineEdit(), qt.QLineEdit()
        source.placeholderText = tr("Folder or ZIP containing .dcm images")
        output.placeholderText = tr("Choose the previous results folder to resume")

        def browse(mode):
            if mode == "zip":
                path = qt.QFileDialog.getOpenFileName(
                    d, tr("Select a batch archive"), self.last_dir, "ZIP (*.zip)"
                )
            else:
                title = tr("Select a results folder") if mode == "out" else tr("Select an image folder")
                path = qt.QFileDialog.getExistingDirectory(d, title, self.last_dir)
            if path:
                field = output if mode == "out" else source
                field.text = path
                self.last_dir = str(Path(path).parent)

        form.addLayout(
            row(
                (source, 1),
                button("ZIP", lambda: browse("zip"), tip=tr("Read the ZIP without extracting it.")),
                button(
                    tr("Folder"), lambda: browse("dir"), tip=tr("Scan for matching files in each folder.")
                ),
            )
        )
        form.addWidget(label(tr("3   Select a results folder"), True))
        form.addLayout(
            row(
                (output, 1),
                button(tr("Browse"), lambda: browse("out"), tip=tr("Save one bundle per case and template.")),
            )
        )
        form.addWidget(
            label(
                tr(
                    "For A.dcm use A.seg.nrrd or A_group.seg.nrrd in the same folder. Saved results take priority. Revisions are backed up in a sibling _history folder."
                ),
                wrap=True,
            )
        )
        form.addLayout(
            row(
                None,
                button(tr("Cancel"), d.reject),
                button(
                    tr("Review list"),
                    d.accept,
                    PRIMARY,
                    tip=tr("Check the file pairs before opening an image."),
                ),
            )
        )
        try:
            if not d.exec_():
                return
            source_path, output_path = source.text.strip(), output.text.strip()
            task, masks = tasks[pick.currentIndex], include.checked
        finally:
            d.deleteLater()
        require(source_path and output_path, tr("Select an input and a results folder."))
        with busy():
            work = dr_batch.Worklist(source_path, output_path, task, masks)
        self.batch_list(work)

    def batch_list(self, work=None):
        current, active = getattr(self.session, "dr_queue", (None, -1))
        if work is None:
            work = current
        if work is None:
            return
        d, form = dialog(tr("Worklist · {0}", template_view(work.template)["name"]), 680)
        summary = label("", True)
        form.addWidget(summary)
        f = qt.QLineEdit()
        f.placeholderText = tr("Search case IDs")
        scope = combo()
        fill_combo(scope, [tr("All"), tr("Unfinished"), tr("Complete"), tr("Error")])
        form.addLayout(row((f, 1), scope))
        tree = list_widget([tr("Case ID"), tr("Input"), tr("Progress")], 298)
        tree.setToolTip(
            tr("Double-click a case to open it. Mask geometry, labels and pixels are checked on load.")
        )
        form.addWidget(tree)
        info = label("", wrap=True)
        form.addWidget(info)
        found = []
        go = button(tr("Open selected"), d.accept, PRIMARY, tip=tr("Load just the selected case."))

        def update(*_):
            j = tree.indexOfTopLevelItem(tree.currentItem()) if tree.currentItem() else -1
            entry = work.rows[found[j]] if 0 <= j < len(found) else None
            go.enabled = bool(entry and not entry.error)
            info.text = (entry.error or entry.files["image"]) if entry else tr("No matching cases.")

        def unsaved(idx):
            return work is current and idx == active and self.session.dirty

        def fill(*_):
            n = sum(bool(e.error) for e in work.rows)
            done = sum(
                not e.error and not unsaved(idx) and e.state == "complete" for idx, e in enumerate(work.rows)
            )
            summary.text = tr(
                "Cases {0}     Complete {1}     Errors {2}     Unpaired files {3}",
                len(work.rows),
                done,
                n,
                len(work.orphans),
            )
            with blocked(tree):
                tree.clear()
                found.clear()
                target = first = None
                for idx, e in enumerate(work.rows):
                    finished = not unsaved(idx) and e.state == "complete"
                    if (
                        f.text.strip().lower() not in e.key.lower()
                        or not (True, not e.error and not finished, not e.error and finished, bool(e.error))[
                            scope.currentIndex
                        ]
                    ):
                        continue
                    is_active = work is current and idx == active
                    state = tr("Error") if e.error else tr("Unsaved") if unsaved(idx) else e.status_text()
                    if e.visited and not e.signature and not e.error and state != tr("Unsaved"):
                        state = tr("Opened · ") + state
                    item = qt.QTreeWidgetItem(
                        [
                            f"{idx + 1:03d}　{e.key}",
                            tr("Image + 1 file")
                            if len(e.files) == 2
                            else tr("Image + {0} files", len(e.files) - 1)
                            if len(e.files) > 1
                            else tr("Image only"),
                            state,
                        ]
                    )
                    item.setToolTip(0, e.error or e.files["image"])
                    item.setForeground(
                        2,
                        qt.QBrush(qt.QColor("#bd5e1a" if e.error else "#0b8673" if finished else "#3478b4")),
                    )
                    tree.addTopLevelItem(item)
                    found.append(idx)
                    if not e.error and first is None:
                        first = item
                    if is_active or (target is None and not e.error and not finished):
                        target = item
                if found:
                    tree.setCurrentItem(target or first or tree.topLevelItem(0))
            update()

        tree.connect("itemSelectionChanged()", protect(update))
        tree.connect("itemDoubleClicked(QTreeWidgetItem*,int)", lambda *_: d.accept() if go.enabled else None)
        f.connect("textChanged(QString)", protect(fill))
        scope.connect("currentIndexChanged(int)", protect(fill))
        fill()
        form.addWidget(label(tr("Results folder  ") + str(work.output), wrap=True))
        form.addWidget(
            label(
                tr("Filenames have been checked. Verify orientation and contours after opening each case."),
                wrap=True,
            )
        )
        form.addLayout(
            row(
                button(
                    tr("Export list"),
                    lambda: self.export_queue(work, d),
                    tip=tr("Save a local CSV of progress, errors and unpaired files."),
                ),
                None,
                button(tr("Cancel"), d.reject),
                go,
            )
        )
        try:
            while d.exec_() and go.enabled:
                index = found[tree.indexOfTopLevelItem(tree.currentItem())]
                try:
                    return self.open_entry(work, index)
                except ValidationError:
                    if not work.rows[index].error:
                        raise
                    fill()
                    info.text = (
                        work.rows[index].key
                        + tr(" could not be opened. Your current task is unchanged. ")
                        + work.rows[index].error
                    )
        finally:
            d.deleteLater()

    def export_queue(self, work, parent):
        path = qt.QFileDialog.getSaveFileName(
            parent, tr("Export worklist"), str(work.output / "worklist.csv"), "CSV (*.csv)"
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
            require(not Path(path).exists(), tr("File already exists. Choose another name."))
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow([tr("Case ID"), tr("Input file"), tr("Progress"), tr("Error")])

        def safe(value):
            text = str(value)
            return "'" + text if text.lstrip().startswith(("=", "-", "+", "@")) else text

        for i, entry in enumerate(work.rows):
            dirty = getattr(self.session, "dr_queue", None) == (work, i) and self.session.dirty
            writer.writerow(
                [
                    safe(entry.key),
                    safe(entry.files["image"]),
                    tr("Error") if entry.error else tr("Unsaved") if dirty else entry.status_text(),
                    safe(entry.error),
                ]
            )
        for name in work.orphans:
            writer.writerow(
                [
                    "",
                    safe(name),
                    tr("Unpaired"),
                    tr("No unambiguous image with a matching ID in the same folder."),
                ]
            )
        with bundle.atomic_target(path) as out:
            out.write(stream.getvalue().encode("utf-8-sig"))

    def display_batch(self):
        s = self.session
        work, index = getattr(s, "dr_queue", (None, -1))
        self.batch_bar.visible = bool(work)
        self.template_pick.enabled = self.template_more.enabled = self.import_button.enabled = not work
        self.modality_pick.enabled = not work
        if work:
            entry = work.rows[index]
            state, _ = self.volume_state(s)
            self.batch_pick.text = tr("List {0}/{1} · {2}", index + 1, len(work.rows), state)
            self.batch_pick.toolTip = tr("{0}\n{1}\nClick to open the worklist.", entry.key, entry.result)
            self.batch_prev.enabled = index > 0
            self.batch_next.enabled = index + 1 < len(work.rows)

    def batch_step(self, step, todo=False):
        work, index = self.session.dr_queue
        for offset in range(1, len(work.rows)):
            j = index + step * offset
            if todo:
                j %= len(work.rows)
            if not 0 <= j < len(work.rows):
                break
            e = work.rows[j]
            if not e.error and (not todo or e.state != "complete"):
                return self.open_entry(work, j)
        self.hint(tr("No other matching case. Check progress and errors in the worklist."))

    def open_entry(self, work, index):
        old = self.session
        if getattr(old, "dr_queue", None) == (work, index):
            return True
        entry = work.rows[index]
        if old and getattr(old, "dr_queue", None):
            self.flush_fields()
            require(not self.tools.vertices, tr("Finish the path before switching."))
            self.cancel_tool()
            old.sync()
            if old.dirty:
                if not confirm(
                    tr("Unsaved changes"),
                    tr("Save this case as a draft before switching? Cancel to stay here."),
                    tr("Save and switch"),
                ):
                    return False
                if not self.write_result(False):
                    return False
        elif old and not self.confirm_switch():
            return False
        for other in self.sessions.values():
            if other is not old and getattr(other, "dr_queue", None):
                q, k = other.dr_queue
                require(
                    q.rows[k].result != entry.result,
                    tr("This case is already open. Select it from the image list."),
                )
        template = work.template
        with busy():
            try:
                s = prepare(work, index, template)
            except Exception as exc:
                self.needs_background = False
                entry.error = str(exc)[:200] or tr("Could not read the image.")
                raise ValidationError(
                    tr("Could not open {0}. The current task is unchanged. {1}", entry.key, entry.error)
                ) from exc
            self.volumes.append(s.volume)
            prior_display = self.inverted_display
            try:
                self.set_active(s)
                views.show_volume(s.volume)
            except Exception:
                self.volumes.remove(s.volume)
                self.sessions.pop(s.volume.GetID(), None)
                s.dispose()
                remove_volume(s.volume)
                if old:
                    self.set_active(old)
                    # A failed switch should return to the exact display the user left.
                    if prior_display and not self.inverted_display:
                        display, original = prior_display[:2]
                        if display == old.volume.GetDisplayNode() and display.GetColorNodeID() == original:
                            self.enable_inversion()
                            self.refresh_view_action()
                    views.show_volume(old.volume, fit=False)
                else:
                    self.reset_empty()
                raise
            entry.visited = True
            if old and getattr(old, "dr_queue", None):
                self.sessions.pop(old.volume.GetID(), None)
                if old.volume in self.volumes:
                    self.volumes.remove(old.volume)
                old.dispose()
                remove_volume(old.volume)
            self.needs_background = False
            self.sync_volume_pick()
            if s.items:
                self.tabs.currentIndex = self.MASKS
            self.hint(
                (
                    tr("Saved result restored.")
                    if s.path
                    else tr("Review {0} imported masks. Check orientation and contours.", len(s.items))
                    if s.items
                    else tr("Image loaded without masks.")
                )
                + "  ·  "
                + entry.key
            )
        return True
