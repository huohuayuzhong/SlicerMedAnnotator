# Testing MedAnnotator 1.4.0

[中文](../zh/testing.md) · [Installation](../../README.md) · [Contribution guide](../../CONTRIBUTING.md)

## Windows verification matrix

The following results were obtained on Windows x64 with the named builds. The independent suite ran under Python 3.13 and NumPy. The GUI suite used a separate Slicer test process and generated phantoms.

| Environment | Result | Scope |
| --- | --- | --- |
| Python 3.13 | 32 passed | Geometry, templates, masks, landmark states, bundle validation, paired images, malformed inputs, language separation, documentation examples and links |
| Slicer 5.10.0 | 39 passed, 1 optional skip | Scripted module, native tools and off-screen GUI |
| Slicer 5.12.4 | 39 passed, 1 optional skip | Recommended stable version, same suite |
| Slicer 5.13.0 preview, 2026-12-13 | 39 passed, 1 optional skip | Qt 6 and PythonQt, same suite on this build only |

The skipped test is an opt-in local image check. No local study is required for the public suite. The radiograph test generates a single-frame DICOM. The module’s self-test can also run within Slicer. Automated checks do not establish annotation quality or clinical accuracy. macOS, Linux, other builds, real-world device diversity and low-end hardware performance remain unverified locally.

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
