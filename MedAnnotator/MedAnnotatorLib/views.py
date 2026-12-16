"""Slice view tools. Observers exist only while MedAnnotator is entered."""
import math
import traceback

import slicer
import vtk

from .model import require, ValidationError
from .mpr import MPRTools
from .roi import BoxDrag, BoxTags, disable_handle_jump

from .i18n import tr


def show_volume(volume, fit=True, layout=None):
    lm = slicer.app.layoutManager()
    if not lm:
        return
    single = volume.GetImageData().GetDimensions()[2] == 1
    if layout is not None:
        lm.setLayout(layout)
    elif single:
        lm.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutOneUpRedSliceView)
    elif lm.layout in (slicer.vtkMRMLLayoutNode.SlicerLayoutOneUpRedSliceView,
                       slicer.vtkMRMLLayoutNode.SlicerLayoutDicomBrowserView):
        lm.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    if fit:
        for name in lm.sliceViewNames():
            w = lm.sliceWidget(name)
            if w and name in ("Red", "Yellow", "Green"):
                w.mrmlSliceNode().SetOrientation({"Red": "Axial", "Green": "Coronal",
                                                  "Yellow": "Sagittal"}[name])
    slicer.util.setSliceViewerLayers(background=volume, foreground=None, label=None,
                                     fit=fit, rotateToVolumePlane=fit)
    if fit:
        slicer.util.resetSliceViews()


def show_dicom():
    widget = slicer.modules.dicom.widgetRepresentation().self()
    widget.onOpenBrowserWidget()


def jump(geometry, ijk, centered=False):
    if slicer.app.layoutManager():
        slicer.modules.markups.logic().JumpSlicesToLocation(*geometry.ras(ijk), centered)


def window_level(volume, width=None, level=None):
    require(volume and volume.GetImageData(), tr("Select an image first"))
    d = volume.GetDisplayNode()
    if not d:
        volume.CreateDefaultDisplayNodes()
        d = volume.GetDisplayNode()
    with slicer.util.NodeModify(d):
        if width is None:
            d.AutoWindowLevelOn()
        else:
            require(width > 0 and math.isfinite(width) and math.isfinite(level), tr("Width must be greater than zero"))
            d.AutoWindowLevelOff()
            d.SetWindowLevel(width, level)


class RectanglePreview:
    """Display-space rubber band. No temporary annotations in the MRML scene."""
    def __init__(self, widget, start):
        self.view = widget.sliceView()
        self.renderer = self.view.renderWindow().GetRenderers().GetFirstRenderer()
        self.start = start
        self.points = vtk.vtkPoints()
        self.points.SetNumberOfPoints(4)
        lines = vtk.vtkCellArray()
        lines.InsertNextCell(5)
        for p in (0, 1, 2, 3, 0):
            lines.InsertCellPoint(p)
        poly = vtk.vtkPolyData()
        poly.SetPoints(self.points)
        poly.SetLines(lines)
        mapper = vtk.vtkPolyDataMapper2D()
        mapper.SetInputData(poly)
        self.actor = vtk.vtkActor2D()
        self.actor.SetMapper(mapper)
        self.actor.GetProperty().SetColor(1, 0.82, 0.24)
        self.actor.GetProperty().SetLineWidth(2.0)
        self.renderer.AddActor2D(self.actor)
        self.update(start)

    def update(self, xy):
        x, y = self.start
        a, b = xy
        for i, p in enumerate(((x, y), (a, y), (a, b), (x, b))):
            self.points.SetPoint(i, *p, 0)
        self.points.Modified()
        self.view.scheduleRender()

    def close(self):
        self.renderer.RemoveActor2D(self.actor)
        self.view.scheduleRender()


class SliceTools:
    def __init__(self, ui):
        self.ui = ui
        self.bindings = []
        self.mpr = MPRTools(ui)
        self.box_tags = BoxTags(ui)
        self.move = None
        self.mode = ""
        self.drag = None
        self.preview = None
        self.line = None
        self.vertices = []
        self.click = None
        self.swallow = None

    def connect(self):
        self.disconnect()
        lm = slicer.app.layoutManager()
        if not lm:
            return
        for name in lm.sliceViewNames():
            w = lm.sliceWidget(name)
            if not w:
                continue
            self.box_tags.attach(w)
            interactor = w.sliceView().interactor()
            for event in ("LeftButtonPressEvent", "LeftButtonReleaseEvent", "MouseMoveEvent",
                          "RightButtonPressEvent", "RightButtonReleaseEvent", "KeyPressEvent"):
                self._bind(w, interactor, event)
        for index in range(lm.threeDViewCount):
            view = lm.threeDWidget(index).threeDView()
            iren = view.interactor()
            tag = iren.AddObserver("LeftButtonPressEvent", lambda *_, v=view: self._disable_jump(v), 5.0)
            self.bindings.append((iren, tag))

    def _disable_jump(self, view):
        s = self.ui.session
        if s and not s.closed and s.active:
            for role, node in s.nodes.items():
                if role.startswith("box:") and node.GetScene():
                    d = node.GetDisplayNode()
                    if d and (d.GetActiveComponentType() or role == "box:" + (s.selected or "")):
                        disable_handle_jump(view, d)

    def _bind(self, widget, interactor, event):
        def handle(caller, key):
            try:
                consumed = self.handle(widget, caller, key)
            except Exception as exc:
                if not isinstance(exc, ValidationError):
                    traceback.print_exc()
                self.cancel()
                self.ui.hint(str(exc), True)
                consumed = True
            if consumed and caller.GetCommand(tag):
                caller.GetCommand(tag).SetAbortFlag(1)
        tag = interactor.AddObserver(event, handle, 5.0)
        self.bindings.append((interactor, tag))

    def disconnect(self):
        self.cancel()
        self.box_tags.clear()
        for interactor, tag in self.bindings:
            interactor.RemoveObserver(tag)
        self.bindings.clear()

    def cancel(self):
        self._end_drag()
        if self.move:
            self.move.cancel()
            self.move = None
            self.box_tags.schedule()
        self.click = self.swallow = None
        if self.line:
            if self.line.GetScene() and not slicer.mrmlScene.IsClosing():
                display = self.line.GetDisplayNode()
                slicer.mrmlScene.RemoveNode(self.line)
                if display and display.GetScene():
                    slicer.mrmlScene.RemoveNode(display)
            self.line = None
        self.vertices = []
        old_mode = self.mode
        self.mode = ""
        if old_mode:
            self.ui.mode_changed()

    def _end_drag(self):
        self.drag = None
        if self.preview:
            self.preview.close()
            self.preview = None

    def start(self, mode):
        self.cancel()
        self.mode = mode
        self.ui.mode_changed()

    def add_vertex(self, ijk):
        if not self.line:
            self.line = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", tr("Path preview"))
            self.line.SetSaveWithScene(False)
            self.line.SetCurveTypeToLinear()
            self.line.SetLocked(True)
            self.line.CreateDefaultDisplayNodes()
            d = self.line.GetDisplayNode()
            d.SetPointLabelsVisibility(False)
            d.SetPropertiesLabelVisibility(False)
            d.SetSelectedColor(1.0, 0.75, 0.13)
        self.vertices.append(ijk)
        self.line.AddControlPointWorld(vtk.vtkVector3d(*self.ui.session.geometry.ras(ijk)))
        self.ui.hint(tr("{0} points  ·  Right-click to finish, Backspace to undo, Esc to cancel", len(self.vertices)))

    def finish_line(self):
        require(len(self.vertices) >= 2, tr("Place at least two distinct points"))
        vertices = list(self.vertices)
        self.ui.commit_curve(vertices)
        self.cancel()

    @staticmethod
    def coords(w, xy, session):
        node = w.mrmlSliceNode()
        require(w.mrmlSliceCompositeNode().GetBackgroundVolumeID() == session.volume.GetID(),
                tr("This view shows a different image. Click Fit first."))
        m = node.GetXYToRAS()
        ras = m.MultiplyPoint((xy[0], xy[1], 0, 1))
        return session.geometry.ijk(ras[:3])

    def handle(self, w, interactor, event):
        ui, session = self.ui, self.ui.session
        if not session or session.closed or not ui.entered or ui.in_editor():
            return False
        if event == "MouseMoveEvent" and not (self.drag or self.move):
            return False
        if event == "KeyPressEvent":
            key = interactor.GetKeySym()
            if key == "Escape" and (self.mode or self.move):
                self.cancel()
                ui.hint(tr("Canceled"))
                return True
            if self.mode == "curve" and key == "BackSpace":
                if self.vertices:
                    self.vertices.pop()
                    self.line.RemoveNthControlPoint(len(self.vertices))
                    ui.hint(tr("{0} points  ·  Right-click to finish, Esc to cancel", len(self.vertices)))
                return True
            if self.mode == "curve" and key in ("Return", "KP_Enter"):
                self.finish_line()
                return True
            if not any((interactor.GetControlKey(), interactor.GetAltKey(), interactor.GetShiftKey())):
                return ui.view_key(key)
            return False
        if self.swallow and self.swallow == event:
            self.swallow = None
            return True
        if event == "RightButtonPressEvent" and (self.mode or self.move):
            if self.mode == "curve" and len(self.vertices) >= 2:
                self.finish_line()
            else:
                self.cancel()
                ui.hint(tr("Canceled"))
            self.swallow = "RightButtonReleaseEvent"
            return True
        xy = tuple(interactor.GetEventPosition())
        if self.move and event in ("MouseMoveEvent", "LeftButtonReleaseEvent"):
            move = self.move
            if move.widget != w or move.session is not session:
                self.cancel()
                return True
            move.update(xy, self.coords(w, xy, session))
            if event == "LeftButtonReleaseEvent":
                move.finish()
                self.move = None
                self.box_tags.schedule()
                if not move.moved and not any(move.sides):
                    self._pick(w, xy, session)
            return True
        if event == "LeftButtonPressEvent":
            if not self.mode:
                self.click = None
                if not (interactor.GetShiftKey() or interactor.GetControlKey() or interactor.GetAltKey()):
                    if w.mrmlSliceCompositeNode().GetBackgroundVolumeID() != session.volume.GetID():
                        return False
                    self._disable_jump(w.sliceView())
                    self.move = BoxDrag.begin(w, session, xy, self.coords(w, xy, session))
                    if self.move:
                        self.move.tracker = self.mpr.tracker(w, session)
                        self.box_tags.schedule()
                        return True
                    self.click = (w, xy)
                return False
            ijk = self.coords(w, xy, session)
            pos = session.geometry.point(ijk)
            if self.mode in ("box2", "box3"):
                plane = w.mrmlSliceNode().GetSliceToRAS()
                axis = session.geometry.normal_axis([plane.GetElement(i, 2) for i in range(3)])
                self.drag = (w, xy, pos, axis)
                self.preview = RectanglePreview(w, xy)
            else:
                if self.mode == "point":
                    ui.commit_point(pos)
                elif self.mode == "seed":
                    ui.commit_seed(pos)
                elif self.mode == "curve":
                    self.add_vertex(pos)
                self.swallow = "LeftButtonReleaseEvent"
            return True
        if event == "MouseMoveEvent" and self.drag:
            if w == self.drag[0]:
                self.preview.update(xy)
            return True
        if event == "LeftButtonReleaseEvent":
            if self.drag:
                widget, start, pos, axis = self.drag
                self._end_drag()
                require(w == widget and all(abs(a-b) >= 3 for a, b in zip(start, xy)),
                        tr("Hold the left button and drag a rectangle"))
                end = self.coords(w, xy, session)
                depth = ui.depth_mm() if self.mode == "box3" else None
                box = session.geometry.box_from_drag(pos, end, axis, depth)
                self.cancel()
                ui.commit_box(box)
                return True
            click, self.click = self.click, None
            if click and w == click[0] and max(abs(a-b) for a, b in zip(xy, click[1])) <= 2:
                self._pick(w, xy, session)
            return bool(self.mode)
        return False

    def _pick(self, w, xy, session):
        if w.mrmlSliceCompositeNode().GetBackgroundVolumeID() == session.volume.GetID():
            sid = session.hit(self.coords(w, xy, session))
            if sid and sid != session.selected:
                session.select(sid)
