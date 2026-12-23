"""Generate documentation screenshots using bundled phantoms in Slicer --testing."""
import sys
import traceback
from pathlib import Path

import qt
import slicer

if not slicer.app.testingEnabled() or not slicer.util.mainWindow():
    raise RuntimeError("Use a separate Slicer --testing instance with an empty scene.")
if slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
    raise RuntimeError("Screenshots require a clean scene")

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".work" / "screens"
OUT.mkdir(parents=True, exist_ok=True)


def events(n=5):
    for _ in range(n):
        slicer.app.processEvents()


def snapshot(widget, name, width):
    events()
    raw = widget.grab()
    if raw.width() > width:
        raw = raw.scaledToWidth(width, qt.Qt.SmoothTransformation)
    if not raw.save(str(OUT / (name + ".png"))):
        raise RuntimeError(name)


def capture():
    from MedAnnotatorLib import i18n, demo, widgets
    from MedAnnotatorLib.template_editor import TemplateEditor

    def fail(error):
        raise error
    widgets.report = fail
    main = slicer.util.mainWindow()
    main.hide()
    main.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
    main.resize(1450, 1070)
    main.show()
    slicer.util.selectModule("MedAnnotator")
    ui = slicer.modules.medannotator.widgetRepresentation().self().workbench
    ui.frame.setMinimumWidth(372)
    events()
    for lang in ("en", "zh"):
        if i18n.language() != lang:
            ui.toggle_language()
        events()
        for key, _, anchor in demo.lessons():
            slicer.mrmlScene.Clear(0)
            events()
            ui.open_lesson(key, True)
            events()
            session = ui.session
            if session.items:
                session.select(session.items[0]["id"])
                ui.locate()
                if key == "Axes":
                    ui.refresh_points(session.selected)
            if key in ("DR", "DRBox"):
                ui.single_view()
                if key == "DRBox":
                    ui.multi_button.click()
                    assert ui.multi_button.checked
            elif key == "CT":
                ui.tabs.currentIndex = ui.MASKS
                ui.surface_button.click()
            elif key == "CTBoxes":
                ui.tools.mpr.follow = True
                ui.tools.box_tags.schedule()
            # Leave room for the controls and the second target on the axial view.
            if key in ("CTBoxes", "CT", "Axes"):
                for view in ("Red", "Yellow", "Green"):
                    node = slicer.app.layoutManager().sliceWidget(view).mrmlSliceNode()
                    width, height, depth = node.GetFieldOfView()
                    node.SetFieldOfView(width * 1.19, height * 1.19, depth)
                    node.UpdateMatrices()
            events(10)
            print(lang, key, ui.frame.width, ui.panel.minimumSizeHint.width(), ui.panel.sizeHint.height(),
                  ui.template_pick.currentText, file=log, flush=True)
            for button in slicer.util.findChildren(ui.panel, className="QPushButton"):
                if button.visible and button.text and button.width < button.sizeHint.width() - 2:
                    print("Check", button.text, button.width, button.sizeHint.width(), file=log, flush=True)
            snapshot(main, lang + "-" + anchor, 1450)
            snapshot(ui.frame, lang + "-" + anchor + "-panel", 425)
            if key == "CTBoxes":
                editor = TemplateEditor(session.template)
                editor.dialog.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
                editor.dialog.show()
                tabs = slicer.util.findChildren(editor.dialog, className="QTabWidget")[0]
                tabs.currentIndex = 2
                snapshot(editor.dialog, lang + "-editor", 1050)
                editor.dialog.reject()
                editor.dialog.deleteLater()
            if key == "CT":
                ui.stop_surface()
    main.hide()
    print("PASS", file=log)


status = 1
with (OUT / "screens.txt").open("w", encoding="utf8") as log:
    try:
        capture()
        status = 0
    except Exception:
        traceback.print_exc(file=log)
sys.exit(status)
