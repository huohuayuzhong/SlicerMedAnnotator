"""Entry point for a portable launch, or opt-in registration with Add-to-Slicer.cmd."""
import os
from pathlib import Path
import sys
import tempfile

import qt
import slicer


PATHS_KEY = "Modules/AdditionalPaths"
MODULE = Path(__file__).resolve().parents[1] / "MedAnnotator"
SETTINGS = "Edit → Application Settings → Modules → Additional module paths"


def local(zh, en):
    language = sys.modules.get("MedAnnotatorLib.i18n")
    chinese = language.language() == "zh" if language else qt.QLocale.system().name().startswith("zh")
    return zh if chinese else en


def message(text, confirm=False, error=False):
    box = qt.QMessageBox(slicer.util.mainWindow())
    box.setWindowTitle("MedAnnotator · 3D Slicer " + slicer.app.applicationVersion)
    box.setTextFormat(qt.Qt.PlainText)
    box.setText(text)
    if confirm:
        box.setIcon(qt.QMessageBox.Question)
        box.setStandardButtons(qt.QMessageBox.Yes | qt.QMessageBox.No)
        box.setDefaultButton(qt.QMessageBox.No)
    else:
        box.setIcon(qt.QMessageBox.Warning if error else qt.QMessageBox.Information)
        box.setStandardButtons(qt.QMessageBox.Ok)
    answer = box.exec_()
    box.deleteLater()
    return answer == qt.QMessageBox.Yes


def remember_slicer(folder):
    """Remember only the executable that actually loaded this module."""
    exe = Path(slicer.app.slicerHome).resolve() / "Slicer.exe"
    if not exe.is_file():
        return
    folder.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(str(exe).encode("utf-8"))
        temp.replace(folder / "slicer-path.txt")
    finally:
        temp.unlink(missing_ok=True)


def module_paths(settings):
    raw = settings.value(PATHS_KEY)
    if raw is None:
        return []
    return [raw] if isinstance(raw, str) else list(raw)


def register_module(folder):
    """Use the same revision setting and path conversion as Slicer's Extension Wizard."""
    settings = slicer.app.revisionUserSettings()
    settings.sync()
    paths = module_paths(settings)
    for path in paths:
        other = Path(slicer.app.toSlicerHomeAbsolutePath(path)).resolve()
        if other == folder:
            message(local("这个版本的 Slicer 已添加 MedAnnotator。以后直接打开 Slicer，搜索 MedAnnotator 即可。",
                          "MedAnnotator is already registered. Open this Slicer and search for MedAnnotator."))
            return
        if (other / "MedAnnotator.py").is_file():
            message(local("已有另一份 MedAnnotator。请先停用旧副本，再重新添加。",
                          "Another copy is registered. Disable it before adding this copy.")
                    + f"\n\n{other}\n\n{SETTINGS}", error=True)
            return
    if settings.status() or not settings.isWritable():
        raise OSError(local("当前版本的 Slicer 设置不可写。", "Slicer settings are read-only."))
    prompt = local(
        "以后直接打开此版本的 Slicer 时也加载 MedAnnotator 吗？\n\n"
        "将下方文件夹加入附加模块路径。请保留整个解压目录，不要移动或删除。选“否”只在本次使用。",
        "Load MedAnnotator whenever you open this Slicer version?\n\n"
        "This adds the folder below to Additional module paths. Keep the entire extracted folder in place. "
        "Choose No to use it for this session only.")
    if not message(f"{prompt}\n\n{folder}", confirm=True):
        return
    # Do not overwrite changes made by another Slicer while the dialog was open.
    settings.sync()
    if settings.status() or module_paths(settings) != paths:
        raise OSError(local("模块路径已变化，请关闭其他 Slicer 窗口后重试。",
                            "Module paths changed. Close other Slicer instances and try again."))
    new_path = slicer.app.toSlicerHomeRelativePaths([folder.as_posix()])[0]
    updated = paths + [new_path]
    settings.setValue(PATHS_KEY, updated)
    settings.sync()
    if settings.status() or module_paths(settings) != updated:
        raise OSError(local("请检查 Slicer 设置的写入权限。", "Check write access to Slicer settings."))
    message(local("已添加。以后直接打开此版本的 Slicer，搜索 MedAnnotator 即可。\n\n如需停用，在以下位置移除该路径并重启。",
                  "Added. Open this Slicer version and search for MedAnnotator.\n\n"
                  "To disable it, remove this path in the following panel and restart.") + "\n" + SETTINGS)


def open_medannotator():
    mode = os.environ.pop("MA_MODE", "")
    pin = os.environ.pop("MA_PIN", "") == "1"
    module = getattr(slicer.modules, "medannotator", None)
    if not module:
        raise RuntimeError(local("未找到 MedAnnotator，请完整解压并检查模块设置。",
                                 "MedAnnotator was not found. Extract the full archive and check module settings."))
    import MedAnnotatorLib
    if (Path(module.path).resolve() != MODULE / "MedAnnotator.py"
            or Path(MedAnnotatorLib.__file__).resolve().parent != MODULE / "MedAnnotatorLib"):
        raise RuntimeError(local("加载了不同的 MedAnnotator 副本。请先停用旧副本，再重试。",
                                 "A different MedAnnotator copy is active. Disable that copy first.")
                           + f"\n\n{module.path}\n\n{SETTINGS}")
    slicer.util.selectModule("MedAnnotator")
    if pin and os.environ.get("LOCALAPPDATA") and not slicer.app.testingEnabled():
        try:
            remember_slicer(Path(os.environ["LOCALAPPDATA"]) / "MedAnnotator")
        except OSError:
            slicer.util.showStatusMessage(local("本次启动成功，但未能记住 Slicer 路径。",
                                                "Slicer opened, but its path could not be saved."), 10000)
    if mode == "add":
        try:
            register_module(MODULE)
        except Exception as exc:
            message(local("未能确认常驻设置。本次仍可使用。也可手动加入模块目录。",
                          "Could not confirm registration. You can use this session or add the folder manually.")
                    + f"\n\n{exc}\n\n{SETTINGS}\n{MODULE}", error=True)


try:
    open_medannotator()
except Exception as exc:
    if slicer.app.testingEnabled():
        raise
    message(str(exc), error=True)
