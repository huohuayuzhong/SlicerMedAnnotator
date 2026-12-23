"""Smoke-test opt-in registration using a fresh Slicer --testing profile only.

Pass --additional-module-paths MedAnnotator with this script first.
Reopen with --testing --keep-temporary-settings and this script, omitting the
module argument and setting MA_TEST_REOPEN=1. Never use in a working session.
"""
import os
from pathlib import Path
import runpy
import sys
import tempfile
import traceback

import qt
import slicer


def record(*args):
    print(*args, file=log, flush=True)


def check_dialog(api, accept):
    seen = []

    def answer():
        box = slicer.app.activeModalWidget()
        if not box or not box.windowTitle.startswith("MedAnnotator"):
            return
        seen.append(box.text)
        record(box.text)
        if box.button(qt.QMessageBox.Yes):
            button = qt.QMessageBox.Yes if accept else qt.QMessageBox.No
        else:
            button = qt.QMessageBox.Ok
        box.button(button).click()

    timer = qt.QTimer()
    timer.connect("timeout()", answer)
    timer.start(120)
    try:
        os.environ["MA_MODE"] = "add"
        api["open_medannotator"]()
    finally:
        timer.stop()
    return seen


def check():
    record(slicer.app.applicationVersion, settings.fileName(), repr(settings.value(key)))
    slicer.util.mainWindow().hide()
    assert Path(slicer.modules.medannotator.path).resolve() == folder / "MedAnnotator.py"
    api = runpy.run_path(str(root / "tools" / "start.py"))
    earlier = [] if empty else ["lib"]
    if reopen:
        first = api["module_paths"](settings)
        assert len(first) == len(earlier) + 1 and first[:-1] == earlier
        assert len(check_dialog(api, True)) == 1
        assert api["module_paths"](settings) == first
        assert slicer.modules.medannotator.widgetRepresentation().self().workbench.entered
        record("Reloaded without a module argument. No duplicates.")
        return
    # Registration should never alter the real profile, other paths or developer mode.
    assert not api["module_paths"](settings)
    original = slicer.app.userSettings().value("Developer/DeveloperMode")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "Config"
        api["remember_slicer"](target)
        assert (target / "slicer-path.txt").read_text(encoding="utf-8") == str(
            Path(slicer.app.slicerHome).resolve() / "Slicer.exe")
        record("Path cache OK")
        # A second installed copy must be left alone, even when the user clicks Yes.
        (target / "MedAnnotator.py").touch()
        settings.setValue(key, target.as_posix())
        settings.sync()
        assert len(check_dialog(api, True)) == 1
        assert api["module_paths"](settings) == [target.as_posix()]
        record("Other copy protected")
    if empty:
        settings.remove(key)
    else:
        settings.setValue(key, earlier[0])
    settings.sync()
    assert len(check_dialog(api, False)) == 1
    assert api["module_paths"](settings) == earlier
    record("Cancel preserved paths")
    assert len(check_dialog(api, True)) == 2
    paths = api["module_paths"](settings)
    record(repr(paths))
    assert len(paths) == len(earlier) + 1 and paths[:-1] == earlier
    assert Path(slicer.app.toSlicerHomeAbsolutePath(paths[-1])).resolve() == folder
    assert slicer.app.userSettings().value("Developer/DeveloperMode") == original
    assert len(check_dialog(api, True)) == 1
    assert api["module_paths"](settings) == paths


if __name__ == "__main__":
    if not slicer.app.testingEnabled():
        raise RuntimeError("Run in a new --testing process.")
    root = Path(__file__).resolve().parents[1]
    folder = root / "MedAnnotator"
    settings = slicer.app.revisionUserSettings()
    key = "Modules/AdditionalPaths"
    reopen = os.environ.get("MA_TEST_REOPEN") == "1"
    empty = os.environ.get("MA_TEST_EMPTY") == "1"
    log = (root / ("reopen-result.txt" if reopen else "register-result.txt")).open("w", encoding="utf-8")


    try:
        check()
        record("PASS")
        rc = 0
    except BaseException:
        record(traceback.format_exc())
        rc = 1
    log.close()
    sys.exit(rc)
