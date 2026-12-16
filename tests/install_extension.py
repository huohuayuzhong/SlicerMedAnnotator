"""Install a locally built extension ZIP in an isolated Slicer --testing profile.

Set MEDANNOTATOR_TEST_PACKAGE and run from a new empty scratch directory.
This test never installs into the user's configured extension directory.
"""
import os
from pathlib import Path
import sys
import traceback
import zipfile

import qt
import slicer


def read(obj, name):
    value = getattr(obj, name)
    return value() if callable(value) else value


def check(log):
    package = Path(os.environ["MEDANNOTATOR_TEST_PACKAGE"]).resolve(strict=True)
    if not slicer.app.testingEnabled() or slicer.util.getNodesByClass("vtkMRMLScalarVolumeNode"):
        raise RuntimeError("Use an empty Slicer --testing process.")
    if hasattr(slicer.modules, "medannotator"):
        raise RuntimeError("MedAnnotator is already loaded")
    with zipfile.ZipFile(package) as archive:
        names = archive.namelist()
        if len([n for n in names if n.endswith(".s4ext")]) != 1 or archive.testzip():
            raise ValueError("Invalid extension archive")
        licenses = [n for n in names if n.endswith("/Resources/MedAnnotator/LICENSE.txt")]
        source_license = (Path(__file__).resolve().parents[1] / "LICENSE.txt").read_text(encoding="utf-8")
        if len(licenses) != 1 or archive.read(licenses[0]).decode("utf-8").splitlines() != source_license.splitlines():
            raise ValueError("The extension must include its Apache 2.0 license")
        for name in names:
            if "\\" in name or ":" in name or name.startswith("/") or ".." in name.split("/"):
                raise ValueError("Unsafe entry")
    work = Path.cwd().resolve()
    root = work / "isolated-extensions"
    root.mkdir()
    settings_file = (root / "Test.ini").as_posix()
    settings = qt.QSettings(settings_file, qt.QSettings.IniFormat)
    dest = root / "Extensions"
    settings.setValue("Extensions/InstallPath", dest.as_posix())
    settings.sync()
    manager = slicer.app.extensionsManagerModel()
    if not manager:
        raise RuntimeError("Slicer extension manager is unavailable")
    if hasattr(manager, "setExtensionsSettingsFilePath"):
        manager.setExtensionsSettingsFilePath(settings_file)
    else:
        manager.extensionsSettingsFilePath = settings_file
    if Path(read(manager, "extensionsInstallPath")).resolve() != dest:
        raise RuntimeError("Failed to isolate extension path")
    if Path(read(manager, "extensionsSettingsFilePath")).resolve() != Path(settings_file):
        raise RuntimeError("Failed to isolate extension settings")
    print(slicer.app.applicationVersion, slicer.app.repositoryRevision, package.name, file=log, flush=True)
    if not manager.installExtension(package.as_posix(), False, True):
        raise RuntimeError("Extensions Manager did not install the archive")
    settings.sync()
    paths = settings.value("Modules/AdditionalPaths")
    if isinstance(paths, str):
        paths = [paths]
    folders = list((dest / "MedAnnotator").rglob("MedAnnotator.py"))
    if len(folders) != 1 or not paths:
        raise RuntimeError("Module was not registered")
    folder = folders[0].parent
    if not (folder / "Resources" / "Templates" / "01_general.json").is_file():
        raise FileNotFoundError("Missing templates")
    print("Registered", folder.relative_to(dest).as_posix(), file=log)
    (work / "module-path.txt").write_text(folder.as_posix(), encoding="utf-8")
    print("PASS", file=log)


if not slicer.app.testingEnabled():
    raise RuntimeError("Run as a separate --testing instance")
rc = 1
with Path("extension-result.txt").open("x", encoding="utf-8") as output:
    try:
        check(output)
        rc = 0
    except Exception:
        traceback.print_exc(file=output)
sys.exit(rc)
