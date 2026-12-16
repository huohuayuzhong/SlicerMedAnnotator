"""Smoke test the extracted tree using Start-MedAnnotator.cmd --check."""
from pathlib import Path
import sys
import traceback

import slicer

ROOT = Path(__file__).resolve().parents[1]


def verify(log):
    if not slicer.app.testingEnabled() or slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
        raise RuntimeError("Run in an isolated Slicer --testing instance with an empty scene.")
    import zipfile
    from MedAnnotatorLib import __version__, bundle, demo, i18n, model

    module = slicer.modules.medannotator
    root = Path(module.path).resolve().parent
    if root != (ROOT / "MedAnnotator").resolve():
        raise RuntimeError("A different copy is active. Remove duplicate module paths.")
    print("MedAnnotator", __version__, "Slicer", slicer.app.applicationVersion, file=log)
    resources = root / "Resources"
    templates = [model.read_template(p) for p in sorted((resources / "Templates").glob("*.json"))]
    if len(templates) < 7:
        raise RuntimeError("Missing templates")
    for key in demo.CASES:
        path = resources / "Examples" / (key + bundle.SUFFIX)
        with zipfile.ZipFile(path) as archive:
            if archive.testzip():
                raise ValueError(key)
        with bundle.Bundle(path) as reader:
            reader.verify()
    slicer.util.mainWindow().hide()
    slicer.util.selectModule("MedAnnotator")
    ui = module.widgetRepresentation().self().workbench
    ui.open_lesson("CT", True)
    for lang in ("en", "zh"):
        if i18n.language() != lang:
            ui.toggle_language()
        for name in ("reference.html", "quickstart.html", "format.html"):
            page = Path(ui.manual_url(name).toLocalFile())
            if not page.is_file() or page.parent.name != lang:
                raise FileNotFoundError(name)
        if len(ui.session.items) != 2 or ui.session.issues():
            raise RuntimeError("Invalid example")
    print("PASS / 已通过", file=log)


code = 1
with (ROOT / "MedAnnotator-check.txt").open("w", encoding="utf-8") as log:
    try:
        verify(log)
        code = 0
    except Exception:
        traceback.print_exc(file=log)
sys.exit(code)
