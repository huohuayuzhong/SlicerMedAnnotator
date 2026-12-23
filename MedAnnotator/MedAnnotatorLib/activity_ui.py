"""Count workbench commands and view gestures without global input hooks or event logs."""
from functools import wraps

import qt
import slicer


def command(fn):
    """A command counts once unless its underlying edit or selection has already counted."""
    @wraps(fn)
    def perform(self, *args, **kwargs):
        ui = getattr(self, "ui", self)
        s = ui.session
        automatic = kwargs.pop("_automatic", False)
        if (automatic or not s or s.closed or not ui.entered or ui.refreshing or ui.closing
                or getattr(ui, "_in_command", False)):
            return fn(self, *args, **kwargs)
        ui.activity_monitor.finish_pointer()
        before = s.activity.total_steps
        s.activity.touch()
        ui._in_command = True
        try:
            return fn(self, *args, **kwargs)
        finally:
            ui._in_command = False
            if ui.session is s and not s.closed and before == s.activity.total_steps:
                s.activity.auxiliary()
    return perform


class ActivityMonitor(qt.QObject):
    """Foreground belongs to one selected task. View observers belong to SliceTools."""

    def __init__(self, ui):
        qt.QObject.__init__(self)
        self.ui = ui
        self.current = None
        self.pointer = None
        self.window = None
        self.release = qt.QTimer(ui.frame)
        self.release.setSingleShot(True)
        self.release.connect("timeout()", self.finish_pointer)
        self.timer = qt.QTimer(ui.frame)
        self.timer.connect("timeout()", self.refresh)

    def enter(self):
        self.window = slicer.util.mainWindow()
        if self.window:
            self.window.installEventFilter(self)
            self.timer.start(500)
        self.refresh()

    def exit(self):
        self.timer.stop()
        if self.window:
            self.window.removeEventFilter(self)
            self.window = None
        self.pause()

    def eventFilter(self, obj, event):
        if event.type() in (qt.QEvent.WindowDeactivate, qt.QEvent.Hide):
            self.ui.tools.pending = self.ui.tools.click = None
            if self.ui.tools.move or self.ui.tools.drag:
                self.ui.tools.cancel()
            if self.current:
                self.current.foreground(False)
                if self.pointer:
                    self.release.start(0)
        elif event.type() == qt.QEvent.WindowActivate:
            self.refresh()
        return False

    def pause(self):
        self.finish_pointer()
        if self.current:
            self.current.foreground(False)
            self.current = None

    def refresh(self):
        ui = self.ui
        s = ui.session
        current = (s.activity if s and s.active and not s.closed and ui.entered
                   and not ui.closing and not ui.disposed else None)
        if current is not self.current:
            self.pause()
            self.current = current
        if current:
            ui.refresh_activity_tip()
            dicom = ui.lm and ui.lm.layout == slicer.vtkMRMLLayoutNode.SlicerLayoutDicomBrowserView
            current.foreground(bool(self.window and self.window.visible and not dicom
                                    and qt.QApplication.activeWindow() == self.window))

    def tab(self, index):
        if index >= 0:
            self.control()

    def control(self):
        if self.current and not self.ui.refreshing and not self.ui.closing:
            self.finish_pointer()
            self.current.auxiliary()

    def finish_pointer(self):
        self.release.stop()
        s, self.pointer = self.pointer, None
        if not s:
            return
        try:
            if not self.ui.closing and not s.closed:
                s.flush_masks()
        except Exception as exc:
            # Let the normal save-time validation report malformed native segmentations.
            self.ui.hint(str(exc), True)
        finally:
            s.activity.gesture_end()

    def bind(self, interactor, bindings, view=None):
        """Watch input boundaries before the Slicer editor may consume the event."""
        def observe(_caller, event):
            ui = self.ui
            s = ui.session
            if not s or s.closed or not s.active or not ui.entered or ui.closing:
                return
            if event.endswith("ReleaseEvent"):
                if self.pointer:
                    self.pointer.activity.touch()
                    # Native Markups/Segment Editor commit after high-priority observers.
                    self.release.start(0)
                return
            if event == "MouseMoveEvent":
                if self.pointer:
                    self.pointer.activity.touch()
                return
            if event.startswith("MouseWheel") or event == "MiddleButtonPressEvent":
                ui.tools.pending = None
                ui.tools.click = None
            self.finish_pointer()
            if view and view.mrmlSliceCompositeNode().GetBackgroundVolumeID() != s.volume.GetID():
                return
            if event.startswith("MouseWheel"):
                s.activity.wheel(id(interactor))
            else:
                if s._mask_pending:
                    s.flush_masks()
                self.pointer = s
                s.activity.gesture_start()

        for event in ("LeftButtonPressEvent", "LeftButtonReleaseEvent", "MiddleButtonPressEvent",
                      "MiddleButtonReleaseEvent", "RightButtonPressEvent", "RightButtonReleaseEvent",
                      "MouseWheelForwardEvent", "MouseWheelBackwardEvent", "MouseMoveEvent"):
            bindings.append((interactor, interactor.AddObserver(event, observe, 8.0)))
