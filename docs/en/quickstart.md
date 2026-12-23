# Six annotation tasks

**First run** · Open **MedAnnotator → Practice**. Choose a numbered exercise. **Start task** creates a working copy, **View example** opens a completed result, and **Steps** opens the corresponding section here. The images are synthetic. Values in the exercises illustrate the controls and carry no clinical meaning.

Keep the original image with its **.medanno.zip**. Use **Save draft** at any time. **Review** lists missing items. Use **Go to item** for missing fields or **Place missing** for points. Choose **Export** once the review passes. Save before you clear the scene or close Slicer.

For multiple single-frame radiographs, use [Batch](reference.md#batch) to match images and optional masks, then reopen the same results folder to resume.

<a id="mr"></a>
## 01 · Classify a whole MR series

1. Start **MR image classification**. The **Image** tab opens with the MR template. The fields describe this loaded volume as a whole.
2. Set **Finding** to **Uncertain**, **Sequence** to **T2WI**, **Region** to **Head and neck** and **Image quality** to **Usable**. Leave **Note** empty or enter a short observation without identifiers.
3. Click **Review → Export**. Keep the generated bundle and try **Load** on the same image.

**Check** · The image fields return with zero instances. A whole-image task needs no box. [Example bundle](../../MedAnnotator/Resources/Examples/MR.medanno.zip) · [Matching synthetic image](../../MedAnnotator/Resources/Examples/MR.nrrd)

![MR classification with the image fields filled](../../MedAnnotator/Resources/Help/en/mr.png)

<a id="box"></a>
## 02 · Draw two CT boxes with different attributes

1. Start **CT boxes and attributes**, choose **Lung** and find the two bright spots near the middle slice. On **Image**, choose **Target present**.
2. On **Instances**, choose **Lung nodule**, set **Depth** to **20 mm** and select **3D box**. Drag a rectangle around the larger spot. The initial depth is rounded to whole slices. Check its extent in the other views.
3. For **#01**, set both **Lobe** and **Density** to **Indeterminate**. Try dragging a corner, then drag inside to move. **Center** finds the selected box, **Handles** switches editing on or off and **Follow** updates the other planes during a drag.
4. Set **New** to **Mass**. Choose **2D box** and draw around the other spot. Set **Lobe** on **#02**. Type a note for this instance only. Select **#01** again to see its own values.
5. Choose **Review → Export**. To fix a box without creating a third instance, choose it in the list and use **Edit box**.

**Check** · The list contains one 3D box and one single-slice box. Only the nodule requires a density. [Example bundle](../../MedAnnotator/Resources/Examples/CTBoxes.medanno.zip)

![Numbered CT boxes and linked slice controls](../../MedAnnotator/Resources/Help/en/box.png)

<a id="drbox"></a>
## 03 · Mark a region on a single radiograph

1. Start **Single-frame radiograph detection**. Use **Single → Fit** to see the full image.
2. On **Image**, select **Target present** and **Limbs**. On **Instances**, choose **Anatomy → 2D box**.
3. Drag around a circular knee marker. Adjust with a corner handle or **Edit box**. Add **Side** if appropriate. Click **Review → Export**.

Click **Invert** to try the reversed grayscale shown below. Click again to restore it. When marking landmarks, click to place a point or drag to adjust the window. After using Slicer’s toolbar, click **Return to annotation** to resume.

**Check** · The box spans a single frame. Its exclusive K bounds in the file are 0 and 1. [Example bundle](../../MedAnnotator/Resources/Examples/DRBox.medanno.zip)

![One 2D box on the single-frame phantom](../../MedAnnotator/Resources/Help/en/drbox.png)

<a id="mask"></a>
## 04 · Segment a CT target inside its box

1. Start **CT segmentation inside a box**. Two boxes are already present. Select **#01 → Center → Edit mask**.
2. Click **Box threshold**. For this phantom enter **0** and **240**. Click **Apply now** or choose **Pick seed** and click the bright center inside the box. This replaces the current instance’s entire mask.
3. Scroll through adjacent slices. Refine with **Paint** and **Erase**. Try **Undo mask** and **Redo**, then **Stop tool**. Check **Volume** and optionally **3D preview**.
4. Use **Fit box to mask** only if you want to replace the original box with the mask bounds. Review and export.

**Check** · Only #01 has a mask. #02 remains a box. Disable the preview if interaction slows. [Example bundle](../../MedAnnotator/Resources/Examples/CT.medanno.zip)

![Mask on three planes and the on-demand surface preview](../../MedAnnotator/Resources/Help/en/mask.png)

<a id="points"></a>
## 05 · Place six landmarks and recover a missing point

1. Start **Radiograph landmarks and review** and use **Single → Fit**. In **Points**, click **Fill missing** and follow the highlighted names in order. Click the center of each matching circle. Lines appear when both endpoints exist.
2. Save your work. Back in **Practice**, select task 05 and choose **Resume 5/6**. Click **Review**. The dialog lists **Right ankle center**. Click **Place missing**.
3. Click the missing circle center. To restart placement, use **Fill missing**. Drag a misplaced point or select **Reposition**. Confirm **6/6**, then export.

When your template has **point status** enabled, you can flag an estimate before placing it or choose **Out of view** or **Unlocatable** without clicking the image. [See all four states](reference.md).

**Check** · The draft lists one missing point. The final result has six points and two connected chains. [Incomplete draft](../../MedAnnotator/Resources/Examples/DRDraft.medanno.zip) · [Completed bundle](../../MedAnnotator/Resources/Examples/DR.medanno.zip)

![Six placed landmark centers with the two leg chains](../../MedAnnotator/Resources/Help/en/points.png)

<a id="axes"></a>
## 06 · Mark axes per instance and add a path

1. Start **Long and short axes with a freehand path**. Choose **Target present** on **Image**. Draw a **Lesion** box for each spot on **Instances**.
2. Open **Points**. Choose **#01** in the scope list. Use **Fill missing** to mark the long-axis start and end, then the short-axis start and end. Repeat for **#02**. Each instance needs four points.
3. Under **Free paths**, optionally name a path. Choose **Start path**, click at least two distinct vertices and right-click to finish. Scroll between clicks for a 3D path. Backspace removes the last pending vertex.
4. Check both instances in turn and export. The path belongs to the image. Each pair of axes belongs to its own instance.

**Check** · Each instance shows **4/4**. The example has two sets of axes and one three-vertex path. [Example bundle](../../MedAnnotator/Resources/Examples/Axes.medanno.zip)

![Instance-specific axes and the image-level path list](../../MedAnnotator/Resources/Help/en/axes.png)

<a id="own"></a>
## Move to your own images

Save your practice first. Select **Open** for a local grayscale file, or **DICOM** to import and load a series. Check the active image and template. Use **Template → Edit template…** to change fields and **Save JSON** to share a reusable definition. When resuming, open the same image before **Load**. If Slicer created a corrected copy, save that image separately and reopen the copy.

See the [feature reference](reference.md) for shortcuts and the [bundle format](format.md) for parsers.

Drafts and final exports include local activity summaries. In **Help → Activity**, drop original bundles to review opening and save times, foreground and active duration, steps, effective changes and voxel edits or export CSV. See [activity definitions](format.md#activity).
