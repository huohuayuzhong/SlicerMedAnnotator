"""Slice view tools. Observers exist only while MedAnnotator is entered."""
import math
import traceback

import slicer
import vtk

from .model import require, ValidationError
from .i18n import tr
from .mpr import MPRTools
from .roi import BoxDrag, BoxTags, disable_handle_jump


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


GREY = "vtkMRMLColorTableNodeGrey"
INVERTED_GREY = "vtkMRMLColorTableNodeInvertedGrey"


def invert_grayscale(volume):
    """Swap built-in display tables only. Respect the starting polarity of MONOCHROME1."""
    require(volume and volume.GetImageData() and volume.GetImageData().GetDimensions()[2] == 1,
            tr("Select a single-frame grayscale image."))
    display = volume.GetDisplayNode()
    require(display and display.GetScene(), tr("Display settings are missing for this image."))
    old = display.GetColorNodeID()
    new = {GREY: INVERTED_GREY, INVERTED_GREY: GREY}.get(old)
    require(new, tr("Choose the Grey or InvertedGrey color table before using Invert."))
    scene = display.GetScene()
    require(scene.GetNodeByID(new) and scene.GetNodeByID(old), tr("A grayscale table is missing. The display is unchanged."))
    display.SetAndObserveColorNodeID(new)
    return display, old, new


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
        self.pending = None

    @staticmethod
    def native_window():
        node = slicer.app.applicationLogic().GetInteractionNode()
        return bool(node and node.GetCurrentInteractionMode() in (node.AdjustWindowLevel, node.Place))

    def leave_native_window(self):
        if self.native_window():
            slicer.app.applicationLogic().GetInteractionNode().SwitchToViewTransformMode()

    def window_changed(self, *_):
        ui, s = self.ui, self.ui.session
        if not ui.entered or ui.closing or ui.disposed or not s or s.closed:
            return
        self.pending = self.click = self.swallow = None
        active = self.native_window()
        if active:
            if self.move or self.drag:
                self.cancel()
            if ui.in_editor():
                ui.stop_effect()
            interaction = slicer.app.applicationLogic().GetInteractionNode()
            ui.window_notice.text = (tr("W/L active · Return to annotation") if interaction.GetCurrentInteractionMode()
                                     == interaction.AdjustWindowLevel else tr("Place active · Return to annotation"))
        ui.window_notice.visible = active
        ui.hint_box.visible = not active
        s.editing = not active and not self.mode and not ui.in_editor()
        s.refresh_visibility()
        self.box_tags.schedule()

    def _point_motion(self, w, xy, event, interactor):
        """A single drag can never become a click again, even back at its origin."""
        p = self.pending
        s = self.ui.session
        release = event == "LeftButtonReleaseEvent"
        if release:
            self.pending = None
        if (w != p["widget"] or s is not p["session"] or self.mode != p["mode"]
                or w.mrmlSliceCompositeNode().GetBackgroundVolumeID() != s.volume.GetID()
                or interactor.GetShiftKey() or interactor.GetControlKey() or interactor.GetAltKey()):
            self.pending = None
            return True
        dx, dy = xy[0] - p["xy"][0], xy[1] - p["xy"][1]
        if dx*dx + dy*dy >= 16:
            p["moved"] = True
        if p["moved"]:
            if self.mode == "point" and p["window"]:
                width, level = p["window"]
                sx, sy = p["sensitivity"]
                width, level = max(width * .01, .001, width + dx*sx), level + dy*sy
                window_level(s.volume, width, level)
                if release:
                    self.ui.hint(tr("Width {0:g}  Level {1:g} · Click to place the same point", width, level))
            return True
        if release:
            if self.mode == "point" and (self.ui.point_sid, self.ui.point_key, self.ui.armed_state) != p["target"]:
                return True
            pos = s.geometry.point(self.coords(w, p["xy"], s))
            if self.mode == "point":
                self.ui.commit_point(pos)
            elif self.mode == "seed":
                self.ui.commit_seed(pos)
            else:
                self.add_vertex(pos)
        return True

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
            self.ui.activity_monitor.bind(interactor, self.bindings, w)
            for event in ("LeftButtonPressEvent", "LeftButtonReleaseEvent", "MouseMoveEvent",
                          "RightButtonPressEvent", "RightButtonReleaseEvent", "KeyPressEvent"):
                self._bind(w, interactor, event)
        for index in range(lm.threeDViewCount):
            view = lm.threeDWidget(index).threeDView()
            iren = view.interactor()
            self.ui.activity_monitor.bind(iren, self.bindings)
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
            if consumed and key.endswith("ReleaseEvent"):
                self.ui.activity_monitor.finish_pointer()
            if consumed and caller.GetCommand(tag):
                caller.GetCommand(tag).SetAbortFlag(1)
        tag = interactor.AddObserver(event, handle, 5.0)
        self.bindings.append((interactor, tag))

    def disconnect(self):
        self.ui.activity_monitor.finish_pointer()
        self.cancel()
        self.box_tags.clear()
        for interactor, tag in self.bindings:
            interactor.RemoveObserver(tag)
        self.bindings.clear()

    def cancel(self):
        self.pending = None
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
        self.leave_native_window()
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
        if event == "MouseMoveEvent" and not (self.drag or self.move or self.pending):
            return False
        if self.native_window():
            self.pending = self.click = None
            return False
        if event == "KeyPressEvent":
            key = interactor.GetKeySym()
            if key in ("Shift_L","Shift_R","Alt_L","Alt_R","Control_L","Control_R"):
                self.pending = None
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
        if self.pending and event in ("MouseMoveEvent", "LeftButtonReleaseEvent"):
            return self._point_motion(w, xy, event, interactor)
        if self.move and event in ("MouseMoveEvent", "LeftButtonReleaseEvent"):
            move = self.move
            if (move.widget != w or move.session is not session or
                    w.mrmlSliceCompositeNode().GetBackgroundVolumeID() != session.volume.GetID()):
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
            self.pending = None
            if self.mode and (interactor.GetShiftKey() or interactor.GetControlKey() or interactor.GetAltKey()):
                return False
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
            if w.mrmlSliceCompositeNode().GetBackgroundVolumeID() != session.volume.GetID():
                return False
            if self.mode in ("box2", "box3"):
                pos = session.geometry.point(self.coords(w, xy, session))
                plane = w.mrmlSliceNode().GetSliceToRAS()
                axis = session.geometry.normal_axis([plane.GetElement(i, 2) for i in range(3)])
                self.drag = (w, xy, pos, axis)
                self.preview = RectanglePreview(w, xy)
            else:
                d = session.volume.GetDisplayNode()
                # Scale by the view in device pixels. Bound CT outliers relative
                # to the current window, so a small motion cannot wash out the image.
                sx, sy = interactor.GetSize()
                span = 1.
                if d and self.mode == "point":
                    lo, hi = session.volume.GetImageData().GetScalarRange()
                    span = min(max(hi-lo, 1.), 3 * max(d.GetWindow(), 1.))
                self.pending = dict(widget=w, session=session, mode=self.mode, xy=xy, moved=False,
                                    target=(ui.point_sid, ui.point_key, ui.armed_state) if self.mode == "point" else None,
                                    sensitivity=(span / max(sx, 250), span / max(sy, 250)),
                                    window=(d.GetWindow(), d.GetLevel()) if d else None)
            return True
        if event == "MouseMoveEvent" and self.drag:
            if w == self.drag[0]:
                self.preview.update(xy)
            return True
        if event == "LeftButtonReleaseEvent":
            if self.drag:
                widget, start, pos, axis = self.drag
                self._end_drag()
                if w != widget or w.mrmlSliceCompositeNode().GetBackgroundVolumeID() != session.volume.GetID():
                    self.cancel()
                    return True
                require(all(abs(a-b) >= 3 for a, b in zip(start, xy)),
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
            return False
        return False

    def _pick(self, w, xy, session):
        if w.mrmlSliceCompositeNode().GetBackgroundVolumeID() == session.volume.GetID():
            sid = session.hit(self.coords(w, xy, session))
            if sid and sid != session.selected:
                session.select(sid)
