# Testing MedAnnotator 1.6.1

[中文](../zh/testing.md) · [Installation](../../README.md) · [Contribution guide](../../CONTRIBUTING.md)

## Windows regression checks for 1.6.1

Use the same isolated test sequence on Slicer 5.10.0 and 5.12.4. The default suite includes image list status, landmark clicks versus window drags, native toolbar changes, grayscale inversion, batch pairing and draft recovery. Main-window tests exercise module changes, DICOM layout navigation and switching languages during review. Use synthetic data in a separate process.

For the independent tests install NumPy and pydicom 3 in a development environment. To exercise compressed frames, also install imagecodecs with lossless JPEG encoding. Generate the fixtures outside Slicer in a new directory. Leave Slicer’s own Python environment unchanged. Run the following in PowerShell with the chosen executable. The last two suites run without a main window.

```powershell
$exe = "$env:ProgramData\slicer.org\3D Slicer 5.12.4\Slicer.exe"
python tests/make_dr_compressed.py .work/codec-fixtures
try {
    $env:MA_SUITE = 'slicer_*.py'
    .\tests\Run-SlicerTests.ps1 -Slicer $exe
    $env:MA_SUITE = 'native_feedback.py'
    .\tests\Run-SlicerTests.ps1 -Slicer $exe -Headless
    $env:MA_SUITE = 'dr_compressed.py'
    .\tests\Run-SlicerTests.ps1 -Slicer $exe -Headless
} finally {
    Remove-Item Env:MA_SUITE -ErrorAction SilentlyContinue
}
```

## Activity verification in 1.5.0

On Windows x64, all 47 independent tests passed. Slicer 5.12.4 and 5.10.0 each passed 20 synthetic tests with temporary settings and no main window, including consecutive strokes, Segment Editor undo and redo, focus loss, task switching, archive reload and scene recovery. Additional checks covered simulated sleep and wall clock changes, random mask differences, old bundles, the offline report and CSV. This run used no patient images. It did not repeat the full visible GUI suite.

Run `python -m unittest discover -s tests -p "test_*.py"` for independent checks. Select `slicer_activity.py` in a dedicated Slicer test process for the new native tests. See [activity definitions](format.md#activity).

## Windows verification matrix for 1.4.0

The following results were obtained on Windows x64 with the named builds. The independent suite ran under Python 3.13 and NumPy. The GUI suite used a separate Slicer test process and generated phantoms.

| Environment | Result | Scope |
| --- | --- | --- |
| Python 3.13 | 37 passed | Geometry, templates, masks, landmark states, bundle validation, paired images, malformed inputs, language separation, documentation, Windows launcher |
| Slicer 5.10.0 | 39 passed, 1 optional skip | Scripted module, native tools and off-screen GUI |
| Slicer 5.12.4 | 39 passed, 1 optional skip | Recommended stable version, same suite |
| Slicer 5.13.0 preview, 2026-12-13 | 39 passed, 1 optional skip | Qt 6 and PythonQt, same suite on this build only |

The skipped test is an opt-in local image check. No local study is required for the public suite. The radiograph test generates a single-frame DICOM. The module’s self-test can also run within Slicer. Automated checks do not establish annotation quality or clinical accuracy. macOS, Linux, other builds, real-world device diversity and low-end hardware performance remain unverified locally.

## Windows launcher

Use `Start-MedAnnotator.cmd --locate` to print the selected program without launching it. Use `--choose` to select again. A dropped file takes precedence over `SLICER_EXECUTABLE`, then the saved path in `%LOCALAPPDATA%\MedAnnotator\slicer-path.txt`. Delete that file to forget a manual choice. If a saved path disappears, the launcher checks registered installations, common folders, PATH, and desktop and Start menu shortcuts. It prefers stable releases and checks for Slicer's launcher files. Shortcut arguments are ignored. If PowerShell is unavailable, drag the actual Slicer.exe onto the CMD or use the manual module instructions in the README.

The launcher tests include stale and explicit paths, shortcuts, invalid executables and numeric version ordering. To test registration in a **separate test process**, run the following from the source root. The second launch reuses Slicer's temporary test settings without passing a module path. Do not run these checks alongside another Slicer test using the same temporary settings.

```powershell
$exe = "$env:ProgramData\slicer.org\3D Slicer 5.12.4\Slicer.exe"
Start-Process $exe -Wait -WindowStyle Hidden -ArgumentList '--testing --no-splash --additional-module-paths MedAnnotator --python-script tests/slicer_registration.py'
$env:MA_TEST_REOPEN = '1'
try {
    Start-Process $exe -Wait -WindowStyle Hidden -ArgumentList '--testing --keep-temporary-settings --no-splash --python-script tests/slicer_registration.py'
} finally { Remove-Item Env:MA_TEST_REOPEN }
```

Check for a final `PASS` in `register-result.txt` and `reopen-result.txt`. These tests use the actual Slicer dialogs. They cover cancellation, preserving existing paths, handling a second copy, repeated registration and restart. The preview row above refers to the module suite. The new launcher was tested on 5.10.0 and 5.12.4.

## Portable tests

Run from the repository root. Use Python with NumPy. Only regeneration or a freshness check of the HTML needs `markdown-it-py`.

```shell
python -m unittest discover -s tests -p "test_*.py"
python tools/parse_examples.py
python tools/build_docs.py --check
```

To intentionally regenerate the shipped phantoms and example annotations run `python tools/make_examples.py`. This overwrites the exercises in `MedAnnotator/Resources/Examples`. The test suite regenerates reference copies in a temporary directory and compares their content. Never replace exercise files with local data.

## Slicer tests

Start the following from PowerShell on Windows. Pass an explicit executable when several versions are installed.

```powershell
.\tests\Run-SlicerTests.ps1 -Slicer "$env:ProgramData\slicer.org\3D Slicer 5.12.4\Slicer.exe"
.\Start-MedAnnotator.cmd --check
```

The first command logs to `.work/slicer-results.txt`. The optional `-Headless` switch skips GUI tests. The second command checks the extracted distribution and writes `MedAnnotator-check.txt`. For other platforms use the Slicer executable with `--testing --no-splash --disable-settings --ignore-slicerrc --additional-module-paths MedAnnotator --python-script tests/run_slicer.py` from the root. An off-screen test with a main window may still require a display.

**Use a separate test process.** Scene tests can clear the scene. Never paste these scripts into a working session. Exercise screenshots can be regenerated with `tools/capture_guides.py` in place of the test runner. They go to `.work/screens` for review.

## Packaging checks

- For source distribution run `python tools/package.py`. It verifies generated exercises and writes a file-list based ZIP and SHA-256 under `dist`. Extract it to a clean directory and test the launcher, including a path containing spaces and non-ASCII characters.
- For an extension build use the root `CMakeLists.txt` with the [Slicer extension build process](https://slicer.readthedocs.io/en/latest/developer_guide/extensions.html). The extension name is `MedAnnotator` and it depends only on built-in modules. A pure Python CMake packaging run is separate from a complete Slicer superbuild.
- To check a trusted Windows extension ZIP, use a fresh scratch directory, set `MEDANNOTATOR_TEST_PACKAGE` to the absolute archive path and launch a new Slicer process with `--testing --disable-settings --ignore-slicerrc --python-script <absolute-path-to-tests/install_extension.py>`. It directs the manager to temporary settings and checks registration. Read `extension-result.txt`.
- Put the resulting path from `module-path.txt` in `MEDANNOTATOR_INSTALLED_DIR` and pass it as `--additional-module-paths` in another isolated test process. Use `tests/check_installed.py` as the script and inspect `installed-result.txt`. This verifies that the installed code, help pages and exercises work without the source tree on the module path.

## Manual acceptance

In the template editor, enable point status on an image or instance point group. Record all four states. Confirm that the next click after an estimate starts in visible mode. Cancel and then confirm a change that removes a coordinate. Undo it and check the label. Save and reload a complete bundle. Check that an unresolved point blocks completion, that an out-of-view point has no coordinate, and that the same point name on different instances has independent values.

In each language try the [six tasks](quickstart.md). Check overlap selection, move and resize, Center, Handles and Follow in all three views, mask undo, a missing landmark, a draft reload and one completed export. Confirm the paired source is unchanged. Confirm a different image is rejected. The [file format guide](format.md#fixtures) lists the expected counts.
