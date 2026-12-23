"""Build a deterministic source ZIP from an explicit list of distribution files."""
import hashlib
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "MedAnnotator"))
from MedAnnotatorLib import __version__, demo
from tools.make_examples import verify_examples

RESOURCES = "MedAnnotator/Resources"
BINARY = {".png", ".zip", ".nrrd", ".docx"}


def distribution_files():
    """Do not add local data, caches or arbitrary templates by recursive globbing."""
    files = [
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".gitattributes", ".gitignore", "CMakeLists.txt", "CONTRIBUTING.md", "LICENSE.txt",
        "README.md", "README.zh-CN.md", "Start-MedAnnotator.cmd", "Add-to-Slicer.cmd",
        "tools/launcher.zh-CN.json", "docs/MedAnnotator-Guide.docx",
        "MedAnnotator/CMakeLists.txt", "MedAnnotator/MedAnnotator.py",
        f"{RESOURCES}/Examples/MR.nrrd", f"{RESOURCES}/Help/guide.css", f"{RESOURCES}/Help/guide.js",
        f"{RESOURCES}/Help/activity.html",
        f"{RESOURCES}/Icons/MedAnnotator.svg", f"{RESOURCES}/Icons/MedAnnotator.png",
    ]
    libraries = (
        "__init__ activity activity_masks activity_ui bundle demo dr_batch dr_ui geometry guides i18n instances landmarks masks model mpr roi "
        "scene segment tasks template_editor views widgets workbench zh_CN"
    )
    files.extend(f"MedAnnotator/MedAnnotatorLib/{name}.py" for name in libraries.split())
    templates = ("01_general", "02_lung", "03_mr", "04_dx", "05_leg", "06_spine", "07_axes")
    files.extend(f"{RESOURCES}/Templates/{name}.json" for name in templates)
    files.extend(f"{RESOURCES}/Examples/{key}.medanno.zip" for key in demo.CASES)
    for lang in ("en", "zh"):
        for page in ("quickstart", "reference", "format"):
            files.extend((f"docs/{lang}/{page}.md", f"{RESOURCES}/Help/{lang}/{page}.html"))
        files.append(f"docs/{lang}/testing.md")
        for key in ("axes", "box", "drbox", "editor", "mask", "mr", "points"):
            files.append(f"{RESOURCES}/Help/{lang}/{key}.png")
    tools = "__init__ export_activity build_docs capture_guides make_examples package parse_examples read_annotation start verify_install"
    files.extend(f"tools/{name}.py" for name in tools.split())
    tests = ("dr_compressed make_dr_compressed native_feedback native_regression slicer_batch slicer_interaction test_dr_batch "
             "slicer_activity test_activity check_installed install_extension run_slicer slicer_images slicer_persistence slicer_scene "
             "slicer_ui slicer_registration test_core test_public test_windows_launcher")
    files.extend(f"tests/{name}.py" for name in tests.split())
    files.append("tests/Run-SlicerTests.ps1")
    if len(files) != len(set(files)):
        raise ValueError("Duplicate distribution file")
    return sorted(files)


def content(name):
    path = ROOT / name
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or linked distribution file: {name}")
    data = path.read_bytes()
    if path.suffix not in BINARY:
        text = data.decode("utf-8").replace("\r\n", "\n")
        if path.suffix == ".cmd":
            text = text.replace("\n", "\r\n")
        data = text.encode("utf-8")
    return data


def build():
    verify_examples()
    files = distribution_files()
    stem = "MedAnnotator-" + __version__
    target = ROOT / "dist" / (stem + ".zip")
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        filename = Path(temp) / target.name
        with zipfile.ZipFile(filename, "w") as archive:
            for name in files:
                data = content(name)
                info = zipfile.ZipInfo(stem + "/" + name, (2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data)
        with zipfile.ZipFile(filename) as archive:
            if archive.testzip() or len(archive.infolist()) != len(files):
                raise ValueError("Archive verification failed")
        digest = hashlib.sha256(filename.read_bytes()).hexdigest()
        filename.replace(target)
    target.with_suffix(".zip.sha256").write_bytes(f"{digest}  {target.name}\n".encode("ascii"))
    print(target.name, len(files), "files", digest)


if __name__ == "__main__":
    build()
