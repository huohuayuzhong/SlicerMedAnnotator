# Feature reference

MedAnnotator works on one scalar grayscale image at a time. Choose the [task walkthroughs](quickstart.md) for guided practice or the [bundle specification](format.md) for integration. In offline Help use the filter to find a control. Hover over a button in Slicer for a short hint.

<a id="workbench"></a>
## Images, sessions and language

| Control | Use |
| --- | --- |
| Open | Load a local scalar NIfTI, NRRD, MHA or supported grayscale image. Choose a single series or frame at a time. |
| DICOM | Use Slicer’s DICOM browser to import and load a series. Check that the intended scalar volume is active in the list. |
| Image list | Switch between loaded volumes. Tasks stay in the scene while their volumes exist. A switch can discard an unfinished path. |
| Compact / Expand | Hide or restore the image selector, template and view tools. Widen the module panel if a label is truncated. |
| 中文 / EN | Switch the workbench, built-in labels and offline guides. Initial language follows the operating system. The preference is kept in Slicer settings. Finish or cancel a drawing first. Slicer’s own menus and native effect options follow Slicer. |
| Practice / Help | Open a synthetic exercise, a completed example or a 5/6 draft. Help links to three local guides. Use the browser’s print command to print or save a PDF. |

Use orthogonal grids. A transformed volume may require **Create copy**. Save the result with **Template → Save corrected image…** so you can reopen that grid later. Source files stay separate. Use scalar data for RGB images and choose one volume for multi-frame sequences. An ordinary oblique acquisition can have an orthogonal voxel grid. To draw a box use a slice aligned with that grid.

The image list assigns a number to each loaded volume in the current scene. Use the number, name and hover details to tell similar names apart. **Not opened** means you have not started a task on that volume in this scene. **Opened**, **Unsaved**, **Draft saved** and **Complete** describe the current task. Where applicable, the row shows landmark progress or an instance count. Use the batch worklist for progress across restarts.

<a id="batch"></a>
## Review a batch of radiographs

1. Choose **Batch** and a DX or general template. Use **Import…** for a custom JSON template. The built-in **DR · Radiograph** template accepts the class IDs `lesion`, `anatomy` and `other`.
2. Select a ZIP or folder. Put `A.dcm` and `A.seg.nrrd` in the same folder. For separate groups use `A_objects.seg.nrrd` and `A_extra.seg.nrrd`. Each image needs a unique case ID across the batch. To ignore all sidecars, clear **Load matching .seg.nrrd masks when present**.
3. Choose a separate results folder and click **Review list**. Check IDs and errors. If a batch includes masks, a missing pair is flagged for review. **To review** indicates a match by name. Opening the case checks the pixels, geometry and class IDs. Verify the orientation and contours before editing. See the [input requirements](format.md#batch-input).
4. Double-click a row to open one case. **Save draft** keeps work in progress. **Review → Export** records a completed result. Use **Next pending** to skip completed or invalid rows. Search the list by ID or filter by progress. **Export list** saves a local CSV that may contain identifying filenames.
5. To resume, use the same template, input and results folder. A saved `A_dx.medanno.zip` takes priority over the input masks. If the saved file or template has changed, reopen the list and resolve the mismatch before editing. Older revisions go into a sibling folder with the suffix `_history`. Keep it as private as the results.

<a id="display"></a>
## Display and window presets

Choose a template preset such as **Lung**, **Mediastinum**, **Abdomen**, **Liver**, **Bone** or **Brain**. The available list follows the template. Use **More** when it appears. **Auto** restores automatic windowing.

In **W/L**, change width and level for a live preview. **Cancel** restores the prior display. **Apply and remember** sets one custom pair for this run of Slicer. **Custom** recalls it on other images. **Use last** copies it back into the dialog for adjustment. To share a durable preset add it to a template. Display changes leave image values intact.

When placing a landmark, click to mark it or drag with the left button to adjust window and level. The Slicer **Window/level** toolbar action pauses annotation. Click **Return to annotation** or select **View** to resume. When drawing boxes or painting, dragging belongs to the active drawing tool.

For a single frame, click **Invert** to reverse the grayscale display. Click again or switch images to restore the original polarity. Inverting preserves the window, source pixels and annotations.

**Fit** refits the view, **Single** uses one slice and **Quad** shows three slice views plus 3D. Scroll to change slices. Check a radiograph’s pixel spacing before interpreting physical dimensions.

<a id="classify"></a>
## Image labels and instances

- **Image** holds whole-image single choice, multiple choice, text or numeric fields. An asterisk indicates a required answer. Choose an explicit negative category when that is the intended label. An empty instance list alone has no diagnostic meaning.
- **Instances → New** sets the class for the next object. Create a 2D or 3D box or use **New mask**. The list shows the number, label types and required-field progress. The lower class selector, custom name and attributes apply only to the selected object.
- Use the list or click inside a visible box. Repeated clicks cycle overlapping boxes. Change class with care. The module asks before dropping values that the new class does not accept.
- **Center**, **Hide / Show** and **Lock / Unlock** help review crowded images. Hidden and locked instances still participate in review and export. Display state is local to the session.
- **Delete** removes the instance together with its fields, points, box and mask. Deletion of a masked instance cannot be undone. Save a draft first.

<a id="boxes"></a>
## Draw and edit boxes

Drag diagonally on a slice. A **2D box** stays on one slice. A **3D box** starts with the requested depth in mm, rounded and clipped to available voxels. Adjust in other planes. Boxes follow I, J and K. Single-frame images support 2D boxes.

Drag inside to translate, drag an edge or corner to resize. **Edit box** accepts one-based inclusive voxel numbers. For example, entering 4 through 7 selects four voxels. **Redraw** replaces the box, **Remove box** keeps other labels, **Add box** supplies a missing box. Use **Edit mask** to work on the same instance. Changing a box does not reshape an existing mask.

| Slice control | Behavior |
| --- | --- |
| Center | Jump to the selected box center while keeping the zoom. The external numbered button also selects and centers that box. |
| Handles | Toggle handles and numbered buttons across slice views. Outlines remain when dragging is disabled. The separate checkbox on Instances can hide just the numbered buttons. |
| Follow | While moving or resizing, update other planes showing the same volume from the pointer position. Use Quad with Handles enabled. Esc cancels the drag and restores the previous planes. |

<a id="masks"></a>
## Instance masks

Choose the instance on **Mask**. Masks can overlap. Start with **New**, a selected box or a previous mask. **Box threshold** replaces this instance’s whole mask with voxels in its box between the chosen limits. **Apply now** can keep the largest connected region. **Pick seed** keeps the matching region containing the clicked voxel.

Use **Show masks** to isolate a class or the selected mask when available. Changing the filter stops the current tool. It preserves saved masks.

| Tools | How to use them |
| --- | --- |
| Paint, Erase | Change the brush diameter and drag. Use a sphere only when you want edits across slices. |
| Draw, Trace, Scissors | Close a contour, follow a local intensity boundary, or trim and fill shapes. Check the affected slice range and options such as all visible segments. |
| Interpolate | Outline separated slices, generate a preview, inspect intermediate slices and apply or cancel. |
| Smooth, Islands, Threshold | Refine boundaries, manage connected regions or select an intensity range over the whole image. Check scope before applying. |
| Opacity, Area / Volume, 3D preview | Adjust visibility, measure a nonempty mask using image spacing or compute a surface on demand. Continuing an edit stops the preview. |
| Fit box to mask | Create or replace the instance box with the mask bounds. |
| Undo mask, Redo, Stop tool | Use the separate segmentation history. End the active effect before switching instances or tasks. |

For a lightweight workflow start with boxes, limit thresholding to a box and leave the surface preview off. Inspect native effect results before saving.

<a id="landmarks"></a>
## Landmarks and paths

On **Points** choose the image or an instance. **Fill missing** walks through missing required points in template order. Use **Place point** for optional points and **Reposition** or dragging for corrections. **Clear** removes the selected point. **Center** finds a placed point. **Check points** reports missing landmarks across scopes. The template connects pairs when both endpoints exist.

**Point status** is opt-in. In the template editor, choose **Enable point status** on either points tab. During **Fill missing**, click directly for visible landmarks. Choose **Estimate** before clicking an inferred location. A question mark identifies an estimate. Each new point starts in visible mode. **Out of view** and **Unlocatable** record a decision without a coordinate and advance the sequence. Stop placement to reclassify an existing point. Removing a coordinate requires confirmation. Undo restores both location and status. Clear returns the point to pending. The progress indicator separates reviewed and placed counts.

Fields with more than eight checkbox options open in a separate picker. Confirm to apply changes. Hover over the button to review the selection.

**Free paths** are image-level polylines. Name one if needed, click **Start path**, then click the vertices, changing slices as needed. Backspace removes the latest pending vertex. Finish with right-click or Enter. Escape discards an unfinished line. Drag placed vertices to adjust, or choose a path to center or delete. Paths do not satisfy required template points.

<a id="templates"></a>
## Design and share templates

1. Pick a starting template. The seven presets cover general labeling, CT lung findings, MR, single-frame radiographs, lower limb alignment, lumbar centerlines and per-instance axes.
2. Open **Template → Edit template…**. Name the template and set its ID and modality. Use the six tabs for image fields, classes with colors, instance attributes, image points, instance points and window presets.
3. Add, edit, reorder or remove rows. Give choices distinct IDs. Set ranges and units for numbers. Scope instance fields to selected classes when needed. Mark optional landmarks explicitly and connect point pairs. Keep IDs stable when renaming.
4. **Validate** checks the definition. **Save JSON** writes a standalone template. **Use template** applies it. The template menu can also import or export a JSON file. A case embeds its own copy.
5. A compatible change retains existing answers. An incompatible change offers **Clear and switch**. Cancel and save a draft before proceeding if you need the original annotations.

![Editing class-specific instance attributes in the template designer](../../MedAnnotator/Resources/Help/en/editor.png)

<a id="review"></a>
## Save, review and resume

**Save draft** accepts incomplete work after any missing-point warning. **Review** checks required image and instance fields, required points and spatial data. Use **Place missing** or **Go to item** to continue. Each completed instance needs a box, a nonempty mask or at least one point. **Export** writes a complete bundle after review. These checks cannot verify annotation accuracy.

To resume, open the matching image first, then **Load**. A different grid or pixel fingerprint is rejected. Check that you chose the same series and any corrected copy. Loading can replace the current task. Save before loading, clearing a scene or closing Slicer. Changes in memory are not an automatic backup.

Drafts and final exports include local activity summaries. In **Help → Activity**, drop original bundles to review opening and save times, foreground and active duration, steps, effective changes and voxel edits or export CSV. See [activity definitions](format.md#activity).

<a id="keys"></a>
## Keyboard shortcuts

| While MedAnnotator is active | Action |
| --- | --- |
| B / V | Start a 2D / 3D box with the pointer over a slice. |
| J / K or Alt+Right / Alt+Left | Next / previous instance. |
| F | Fit while the pointer is over a slice. |
| Esc | Cancel the current interaction. |
| Backspace / Enter | Remove the last unfinished path vertex / finish the path. |
| Alt+Z | Undo an annotation edit. Use mask history for segmentation. |
| Alt+S / Alt+Q | Save a draft / review. |

If a shortcut does nothing, finish the current tool and move the pointer out of the text editor and over a slice. For an issue report, reproduce on **Practice** and share the Slicer version and steps without patient data.
