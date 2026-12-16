"""Template landmarks and free polylines rendered with native Markups."""
import uuid
import vtk
import slicer
from . import model
from .model import require

from .i18n import tr, template_view

POINT_COLOR = (1.0, 0.76, 0.16)
EDGE_COLOR = (0.14, 0.90, 0.86)
CURVE_COLOR = (0.99, 0.50, 0.28)


def position(node, index):
    p = [0.0]*3
    node.GetNthControlPointPositionWorld(index, p)
    return p


def set_color(node, rgb):
    d = node.GetDisplayNode()
    d.SetColor(*rgb)
    d.SetSelectedColor(*rgb)
    d.SetActiveColor(1.0, 1.0, 0.45)


def set_vertices(node, vertices):
    with slicer.util.NodeModify(node):
        while node.GetNumberOfControlPoints() > len(vertices):
            node.RemoveNthControlPoint(node.GetNumberOfControlPoints()-1)
        for i, ras in enumerate(vertices):
            if i < node.GetNumberOfControlPoints():
                node.SetNthControlPointPositionWorld(i, ras)
            else:
                node.AddControlPointWorld(vtk.vtkVector3d(*ras))


class Guides:
    def point_group(self, sid=None):
        if sid:
            return template_view(self.template).get("instance_landmarks", model.EMPTY_LANDMARKS), self.instance(sid)["points"]
        return template_view(self.template)["landmarks"], self.case["points"]

    def point_values(self, sid=None):
        return self.instance(sid)["values"] if sid else self.case["image_values"]

    def point_fields(self, sid=None):
        t = template_view(self.template)
        fields = model.applicable_fields(t, self.instance(sid)["class_id"]) if sid else t["image_fields"]
        return model.status_fields(self.point_group(sid)[0], fields)

    def point_missing(self, sid=None):
        return model.missing(*self.point_group(sid), self.point_fields(sid), self.point_values(sid))

    def pending_image_fields(self):
        linked = {f["id"] for f in self.point_fields().values()}
        return [f for f in self.template["image_fields"] if f.get("required")
                and f["id"] not in linked and f["id"] not in self.case["image_values"]]

    def set_point(self, sid, key, ijk, status=None):
        self.writable(sid)
        spec, points = self.point_group(sid)
        require(any(p["id"] == key for p in spec["points"]), tr("Unknown landmark in this template"))
        value = self.geometry.point(ijk) if ijk is not None else None
        field = self.point_fields(sid).get(key)
        values = self.point_values(sid)
        before = values.get(field["id"]) if field else None
        if field and value is not None and status is None:
            status = before if before in model.LOCATED else "visible"
        if status is not None:
            require(field and status in model.POINT_STATES and
                    ((status in model.LOCATED) == (value is not None)),
                    tr("The landmark status and coordinates disagree."))
        if points.get(key) == value and status == before:
            return
        self.remember()
        if field:
            if status is None:
                values.pop(field["id"], None)
            else:
                values[field["id"]] = status
        if value is None:
            points.pop(key, None)
        else:
            points[key] = value
        self._sync_points(sid)
        self.refresh_visibility()
        self.changed("points")

    def _sync_points(self, sid):
        spec, points = self.point_group(sid)
        role = "points:"+(sid or "image")
        with self.quiet():
            if not points:
                self._remove(role)
            else:
                node = self._node(role, "vtkMRMLMarkupsFiducialNode", tr("Landmarks") if not sid
                                  else tr("Landmark ")+model.caption(self.template, self.instance(sid)))
                set_color(node, POINT_COLOR)
                d = node.GetDisplayNode()
                d.SetPointLabelsVisibility(True)
                d.SetGlyphScale(1.9)
                numbers = {p["id"]: i+1 for i, p in enumerate(spec["points"])}
                defined = [p for p in spec["points"] if p["id"] in points]
                set_vertices(node, [self.geometry.ras(points[p["id"]]) for p in defined])
                linked = self.point_fields(sid)
                values = self.point_values(sid)
                for i, p in enumerate(defined):
                    # VTK's default OpenGL text font may not include CJK glyphs.
                    field = linked.get(p["id"])
                    estimated = field and values.get(field["id"]) == "estimated"
                    node.SetNthControlPointLabel(i, f"P{numbers[p['id']]}" + ("?" if estimated else ""))
                    node.SetNthControlPointDescription(i, p["id"])
                if role not in self._events:
                    for event in (node.PointEndInteractionEvent, node.PointRemovedEvent):
                        self._watch(role, node, event, lambda n: self._read_points(sid, n))
                    self._watch(role, node, node.PointModifiedEvent, lambda n: self._preview_edges(sid, n))
            self._sync_edges(sid, spec, points)

    def _preview_edges(self, sid, node):
        spec, _ = self.point_group(sid)
        if not spec["edges"]:
            return
        new = {node.GetNthControlPointDescription(i): self.geometry.ijk(position(node, i))
               for i in range(node.GetNumberOfControlPoints())}
        self._sync_edges(sid, spec, new, preview=True)

    def _read_points(self, sid, node):
        if sid in self.locked or sid in self.hidden:
            self._sync_points(sid)
            return
        require(not node.GetParentTransformNode(), tr("Remove the extra transform from the landmark"))
        spec, points = self.point_group(sid)
        names = {p["id"] for p in spec["points"]}
        linked = self.point_fields(sid)
        updated = {}
        clamped = False
        for i in range(node.GetNumberOfControlPoints()):
            if node.GetNthControlPointPositionStatus(i) != node.PositionDefined:
                continue
            key = node.GetNthControlPointDescription(i)
            require(key in names and key not in updated, tr("Unknown landmark. Place points using the landmark list."))
            raw = self.geometry.ijk(position(node, i))
            if key in linked and not self.geometry.inside(raw):
                # A drag outside the image is never a reason to invent a border coordinate.
                self._sync_points(sid)
                raise model.ValidationError(tr("Off-image move undone. Choose Out of view to omit the coordinate."))
            clamped = clamped or not self.geometry.inside(raw) or any(
                n == 1 and abs(q) > 1e-5 for n, q in zip(self.geometry.size, raw))
            updated[key] = self.geometry.point(raw, clip=True)
        if updated != points:
            self.remember()
            # Native Markups deletion clears the decision, not just the coordinate.
            values = self.point_values(sid)
            for key in points.keys() - updated.keys():
                if key in linked:
                    values.pop(linked[key]["id"], None)
            points.clear()
            points.update(updated)
            self._sync_edges(sid, spec, points)
            self.changed("points")
        if clamped:
            self._sync_points(sid)

    def _sync_edges(self, sid, spec, points, preview=False):
        for i, (a, b) in enumerate(spec["edges"]):
            role = f"edge:{sid or 'image'}:{i}"
            if a not in points or b not in points:
                if not preview and role in self.nodes:
                    self._remove(role)
                continue
            if preview and role not in self.nodes:
                continue
            node = self._node(role, "vtkMRMLMarkupsLineNode", tr("Link {0}–{1}", a, b))
            if not preview:
                set_color(node, EDGE_COLOR)
                node.SetLocked(True)
                d = node.GetDisplayNode()
                d.SetGlyphScale(0.1)
                d.SetLineThickness(0.35)
                d.SetUseGlyphScale(False)
                d.SetGlyphSize(0.15)
                d.SetCurveLineSizeMode(d.UseLineDiameter)
                d.SetLineDiameter(max(0.5, min(self.geometry.spacing[:2])*2.3))
            set_vertices(node, [self.geometry.ras(points[a]), self.geometry.ras(points[b])])

    def curve(self, uid):
        for c in self.case["curves"]:
            if c["id"] == uid:
                return c
        raise model.ValidationError(tr("Select a path"))

    def add_curve(self, name, vertices):
        require(len(self.case["curves"]) < model.MAX_CURVES, tr("Path limit reached"))
        require(2 <= len(vertices) <= 10000, tr("A path must have 2 to 10,000 points"))
        pts = [self.geometry.point(q) for q in vertices]
        require(any(p != pts[0] for p in pts[1:]), tr("Choose at least two distinct positions"))
        name = name.strip() or tr("Path {0}", len(self.case['curves'])+1)
        require(len(name) <= 80, tr("A path name can have up to 80 characters"))
        self.remember()
        curve = {"id": uuid.uuid4().hex, "name": name, "points_ijk": pts}
        self.case["curves"].append(curve)
        self._sync_curve(curve)
        self.refresh_visibility()
        self.changed("curves")
        return curve

    def delete_curve(self, uid):
        c = self.curve(uid)
        self.remember()
        self._remove("curve:"+uid)
        self.case["curves"].remove(c)
        self.changed("curves")

    def _sync_curve(self, curve):
        uid = curve["id"]
        role = "curve:"+uid
        with self.quiet():
            node = self._node(role, "vtkMRMLMarkupsCurveNode", curve["name"])
            node.SetCurveTypeToLinear()
            node.GetDisplayNode().SetGlyphScale(1.2)
            node.GetDisplayNode().SetLineThickness(0.32)
            set_color(node, CURVE_COLOR)
            set_vertices(node, [self.geometry.ras(q) for q in curve["points_ijk"]])
            if role not in self._events:
                for event in (node.PointEndInteractionEvent, node.PointRemovedEvent):
                    self._watch(role, node, event, lambda n: self._read_curve(uid, n))

    def _read_curve(self, uid, node):
        curve = self.curve(uid)
        require(not node.GetParentTransformNode(), tr("Remove the extra transform from the path"))
        pts = [self.geometry.point(self.geometry.ijk(position(node, i)), clip=True)
               for i in range(node.GetNumberOfControlPoints())
               if node.GetNthControlPointPositionStatus(i) == node.PositionDefined]
        if len(pts) < 2 or all(p == pts[0] for p in pts[1:]):
            self._sync_curve(curve)
            return
        if curve["points_ijk"] != pts:
            self.remember()
            curve["points_ijk"] = pts
            self._sync_curve(curve)
            self.changed("curves")
