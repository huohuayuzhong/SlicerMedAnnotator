"""This is run by Slicer, not by the system Python."""
import slicer


def open_medannotator():
    if not hasattr(slicer.modules, "medannotator"):
        raise RuntimeError("MedAnnotator was not found. Extract the full archive and check the module path.\n未找到 MedAnnotator 模块，请解压完整目录并检查 Slicer 模块路径。")
    slicer.util.selectModule("MedAnnotator")


open_medannotator()
