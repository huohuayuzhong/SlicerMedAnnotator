"""Exercise a previously installed package using its registered module path."""
import os
from pathlib import Path
import sys
import traceback

import slicer


def verify(log):
    folder = Path(os.environ["MEDANNOTATOR_INSTALLED_DIR"]).resolve()
    module = slicer.modules.medannotator
    if Path(module.path).resolve().parent != folder:
        raise RuntimeError("An unexpected copy of MedAnnotator was loaded")
    slicer.util.mainWindow().hide()
    slicer.util.selectModule("MedAnnotator")
    from MedAnnotator import MedAnnotatorTest
    from MedAnnotatorLib import __version__, demo, i18n, widgets
    from MedAnnotatorLib import model
    if Path(model.__file__).resolve().parent.parent != folder:
        raise RuntimeError("The installed library was shadowed by a source copy")

    def fail(error):
        raise error
    widgets.report = fail
    MedAnnotatorTest().runTest()
    print("Slicer", slicer.app.applicationVersion, "MedAnnotator", __version__, "self-test OK", file=log)
    ui = module.widgetRepresentation().self().workbench
    from MedAnnotatorLib.template_editor import TemplateEditor
    sample = model.read_template(folder / "Resources" / "Templates" / "05_leg.json")
    editor = TemplateEditor(sample)
    editor.enable_states("landmarks")
    with_states = editor.validate()
    editor.dialog.deleteLater()
    if len(model.status_fields(with_states["landmarks"], with_states["image_fields"])) != 6:
        raise RuntimeError("The installed editor could not enable landmark status fields")
    print("Installed point status editor OK", file=log)
    for lang in ("en", "zh"):
        if i18n.language() != lang:
            ui.toggle_language()
        for name in ("quickstart", "reference", "format"):
            page = Path(ui.manual_url(name + ".html").toLocalFile())
            if page != folder / "Resources" / "Help" / lang / (name + ".html") or not page.is_file():
                raise FileNotFoundError(name)
        for key in demo.CASES:
            slicer.mrmlScene.Clear(0)
            slicer.app.processEvents()
            ui.open_lesson(key, True)
            slicer.app.processEvents()
            count = len(ui.session.issues())
            if count != int(key == "DRDraft"):
                raise RuntimeError(f"Unexpected issue count for {key}")
        print(lang, "3 guides and 7 practice cases OK", file=log, flush=True)
    print("PASS", file=log)


if not slicer.app.testingEnabled() or slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
    raise RuntimeError("Run in an empty, dedicated Slicer --testing instance.")
rc = 1
with Path("installed-result.txt").open("x", encoding="utf-8") as output:
    try:
        verify(output)
        rc = 0
    except Exception:
        traceback.print_exc(file=output)
sys.exit(rc)
