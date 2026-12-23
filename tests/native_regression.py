"""Run existing slice UI checks in a dedicated Slicer --no-main-window process.
Uses real Slicer views. It does not simulate OS navigation or the global module picker.
"""

import sys
import tempfile
import traceback
import unittest
from unittest.mock import patch

import qt
import slicer
import slicer_ui
import native_feedback
from MedAnnotatorLib import widgets
from MedAnnotatorLib.workbench import Workbench


class OffscreenDialogs:
    """Host modal forms under an invisible test window; never expose a desktop dialog."""

    def __init__(self, parent):
        self.parent = parent
        self.created = []

    def __getattr__(self, name):
        return getattr(qt, name)

    def prepare(self, d):
        d.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        self.created.append(d)
        return d

    def QDialog(self, parent):
        return self.prepare(qt.QDialog(parent or self.parent))

    class Message:
        def __init__(self, owner):
            self.owner = owner

        def __getattr__(self, name):
            return getattr(qt.QMessageBox, name)

        def __call__(self, parent):
            return self.owner.prepare(qt.QMessageBox(parent or self.owner.parent))

    @property
    def QMessageBox(self):
        return self.Message(self)


class OffscreenTests(slicer_ui.WorkbenchTests):
    __unittest_skip__ = False
    __unittest_skip_why__ = ""

    @classmethod
    def setUpClass(cls):
        if not slicer.app.testingEnabled() or slicer.util.mainWindow():
            raise unittest.SkipTest("Dedicated Slicer --testing --no-main-window required")
        if (slicer_ui.WORK / "capture-enabled").exists():
            raise RuntimeError("Disable main-window screenshots before running hidden tests")
        cls.temp = tempfile.TemporaryDirectory()
        cls.log = (slicer_ui.WORK / "native-ui.txt").open("w", encoding="utf8", buffering=1)
        cls.modals = []
        cls.exceptions = []

        def trace(*args):
            text = "".join(traceback.format_exception(*args))
            cls.exceptions.append(text)
            print(text, file=cls.log)

        cls.old_hook, sys.excepthook = sys.excepthook, trace
        native_feedback.SliceTests.setUpClass.__func__(cls)
        cls.main = cls.host
        cls.dialogs = OffscreenDialogs(cls.host)
        cls.patcher = patch.object(widgets, "qt", cls.dialogs)
        cls.patcher.start()

        def close_unhandled():
            d = qt.QApplication.activeModalWidget()
            if d:
                cls.modals.append((d.windowTitle, getattr(d, "text", "")))
                d.reject()

        cls.timer = qt.QTimer()
        cls.timer.connect("timeout()", close_unhandled)
        cls.timer.start(280)
        cls.ui = Workbench(cls.form)
        cls.ui.enter()
        slicer_ui.events()

    @classmethod
    def tearDownClass(cls):
        cls.timer.stop()
        cls.ui.cleanup()
        cls.host.hide()
        cls.patcher.stop()
        for w in cls.dialogs.created:
            try:
                w.deleteLater()
            except (RuntimeError, ValueError):
                pass
        qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.DeferredDelete)
        cls.temp.cleanup()
        cls.log.close()
        sys.excepthook = cls.old_hook

    @unittest.skip("Needs the global module picker")
    def test_03_template_and_lifecycle(self):
        pass

    @unittest.skip("Needs the main-window DICOM browser")
    def test_11_dicom_browser_opens(self):
        pass

    def test_22_embedded_effect_button_hints(self):
        # AutoCompleteEffect obtains its cursor through mainWindow().cursor.
        with patch.object(slicer.util, "mainWindow", return_value=self.host):
            super().test_22_embedded_effect_button_hints()

    @unittest.skip("Native system tooltip window intentionally excluded")
    def test_21_tooltips_and_selectable_contact(self):
        pass
