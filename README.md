# MedAnnotator

[简体中文](README.zh-CN.md) · [Start in Slicer](#start-in-3d-slicer) · [Six walkthroughs](docs/en/quickstart.md) · [Feature reference](docs/en/reference.md) · [Bundle format](docs/en/format.md) · [Printable guide](docs/MedAnnotator-Guide.docx)

Label CT, MR and radiograph images with boxes, masks, landmarks and connected points. Use a bilingual [3D Slicer](https://www.slicer.org/) workbench to check required fields and export each task with its template.

## Why we built MedAnnotator

We wanted readers to attach each observation to the image, box or landmark it describes. Reviewers and researchers can then use those labels without matching shapes to rows in a separate spreadsheet.

**Which of two nodules has spiculated margins?** A scan-level label of “Target present” leaves that question open. With the built-in [lung CT template](MedAnnotator/Resources/Templates/02_lung.json), you can check both **Lobulation** and **Spiculation** for a solid nodule in the right upper lobe. Label the second as a ground-glass nodule in the left lower lobe. [Switch between boxes](docs/en/quickstart.md#box) to review each nodule’s lobe, density, morphology and note.

**Why keep a blurry, cropped chest radiograph?** A quality control model needs examples of both defects. In a [custom template](docs/en/reference.md#templates), record the projection (AP or PA) separately and select both motion blur and cropping. Enable [landmark status](docs/en/reference.md#landmarks) to distinguish a cropped costophrenic angle (**Out of view**) from one obscured beyond recognition (**Unlocatable**). Both count as reviewed [without coordinates](docs/en/format.md#templates). Visible and estimated points retain their coordinates, and skipped points still trigger a reminder.

**Does an empty box list mean the scan was negative?** A reader may have reviewed the entire scan or stopped before drawing the first box. Choose **Target absent** on the [image form](docs/en/reference.md#classify) after a negative review, choose **Uncertain** when in doubt, and save unfinished work as a draft. The team can then distinguish confirmed negatives from unfinished cases when building a training set.

**What if only two of ten targets need masks?** Draw all ten boxes, then [segment the two selected targets](docs/en/quickstart.md#mask) inside their existing boxes. Each mask stays with its box and attributes. The other eight targets remain available for detection.

![Two CT boxes with separate attributes and linked slice controls on a synthetic volume](MedAnnotator/Resources/Help/en/box.png)

*Practice task 02. Selecting a box shows its own class and fields. The controls in each slice center the box, toggle editing and link the other planes during a drag.*

## Start in 3D Slicer

**Windows** · Install [3D Slicer](https://download.slicer.org/) first. The recommended tested version is **5.12.4**.

1. [Download the source ZIP](https://github.com/huohuayuzhong/SlicerMedAnnotator/archive/refs/heads/main.zip) and extract the entire folder to a writable location.
2. Double-click **Start-MedAnnotator.cmd** in that folder. If Slicer is installed elsewhere, drag its **Slicer.exe** onto the launcher. No separate Python installation or extra Slicer extension is required.
3. Choose **Practice → 02 → View example**. Select #01 and #02 in turn, then try **Start task** to draw your own boxes. **中文** changes the workbench to Simplified Chinese.

**Load as a module on Windows, macOS or Linux** · Extract the repository, open Slicer’s application settings, go to **Modules → Additional module paths** and add the inner `MedAnnotator` directory containing `MedAnnotator.py`. Restart Slicer and select **Segmentation → MedAnnotator**. Remove the path and restart to unload it. Keep only one copy active.

The Windows launcher uses the module path for that run only. These methods work independently of the Extensions Catalog. For version coverage and known limits see [Testing](docs/en/testing.md).

## What the module does

The extension contains one module, **MedAnnotator**. It combines Slicer Markups and Segment Editor with a form for each image and instance.

| Task | Try it |
| --- | --- |
| Image classification | [Label an MR series](docs/en/quickstart.md#mr) with a choice, multiple selections and an optional note. |
| Instance detection | [Draw CT boxes](docs/en/quickstart.md#box) in linked planes or [mark a single radiograph](docs/en/quickstart.md#drbox). Edit class-specific fields without switching modules. |
| Instance segmentation | [Threshold within a box](docs/en/quickstart.md#mask), refine with native tools and retain overlapping masks. |
| Landmarks and paths | [Recover a missing landmark](docs/en/quickstart.md#points), connect pairs automatically or [mark axes separately for each object](docs/en/quickstart.md#axes). |
| Template design | [Edit and share JSON templates](docs/en/reference.md#templates). The seven built-in templates use stable IDs in both languages. |

![Cropped instance mask with an optional 3D surface on a synthetic image](MedAnnotator/Resources/Help/en/mask.png)

## Save, review and reuse

- Load one grayscale volume with **Open** or **DICOM**, check the selected template, then annotate. **Save draft** allows missing items. **Review** identifies omissions. **Export** writes a completed bundle.
- Keep the matching image with its `.medanno.zip`. To resume, reopen the image, then choose **Load**. Save a corrected volume separately if you created one. Save before clearing the scene or quitting.
- Bundles carry the template snapshot, image geometry and pixel fingerprint, labels and cropped NIfTI masks. Source pixels are separate. A [Python and NumPy reader](tools/read_annotation.py) verifies the bundle and can export full-grid masks.

```shell
python tools/parse_examples.py
python tools/read_annotation.py MedAnnotator/Resources/Examples/CT.medanno.zip
```

## Privacy and scope

MedAnnotator is a local research annotation tool. It has no telemetry, online inference, automatic uploads or runtime package downloads. The tutorials use synthetic phantoms. Display settings and completeness checks cannot establish clinical accuracy. Treat real annotation files, screenshots and notes as sensitive.

Please [report problems](https://github.com/huohuayuzhong/SlicerMedAnnotator/issues) using a **Practice** example, your operating system, Slicer version and steps. Keep patient data out of issues and pull requests. See [Contributing](CONTRIBUTING.md).

**Contact** · huangyechong@sensecare.com

**License** · [Apache License 2.0](LICENSE.txt) · MedAnnotator 1.4.0
