"""Windows launcher contract. --locate never opens Slicer or a file dialog."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "Start-MedAnnotator.cmd"


class LauncherFiles(unittest.TestCase):
    def test_windows_entry_points(self):
        cmd = LAUNCHER.read_text(encoding="ascii")
        self.assertIn("--add", (ROOT / "Add-to-Slicer.cmd").read_text(encoding="ascii"))
        self.assertIn("--locate", cmd)
        self.assertNotIn("ExecutionPolicy", cmd)
        self.assertNotIn("Invoke-Expression", cmd)
        logical = cmd.replace("^\n", "")
        self.assertLess(max(map(len, logical.splitlines())), 7800)
        self.assertNotIn("Start-Process -FilePath $env:", cmd)


@unittest.skipUnless(os.name == "nt", "Windows CMD and Windows PowerShell")
class WindowsLauncher(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="MedAnnotator ")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.env = dict(os.environ, LOCALAPPDATA=temp.name, SLICER_EXECUTABLE="")
        self.saved = self.folder / "MedAnnotator" / "slicer-path.txt"
        self.saved.parent.mkdir()

    def fake(self, name):
        # Empty marker files only. The launcher must never execute them in --locate.
        app = self.folder / name
        (app / "bin").mkdir(parents=True)
        for leaf in ("Slicer.exe", "bin/SlicerApp-real.exe", "bin/SlicerLauncherSettings.ini"):
            (app / leaf).touch()
        return app / "Slicer.exe"

    def locate(self, *paths, success=True):
        proc = subprocess.run([os.environ["ComSpec"], "/d", "/c", "Start-MedAnnotator.cmd",
                               "--locate", *map(str, paths)], cwd=ROOT, env=self.env,
                              capture_output=True, timeout=25)
        self.assertEqual(proc.returncode, 0 if success else 1, (proc.stdout, proc.stderr))
        self.assertEqual(proc.stderr, b"")
        return proc.stdout.strip()

    def test_cache_override_and_explicit_selection(self):
        chosen = self.fake("自定义 路径 & (QA) !/selected")
        previous = self.fake("saved")
        forced = self.fake("managed")
        self.saved.write_text(str(previous), encoding="utf-8")
        self.assertTrue(self.locate().endswith(b"saved\\Slicer.exe"))
        self.env["SLICER_EXECUTABLE"] = str(forced)
        self.assertTrue(self.locate().endswith(b"managed\\Slicer.exe"))
        self.assertTrue(self.locate(chosen).endswith(b"selected\\Slicer.exe"))
        self.assertEqual(self.saved.read_text(encoding="utf-8"), str(previous))

    def test_invalid_executable_never_falls_through_to_another_install(self):
        path = self.fake("broken")
        self.locate(path.parent / "bin" / "SlicerApp-real.exe", success=False)
        (path.parent / "bin" / "SlicerApp-real.exe").unlink()
        self.locate(path, success=False)
        self.assertFalse(self.saved.exists())

    def test_stale_cache_numeric_versions_and_path(self):
        self.saved.write_text(str(self.folder / "removed" / "Slicer.exe"), encoding="utf-8")
        self.env["SLICER_EXECUTABLE"] = str(self.folder / "missing.exe")
        self.fake("NA-MIC/Slicer 91.8.0")
        self.fake("slicer.org/3D Slicer 91.10.0")
        self.fake("slicer.org/3D Slicer 91.11.0")
        self.assertTrue(self.locate().endswith(b"3D Slicer 91.10.0\\Slicer.exe"))
        path = self.fake("Slicer 91.12.1")
        self.env["PATH"] += os.pathsep + str(path.parent)
        self.assertTrue(self.locate().endswith(b"Slicer 91.12.1\\Slicer.exe"))

    def test_shortcut_target_only(self):
        chosen = self.fake("different drive")
        self.env["LINK_PATH"] = str(self.folder / "3D Slicer.lnk")
        self.env["LINK_TARGET"] = str(chosen)
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command",
                        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK_PATH); "
                        "$s.TargetPath=$env:LINK_TARGET; $s.Arguments='--help'; $s.Save()"],
                       check=True, env=self.env, timeout=15)
        self.assertTrue(self.locate(self.env["LINK_PATH"]).endswith(b"different drive\\Slicer.exe"))


if __name__ == "__main__":
    unittest.main()
