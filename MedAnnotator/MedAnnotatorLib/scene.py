"""One annotation document per source volume. Only nodes owned by this document are edited."""
from contextlib import contextmanager
import copy
import uuid

import numpy as np
import vtk
import slicer

from . import model, masks, bundle
from .activity import Activity
from .activity_masks import MaskChanges
from .geometry import Geometry, align_document, threshold_in_box, tight_crop
from .guides import Guides
from .model import require, ValidationError

from .i18n import tr


def geometry_for(volume):
    require(volume and volume.GetImageData(), tr("Select an image with pixel data"))
    require(volume.IsA("vtkMRMLScalarVolumeNode") and not volume.IsA("vtkMRMLLabelMapVolumeNode")
            and volume.GetImageData().GetNumberOfScalarComponents() == 1, tr("Choose a single-channel grayscale image"))
    require(not volume.GetParentTransformNode(), tr("An extra transform is applied. Harden it on a copy before annotating."))
    require(volume.GetImageData().GetExtent()[::2] == (0, 0, 0), tr("Set the image start index to zero first"))
    m = vtk.vtkMatrix4x4()
    volume.GetIJKToRASMatrix(m)
    return Geometry(volume.GetImageData().GetDimensions(), slicer.util.arrayFromVTKMatrix(m))


def transformed_copy(volume):
    """Harden a registration or DICOM acquisition correction on a memory-only clone."""
    transform = volume.GetParentTransformNode()
    require(transform, tr("The source has no transform to harden"))
    clone = slicer.modules.volumes.logic().CloneVolume(
        volume.GetScene(), volume, volume.GetName() + tr(" · Annotation copy"))
    require(clone and clone.GetID() != volume.GetID(), tr("Could not duplicate the image"))
    try:
        clone.SetAndObserveStorageNodeID(None)
        clone.SetAndObserveTransformNodeID(transform.GetID())
        require(clone.HardenTransform(), tr("Could not harden the transform on the copy. Resample the copy first."))
        geometry_for(clone)
        clone.SetAttribute("MedAnnotator.Modality", modality_of(volume))
        clone.SetAttribute("MedAnnotator.HardenedCopy", "1")
        return clone
    except Exception:
        volume.GetScene().RemoveNode(clone)
        raise


def color_of(template, obj):
    code = model.class_info(template, obj["class_id"])["color"]
    return tuple(int(code[i:i+2], 16)/255 for i in (1, 3, 5))


def modality_of(volume):
    code = volume.GetAttribute("DICOM.Modality") or volume.GetAttribute("MedAnnotator.Modality")
    if not code:
        uids = volume.GetAttribute("DICOM.instanceUIDs")
        db = getattr(slicer, "dicomDatabase", None)
        if db and uids and uids.strip():
            file = db.fileForInstance(uids.split()[0])
            if file:
                code = db.fileValue(file, "0008,0060")
    return {"DX": "DX", "DR": "DX", "CR": "DX", "MR": "MR", "MRI": "MR", "CT": "CT"}.get(code)


def _assign_color(display, color):
    display.SetColor(*color)
    display.SetSelectedColor(*color)
    display.SetActiveColor(1.0, 0.84, 0.30)


class Session(Guides):
    """Metadata is persisted on a scripted module node. Masks stay native in MRML.

    All derived nodes use MRML references, not scene-local identifiers in the
    portable format. Event suppression prevents callback cycles during sync.
    """
    def __init__(self, volume, template, *, document=None, owner=None, prior_activity=None):
        self.volume = volume
        self.geometry = geometry_for(volume)
        self.scene = volume.GetScene()
        self.callback = None
        self._busy = 0
        self._events = {}
        self.nodes = {}
        self.selected = None
        self.locked, self.hidden = set(), set()
        self.active = True
        self.editing = True
        self.edit_boxes = True
        self.layer_mode = "all"
        self.predicted = False
        self.show_guides = True
        self.dirty = False
        self.path = None
        self.history = []
        self._file_error = None
        self._seg_ids = set()
        self.closed = False
        self.k_reversed = False
        self.activity = (Activity.restore(owner.GetParameter("Activity")) if owner
                         else Activity(prior_activity))
        self.mask_changes = MaskChanges()
        self._mask_stamps = {}
        self._mask_pending = False
        if document is None:
            self.case = model.new_case(template, self.source_info(), modality_of(volume))
        else:
            model.review(document)
            self.case, self.k_reversed = align_document(document, self.source_info(),
                                                        slicer.util.arrayFromVolume(volume))
        self.selected = self.case["instances"][0]["id"] if self.case["instances"] else None
        self.owner = owner or self.scene.AddNewNodeByClass("vtkMRMLScriptedModuleNode", "MedAnnotator")
        self.owner.SetModuleName("MedAnnotator")
        if not owner:
            self.owner.SetNodeReferenceID("source", volume.GetID())
            self.owner.SetParameter("UID", uuid.uuid4().hex)
        self.uid = self.owner.GetParameter("UID")
        try:
            if owner:
                self._restore_refs()
                for sid in self._seg_ids:
                    self.mask_changes.load(sid, self.mask(sid))
                    self._mask_stamps[sid] = self._mask_stamp(sid)
                if self.k_reversed:
                    self._update_masks()
                self.dirty = True
            self.rebuild()
            self.persist()
        except Exception:
            if owner:
                self.close()
            else:
                self.dispose()
            raise

    @classmethod
    def find_saved(cls, volume):
        for node in slicer.util.getNodesByClass("vtkMRMLScriptedModuleNode"):
            if (node.GetModuleName() == "MedAnnotator" and node.GetParameter("UID")
                    and node.GetNodeReferenceID("source") == volume.GetID()):
                doc = model.decode(node.GetParameter("Document"))
                return cls(volume, doc["template"], document=doc, owner=node)
        return None

    @classmethod
    def load(cls, volume, path):
        """Validate in isolation; caller only replaces the existing session on success."""
        with bundle.Bundle(path) as reader:
            doc = reader.case
            session = cls(volume, doc["template"], document=doc, prior_activity=reader.activity)
            try:
                with session.quiet():
                    for obj in doc["instances"]:
                        crop = reader.mask(obj)
                        if crop is not None:
                            if session.k_reversed:
                                start, data = crop
                                start = list(start)
                                start[2] = session.geometry.size[2]-start[2]-data.shape[0]
                                crop = (start, np.ascontiguousarray(data[::-1]))
                                session.instance(obj["id"])["mask"] = bundle.describe_mask(*crop)
                            session.set_mask(obj["id"], *crop, notify=False)
                session.path = str(path)
                session.refresh_visibility()
                session.persist()
                return session
            except Exception:
                session.dispose()
                raise

    @property
    def template(self):
        return self.case["template"]

    @property
    def items(self):
        return self.case["instances"]

    @property
    def segmentation(self):
        return self.nodes.get("seg")

    @property
    def current(self):
        return self.instance(self.selected) if self.selected else None

    def instance(self, sid):
        for obj in self.items:
            if obj["id"] == sid:
                return obj
        raise ValidationError(tr("Instance not found. Select it again."))

    def source_info(self):
        return geometry_for(self.volume).describe(slicer.util.arrayFromVolume(self.volume))

    def check_source(self):
        model.check_source(self.case["image"], self.source_info())

    def _restore_refs(self):
        roles = model.decode(self.owner.GetParameter("Roles") or "[]")
        for role in roles:
            # ':' separates role and node ID in MRML XML. Keep it out of the role.
            node = self.owner.GetNodeReference(role.replace(":", "_"))
            if not node:
                require(role != "seg", tr("Instance mask missing from the scene. Restore it from the bundle."))
                continue
            require(node.GetAttribute("MedAnnotator.UID") == self.uid, tr("An annotation node belongs to another session. Loading stopped."))
            self.nodes[role] = node
        if self.segmentation:
            self._seg_ids = set(self.segmentation.GetSegmentation().GetSegmentIDs())
            self._watch_segmentation()
        for obj in self.items:
            require(not obj["mask"] or obj["id"] in self._seg_ids, tr("Segmentation missing from the scene. Restore it from the bundle."))

    def persist(self):
        if self.closed:
            return
        with slicer.util.NodeModify(self.owner):
            self.owner.SetParameter("Document", model.encode(self.case))
            self.owner.SetParameter("Activity", model.encode(self.activity.checkpoint()))
            self.owner.SetParameter("Roles", model.encode(list(self.nodes)))

    @contextmanager
    def quiet(self):
        self._busy += 1
        try:
            yield
        finally:
            self._busy -= 1

    def _watch(self, role, obj, event, fn):
        def handle(caller, _event):
            if self.closed or self._busy or self.scene.IsClosing() or self.scene.IsBatchProcessing():
                return
            try:
                with self.quiet():
                    fn(caller)
            except Exception as exc:
                self._file_error = str(exc)
                self.notify("error")
        self._events.setdefault(role, []).append((obj, obj.AddObserver(event, handle)))

    def _unwatch(self, role):
        for obj, tag in self._events.pop(role, []):
            obj.RemoveObserver(tag)

    def _node(self, role, kind, name):
        node = self.nodes.get(role)
        if node and node.GetScene():
            require(node.IsA(kind), tr("Invalid annotation node type"))
            return node
        node = self.scene.AddNewNodeByClass(kind, name)
        node.SetAttribute("MedAnnotator.UID", self.uid)
        node.SetAttribute("MedAnnotator.Role", role)
        self.nodes[role] = node
        self.owner.SetNodeReferenceID(role.replace(":", "_"), node.GetID())
        node.CreateDefaultDisplayNodes()
        if node.IsA("vtkMRMLMarkupsNode"):
            d = node.GetDisplayNode()
            d.SetPropertiesLabelVisibility(False)
            d.SetTextScale(2.1)
            d.SetGlyphScale(1.6)
            d.SetPointLabelsVisibility(False)
        return node

    def _remove(self, role):
        self._unwatch(role)
        node = self.nodes.pop(role, None)
        if node and node.GetScene() and node.GetAttribute("MedAnnotator.UID") == self.uid:
            display = node.GetDisplayNode()
            self.scene.RemoveNode(node)
            if display and display.GetScene():
                self.scene.RemoveNode(display)
        if self.owner.GetScene():
            self.owner.SetNodeReferenceID(role.replace(":", "_"), None)

    def close(self):
        self.activity.foreground(False)
        self.mask_changes = MaskChanges()
        self.closed = True
        self.callback = None
        for role in list(self._events):
            self._unwatch(role)

    def dispose(self):
        self.close()
        for role in list(self.nodes):
            self._remove(role)
        if self.owner.GetScene():
            self.scene.RemoveNode(self.owner)

    def notify(self, reason):
        if self.callback and not self.closed:
            self.callback(reason)

    def changed(self, reason="data", *, step=None):
        self.activity.edit(step or reason)
        self.dirty = True
        self.case["status"] = "draft"
        self.persist()
        self.notify(reason)

    def remember(self):
        """Short history for annotation geometry. Voxel undo is owned by Segment Editor."""
        self.history.append((copy.deepcopy(self.case), self.selected))
        del self.history[:-25]

    def undo(self):
        require(self.history, tr("No geometry edits to undo"))
        previous, selected = self.history[-1]
        prior_ids = {obj["id"] for obj in previous["instances"]}
        removed = [obj["id"] for obj in self.items if obj["id"] not in prior_ids]
        require(not any(self.mask(sid) is not None for sid in removed),
                tr("Undo would discard a mask. Undo in the Mask tab or remove the instance manually."))
        self.history.pop()
        with self.quiet():
            for sid in removed:
                self._drop_segment(sid)
            self.case, self.selected = previous, selected
            self.rebuild()
        self.changed("undo")

    def set_template(self, template):
        model.validate_template(template)
        require(not (self.items or self.case["curves"] or self.case["points"] or self.case["image_values"]),
                tr("Save a draft of the annotations before starting a new task"))
        self.case = model.new_case(template, self.case["image"], modality_of(self.volume))
        self.layer_mode = "all"
        self.predicted = False
        self.path = None
        self.history.clear()
        self.rebuild()
        self.persist()

    def adopt_compatible_template(self, template):
        """Keep existing values and masks if all IDs and types remain meaningful."""
        self.sync()
        candidate = copy.deepcopy(self.case)
        candidate["template"] = copy.deepcopy(template)
        candidate["status"] = "draft"
        try:
            model.review(candidate)
        except ValidationError:
            return False
        with self.quiet():
            for role in list(self.nodes):
                if role.startswith("edge:"):
                    self._remove(role)
            self.history.clear()
            self.case = candidate
            self.path = None
            self.rebuild()
        self.changed("template")
        return True

    def select(self, sid):
        if sid:
            self.instance(sid)
        if sid != self.selected:
            self.activity.auxiliary()
        self.selected = sid
        if sid and self.layer_mode != "all" and not self.show_layer(sid):
            self.layer_mode = "selected"
        self.refresh_visibility()
        self.notify("selection")

    def writable(self, sid):
        if sid:
            self.instance(sid)
            require(sid not in self.locked, tr("Unlock this instance first"))
            require(sid not in self.hidden, tr("Show this instance first"))

    def add_instance(self, class_id, box=None):
        if box:
            model.validate_box(box, self.geometry.size)
        obj = model.new_instance(self.case, class_id, box)
        self.remember()
        self.items.append(obj)
        self.selected = obj["id"]
        if box:
            self._sync_box(obj)
        self.refresh_visibility()
        self.changed("instances")
        return obj

    def set_class(self, sid, class_id):
        self.writable(sid)
        obj = self.instance(sid)
        if obj["class_id"] == class_id:
            return
        self.remember()
        model.change_class(self.template, obj, class_id)
        if obj["points"]:
            self._sync_points(sid)
        self.style_instance(obj)
        self.changed("instances")

    def rename(self, sid, name):
        self.writable(sid)
        obj = self.instance(sid)
        name = name.strip()
        require(len(name) <= 80, tr("Use at most 80 characters for the instance name"))
        if obj["name"] != name:
            self.remember()
            obj["name"] = name
            self.style_instance(obj)
            self.changed("instances")

    def set_value(self, sid, key, value):
        self.writable(sid)
        target = self.instance(sid)["values"] if sid else self.case["image_values"]
        if value == "" or value == []:
            value = None
        if target.get(key) == value:
            return
        self.remember()
        if value is None:
            target.pop(key, None)
        else:
            target[key] = value
        self.changed("fields")

    def delete_instance(self, sid):
        self.writable(sid)
        self.flush_masks()
        obj = self.instance(sid)
        index = self.items.index(obj)
        if self.mask(sid) is not None:
            self.history.clear()
        else:
            self.remember()
        with self.quiet():
            self._drop_segment(sid)
            self.items.pop(index)
            self.hidden.discard(sid)
            self.locked.discard(sid)
            self.selected = self.items[min(index, len(self.items)-1)]["id"] if self.items else None
            self.rebuild()
        self.changed("instances")

    def style_instance(self, obj):
        sid = obj["id"]
        title = model.caption(self.template, obj)
        color = color_of(self.template, obj)
        with self.quiet():
            node = self.nodes.get("box:"+sid)
            if node:
                node.SetName(title)
                _assign_color(node.GetDisplayNode(), color)
            if sid in self._seg_ids:
                segment = self.segmentation.GetSegmentation().GetSegment(sid)
                if segment:
                    segment.SetName(title)
                    segment.SetColor(*color)

    def set_box(self, sid, box):
        self.writable(sid)
        obj = self.instance(sid)
        if box:
            model.validate_box(box, self.geometry.size)
        if obj["box"] == box:
            return
        self.remember()
        obj["box"] = copy.deepcopy(box)
        self._sync_box(obj)
        self.refresh_visibility()
        self.changed("box")

    def _sync_box(self, obj):
        sid, box = obj["id"], obj["box"]
        role = "box:"+sid
        with self.quiet():
            if not box:
                self._remove(role)
                return
            node = self._node(role, "vtkMRMLMarkupsROINode", model.caption(self.template, obj))
            matrix, size = self.geometry.pose(box)
            with slicer.util.NodeModify(node):
                node.SetAndObserveObjectToNodeMatrix(slicer.util.vtkMatrixFromArray(matrix))
                node.SetSize(size.tolist())
                if node.GetNumberOfControlPoints():
                    node.SetNthControlPointLabel(0, f"#{obj['number']:02d}")
            d = node.GetDisplayNode()
            # Hiding the MRML control point would hide the 3D wireframe too.
            # Use a single vertex and draw the number outside the ROI in Qt.
            d.SetGlyphType(d.Vertex2D)
            d.SetTranslationHandleVisibility(False)
            d.SetInteractionHandleScale(2.0)
            d.SetRotationHandleVisibility(False)
            allowed = [i != box["slice_axis"] for i in range(3)]+[True]
            d.SetScaleHandleComponentVisibility(allowed)
            self.style_instance(obj)
            if role not in self._events:
                self._watch(role, node, node.PointEndInteractionEvent, lambda n: self._read_box(sid, n))
                self._watch(role, node, vtk.vtkCommand.EndInteractionEvent, lambda n: self._read_box(sid, n))

    def _read_box(self, sid, node):
        obj = self.instance(sid)
        if sid in self.locked or sid in self.hidden:
            self._sync_box(obj)
            return
        require(not node.GetParentTransformNode(), tr("Remove the extra box transform first"))
        require(node.GetNumberOfDefinedControlPoints() > 0, tr("The box has been cleared. Redraw or remove it in MedAnnotator."))
        matrix = slicer.util.arrayFromVTKMatrix(node.GetObjectToNodeMatrix())
        require(np.allclose(matrix[:3, :3], self.geometry.rotation, atol=1e-4),
                tr("Boxes must align with the image axes. Redraw the rotated box."))
        updated = self.geometry.box_from_pose(node.GetCenter(), node.GetSize(), obj["box"])
        if obj["box"] != updated:
            self.remember()
            obj["box"] = updated
            self._sync_box(obj)
            self.changed("box")
        else:
            expected, lengths = self.geometry.pose(updated)
            if not (np.allclose(expected, matrix, atol=1e-5)
                    and np.allclose(lengths, node.GetSize(), atol=1e-5)):
                self._sync_box(obj)

    def hit(self, ijk):
        """Small boxes win overlaps; clicking again cycles through the candidates."""
        if not self.geometry.inside(ijk):
            return None
        ras = self.geometry.ras(ijk)
        hits = []
        for obj in self.items:
            sid, b = obj["id"], obj["box"]
            if sid in self.hidden:
                continue
            if b and all(a-0.5 <= q <= c-0.5 for a, q, c in zip(b["min_ijk"], ijk, b["max_ijk_exclusive"])):
                hits.append((int(np.prod(np.subtract(b["max_ijk_exclusive"], b["min_ijk"]))), sid))
            elif sid in self._seg_ids and self.show_layer(sid) and masks.segment_at(self.segmentation, sid, ras):
                hits.append((0, sid))
        order = [sid for _, sid in sorted(hits)]
        if not order:
            return None
        if self.selected in order:
            return order[(order.index(self.selected)+1) % len(order)]
        return order[0]

    def _watch_segmentation(self):
        seg = self.segmentation.GetSegmentation()
        self._watch("seg", seg, seg.SourceRepresentationModified, self._mask_changed)
        self._watch("seg", seg, seg.SegmentRemoved, self._mask_changed)
        self._watch("seg", seg, seg.SegmentAdded, self._mask_changed)

    def _mask_changed(self, _):
        # Several VTK notifications can describe one brush stroke or history change.
        # Never copy labelmaps from inside a segmentation modification callback.
        self._mask_pending = True
        self.notify("mask")

    def _mask_stamp(self, sid):
        node = self.segmentation
        segment = node.GetSegmentation().GetSegment(sid)
        if not segment:
            return None
        image = node.GetBinaryLabelmapInternalRepresentation(sid)
        if not image:
            return None
        a = image.GetPointData().GetScalars()
        return (image.GetMTime(), a.GetMTime() if a else 0, segment.GetLabelValue())

    def flush_masks(self, *, force=False, step="mask"):
        """Settle changes at gesture boundaries and before saving, including native undo."""
        if self.closed or not self.segmentation or not (force or self._mask_pending):
            return False
        if not self.segmentation.GetScene() or self.scene.IsClosing():
            return False
        added = removed = 0
        with self.quiet():
            for sid in self._seg_ids:
                stamp = self._mask_stamp(sid)
                if stamp is None:
                    if not self.segmentation.GetSegmentation().GetSegment(sid):
                        continue  # sync() will reject a segment deleted outside this task.
                if self._mask_stamps.get(sid) == stamp and not (self._mask_pending and sid == self.selected):
                    continue
                crop = self.mask(sid)
                a, r = self.mask_changes.update(sid, crop)
                added += a
                removed += r
                self._mask_stamps[sid] = stamp
            self._mask_pending = False
        if added or removed:
            self.activity.voxels(added, removed)
            self.changed("mask", step=step)
            return True
        return False

    def ensure_segment(self, sid):
        self.writable(sid)
        obj = self.instance(sid)
        with self.quiet():
            if not self.segmentation:
                node = self._node("seg", "vtkMRMLSegmentationNode", tr("Instance masks"))
                node.SetReferenceImageGeometryParameterFromVolumeNode(self.volume)
                self._watch_segmentation()
            seg = self.segmentation.GetSegmentation()
            if not seg.GetSegment(sid):
                added = seg.AddEmptySegment(sid, model.caption(self.template, obj), color_of(self.template, obj))
                require(added == sid, tr("Could not create a segmentation"))
                self._seg_ids.add(sid)
                self.persist()
            self.refresh_visibility()
        return self.segmentation

    def _drop_segment(self, sid):
        if sid in self._seg_ids:
            self.segmentation.GetSegmentation().RemoveSegment(sid)
            self._seg_ids.remove(sid)
            self._mask_stamps.pop(sid, None)
            self.activity.voxels(*self.mask_changes.update(sid, None))

    def mask(self, sid):
        if sid not in self._seg_ids:
            return None
        require(self.segmentation and self.segmentation.GetScene()
                and self.segmentation.GetSegmentation().GetSegment(sid), tr("A mask was removed outside MedAnnotator. Check the scene."))
        return masks.get_crop(self.segmentation, sid, self.geometry)

    def set_mask(self, sid, start, data, notify=True):
        self.flush_masks()
        node = self.ensure_segment(sid)
        with self.quiet():
            masks.set_crop(node, sid, self.geometry, start, data)
        self._mask_stamps[sid] = self._mask_stamp(sid)
        if not notify:
            self.mask_changes.load(sid, (start, data))
            return
        # MODE_REPLACE committed this binary crop. Avoid pulling another copy out of VTK.
        crop = tight_crop(start, np.asarray(data, dtype=np.uint8))
        added, removed = self.mask_changes.update(sid, crop)
        if added or removed:
            self.activity.voxels(added, removed)
            self.changed("mask")

    def threshold(self, sid, low, high, largest=False, seed_ijk=None, before_commit=None):
        self.writable(sid)
        box = self.instance(sid)["box"]
        require(box, tr("Draw a box first"))
        crop = threshold_in_box(slicer.util.arrayFromVolume(self.volume), box, low, high, largest, seed_ijk)
        if before_commit:
            before_commit()
        self.set_mask(sid, *crop)
        return int(crop[1].sum())

    def box_from_mask(self, sid):
        crop = self.mask(sid)
        require(crop is not None, tr("Create a mask first"))
        start, data = crop
        hi = [a+n for a, n in zip(start, data.shape[::-1])]
        self.set_box(sid, {"min_ijk": start, "max_ijk_exclusive": hi,
                           "slice_axis": 2 if self.geometry.size[2] == 1 else None})

    def show_layer(self, sid):
        """Display filters are transient and never change instance visibility in the bundle."""
        if self.layer_mode == "selected":
            return sid == self.selected
        if self.layer_mode == "none":
            return False
        if self.layer_mode.startswith("class:"):
            return self.instance(sid)["class_id"] == self.layer_mode[6:]
        return True

    def refresh_visibility(self):
        with self.quiet():
            for role, node in self.nodes.items():
                if not node.GetScene():
                    continue
                parts = role.split(":")
                kind = parts[0]
                if kind == "seg":
                    d = node.GetDisplayNode()
                    d.SetVisibility(self.active)
                    for sid in self._seg_ids:
                        d.SetSegmentVisibility(sid, sid not in self.hidden and self.show_layer(sid))
                    continue
                sid = parts[1] if kind != "curve" and parts[1] != "image" else None
                visible = self.active and sid not in self.hidden
                if kind != "box":
                    visible = visible and self.show_guides
                editable = visible and self.editing and sid not in self.locked and (
                    not sid or sid == self.selected)
                if kind == "box":
                    editable = editable and self.edit_boxes
                d = node.GetDisplayNode()
                d.SetVisibility(visible)
                node.SetLocked(kind == "edge" or not editable)
                if kind == "box":
                    d.SetHandlesInteractive(editable)
                    d.SetFillVisibility(False)
                    d.SetPointLabelsVisibility(False)
                    d.SetOutlineOpacity(1.0 if sid == self.selected else 0.72)

    def rebuild(self):
        with self.quiet():
            ids = {obj["id"] for obj in self.items}
            curves = {c["id"] for c in self.case["curves"]}
            self.locked.intersection_update(ids)
            self.hidden.intersection_update(ids)
            for role in list(self.nodes):
                if role == "seg":
                    continue
                kind, key, *_ = role.split(":")
                if (kind == "curve" and key not in curves) or (
                        kind != "curve" and key != "image" and key not in ids):
                    self._remove(role)
            for obj in self.items:
                self._sync_box(obj)
                self.style_instance(obj)
                self._sync_points(obj["id"])
            self._sync_points(None)
            for c in self.case["curves"]:
                self._sync_curve(c)
            self.refresh_visibility()

    def sync(self):
        """Take a final reading even if a native interaction event was missed."""
        with self.quiet():
            for role, node in list(self.nodes.items()):
                if role not in self.nodes:
                    continue
                require(node.GetScene(), tr("An annotation node was removed outside MedAnnotator. Undo the deletion or reload the bundle."))
                kind, _, key = role.partition(":")
                if kind == "box":
                    self._read_box(key, node)
                elif kind == "points":
                    self._read_points(None if key == "image" else key, node)
                elif kind == "curve":
                    self._read_curve(key, node)
                elif kind == "seg":
                    require(set(node.GetSegmentation().GetSegmentIDs()) == self._seg_ids,
                            tr("Segments were added or removed outside MedAnnotator. Restore the original instances before saving."))

        self.flush_masks(force=True)

    def _update_masks(self):
        for obj in self.items:
            crop = self.mask(obj["id"])
            obj["mask"] = bundle.describe_mask(*crop) if crop is not None else None

    def issues(self):
        self.sync()
        self._update_masks()
        return model.review(self.case)

    def save(self, path, complete=False, *, before_replace=None):
        self.sync()
        self.check_source()
        record = self.activity.prepare(complete, self.mask_changes.net_changed())
        doc = bundle.write_bundle(path, self.case, self.mask, complete, activity=record,
                                  before_replace=before_replace)
        self.activity.committed(record)
        self.case["status"] = doc["status"]
        for obj, saved in zip(self.items, doc["instances"]):
            obj["mask"] = saved["mask"]
        self.path = str(path)
        self.dirty = False
        self.persist()
        self.notify("saved")
        return doc
