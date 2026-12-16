"""Run with Slicer --testing --no-splash --disable-settings --python-script <this file>."""
import os
import sys
import traceback
import unittest
from pathlib import Path
import slicer

if not slicer.app.testingEnabled():
    raise RuntimeError("Run the test suite only in a dedicated Slicer --testing process")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "MedAnnotator"))
sys.path.insert(0, str(ROOT / "tests"))
WORK = ROOT / ".work"
WORK.mkdir(exist_ok=True)
suite_name = os.environ.get("MA_SUITE", "slicer_*.py")
result_file = WORK / "slicer-results.txt"
status = 2
with result_file.open("w", encoding="utf-8", buffering=1) as stream:
    try:
        print("Slicer", slicer.app.applicationVersion, sys.version, file=stream)
        if slicer.util.mainWindow():
            slicer.util.mainWindow().hide()
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern=suite_name)
        only = os.environ.get("MA_TEST_NAMES")
        if only:
            def selected(group):
                for test in group:
                    if isinstance(test, unittest.TestSuite):
                        yield from selected(test)
                    elif any(name in test.id() for name in only.split(",")):
                        yield test
            suite = unittest.TestSuite(selected(suite))
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
        status = int(not result.wasSuccessful() or result.testsRun == 0)
    except BaseException:
        traceback.print_exc(file=stream)
    print("EXIT", status, file=stream)
sys.exit(status)
