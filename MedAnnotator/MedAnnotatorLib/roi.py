"""Slice-only editing and unobtrusive navigation for MedAnnotator detection boxes."""
import numpy as np
import qt
import slicer
import vtk

from .geometry import box_extents, box_grip, outside_position, projected_boxes
from .model import ValidationError
from .mpr import shows_volume
from .widgets import protect

from .i18n import tr


def disable_handle_jump(view, display):
    """Remove the native click binding on this ROI only, including in the 3D view."""
    manager = view.displayableManagerByClassName("vtkMRMLMarkupsDisplayableManager")
    if not manager:
        return
    for widget in (manager.GetWidget(display), manager.GetInteractionWidget(display)):
        if not widget:
            continue
        states = [widget.WidgetStateOnWidget, widget.WidgetStateIdle]
        if hasattr(widget, "WidgetStateOnScaleHandle"):
            states.append(widget.WidgetStateOnScaleHandle)
        for state in states:
            widget.SetEventTranslation(state, slicer.vtkMRMLInteractionEventData.LeftButtonClickEvent,
                                       vtk.vtkEvent.NoModifier, widget.WidgetEventNone)


class BoxDrag:
    """Drag preview in MRML. Only a committed gesture creates a history entry."""
    @classmethod
    def begin(cls, w, s, xy, ijk):
        obj = s.current
        if not obj or not obj["box"] or not s.edit_boxes or not s.editing or not s.active:
            return None
        node = s.nodes.get("box:" + obj["id"])
        if not node or not node.GetScene() or node.GetLocked() or not node.GetDisplayVisibility():
            return None
        b = obj["box"]
        plane = w.mrmlSliceNode().GetSliceToRAS()
        try:
            axis = s.geometry.normal_axis([plane.GetElement(i, 2) for i in range(3)])
        except ValidationError:
            return None
        fov = w.mrmlSliceNode().GetFieldOfView()[0]
        if fov <= 0 or w.sliceView().width <= 0:
            return None
        sides = box_grip(b, ijk, axis, s.geometry.spacing * (w.sliceView().width/fov))
        if sides is None:
            return None
        # A visible landmark or polyline must keep its own mouse interaction.
        if s.show_guides:
            for role, other in s.nodes.items():
                if (role.startswith(("points:", "curve:")) and other.GetScene() and not other.GetLocked()
                        and other.GetDisplayNode().GetActiveComponentType()):
                    return None
        return cls(w, s, node, b, xy, ijk, axis, sides)

    def __init__(self, w, session, node, box, xy, ijk, axis, sides):
        self.widget, self.session, self.node = w, session, node
        self.sid = session.selected
        self.original = self.preview = box
        self.start, self.ijk, self.axis = xy, ijk, axis
        self.sides = sides
        self.moved = False
        self.tracker = None
        self.threshold = max(2, round(2 * w.sliceView().interactor().GetSize()[0] / max(1, w.sliceView().width)))

    def show(self, box):
        self.preview = box
        pose, size = self.session.geometry.pose(box)
        with self.session.quiet(), slicer.util.NodeModify(self.node):
            self.node.SetCenter(pose[:3, 3].tolist())
            if any(self.sides):
                self.node.SetSize(size.tolist())

    def update(self, xy, ijk):
        self.moved |= max(abs(a-b) for a, b in zip(xy, self.start)) > self.threshold
        if self.moved:
            geometry = self.session.geometry
            delta = np.subtract(ijk, self.ijk)
            if any(self.sides):
                box = geometry.resized_box(self.original, delta, self.sides)
            else:
                box = geometry.translated_box(self.original, delta, self.axis)
            if box != self.preview:
                self.show(box)
            if self.tracker:
                self.tracker.update(ijk)

    def cancel(self):
        if (self.preview != self.original and not self.session.closed and not slicer.mrmlScene.IsClosing()
                and self.node.GetScene() and self.session.nodes.get("box:" + self.sid) == self.node):
            self.show(self.original)
        if self.tracker:
            self.tracker.cancel()

    def finish(self):
        if self.session.selected != self.sid or self.session.current["box"] != self.original:
            self.cancel()
        elif self.original != self.preview:
            self.session.set_box(self.sid, self.preview)


class BoxTags:
    """Share a coalesced projection pass between the toolbar and floating locator."""
    def __init__(self, ui):
        self.ui = ui
        self.tags = {}
        self.observers = []
        self.timer = qt.QTimer(ui.frame)
        self.timer.setSingleShot(True)
        self.timer.connect("timeout()", protect(self.refresh))

    def attach(self, w):
        self.ui.tools.mpr.attach(w)
        q = w.sliceView()
        button = qt.QPushButton(q)
        button.objectName = "MedAnnotatorLocateBox"
        button.setFocusPolicy(qt.Qt.NoFocus)
        button.setFont(self.ui.frame.font)
        button.setStyleSheet("""
            QPushButton { background-color:rgba(14,39,43,225); border:1px solid #72dacd;
              color:#ffffff; border-radius:3px; padding:2px 5px; font-size:12px; }
            QPushButton:hover { background-color:#087b71; border-color:white; }
            QPushButton:pressed { background-color:#044c49; }
        """)
        button.toolTip = tr("Center the slices on this box without changing the zoom.")
        button.connect("clicked()", protect(self.ui.locate))
        button.hide()
        self.tags[w.mrmlSliceNode().GetLayoutName()] = (w, button)
        for target in (w.mrmlSliceNode(), w.mrmlSliceCompositeNode()):
            self.observers.append((target, target.AddObserver(vtk.vtkCommand.ModifiedEvent, self.schedule)))
        iren = q.interactor()
        self.observers.append((iren, iren.AddObserver(vtk.vtkCommand.ConfigureEvent, self.schedule)))
        self.schedule()

    def clear(self):
        self.timer.stop()
        self.ui.tools.mpr.clear()
        for target, tag in self.observers:
            target.RemoveObserver(tag)
        self.observers.clear()
        for _, button in self.tags.values():
            button.hide()
            button.deleteLater()
        self.tags.clear()

    def schedule(self, *_):
        if self.tags and not self.timer.isActive():
            self.timer.start(0)

    def refresh(self):
        ui, s = self.ui, self.ui.session
        active = (ui.entered and not ui.closing and not ui.disposed and s and not s.closed and s.active
                  and ui.tabs.currentIndex == ui.INSTANCES and not ui.tools.mode and not ui.tools.move)
        obj = s.current if active and s.selected not in s.hidden else None
        enabled = obj and obj["box"] and s.edit_boxes and s.editing and ui.show_box_tag.checked
        extents = None
        if obj and obj["box"]:
            boxes = [obj["box"]]
            if enabled:
                boxes.extend(o["box"] for o in s.items if o is not obj and o["box"] and o["id"] not in s.hidden)
            extents = box_extents(boxes)
            caption = tr("#{0:02d} Center", obj['number'])
        for name, (w, button) in self.tags.items():
            if not active or not shows_volume(w, s):
                ui.tools.mpr.place(name, None, None)
                button.hide()
                continue
            viewport = (w.sliceView().width, w.sliceView().height)
            rect, others = self.project(s, w, viewport, extents) if extents is not None else (None, ())
            toolbar = ui.tools.mpr.place(name, s, rect)
            if not enabled or rect is None or not self.position(button, viewport, rect, others, caption, toolbar):
                button.hide()

    @staticmethod
    def project(s, w, viewport, extents):
        node = w.mrmlSliceNode()
        dims = node.GetDimensions()
        matrix = slicer.util.arrayFromVTKMatrix(node.GetXYToRAS())
        if min(*dims[:2], *viewport) <= 0:
            return None, ()
        try:
            transform = np.linalg.solve(matrix, s.geometry.matrix)
        except np.linalg.LinAlgError:
            return None, ()
        return projected_boxes(extents, transform, dims, viewport)

    @staticmethod
    def position(button, viewport, rect, others, caption, toolbar):
        if button.text != caption:
            button.text = caption
            button.setFixedSize(button.sizeHint)
        if toolbar:
            others.append(toolbar)
        pos = outside_position(rect, viewport, (button.width, button.height), others)
        if pos is None:
            return False
        if (button.x, button.y) != pos:
            button.move(*pos)
        if not button.visible:
            button.show()
        return True
