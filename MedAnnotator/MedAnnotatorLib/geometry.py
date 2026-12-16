"""IJK is voxel-centred. Arrays are in K, J, I order. World units are RAS mm."""
import hashlib
import copy
import math
import numpy as np
from .model import check_source, require, validate_box

from .i18n import tr


class Geometry:
    def __init__(self, size, affine):
        self.size = tuple(int(s) for s in size)
        self.matrix = np.asarray(affine, dtype=np.float64).copy()
        require(len(self.size) == 3 and all(0 < n <= 32767 for n in self.size), tr("Unsupported image dimensions"))
        require(self.matrix.shape == (4, 4) and np.all(np.isfinite(self.matrix))
                and np.allclose(self.matrix[3], [0, 0, 0, 1]), tr("Invalid spatial matrix"))
        self.spacing = np.linalg.norm(self.matrix[:3, :3], axis=0)
        require(np.min(self.spacing) > 1e-6, tr("Invalid voxel spacing"))
        self.axes = self.matrix[:3, :3] / self.spacing
        require(np.allclose(self.axes.T @ self.axes, np.eye(3), atol=1e-5),
                tr("This image has a shear transform. Correct a copy or resample to an orthogonal grid first."))
        self.inverse = np.linalg.inv(self.matrix)
        self.rotation = self.axes.copy()
        if np.linalg.det(self.rotation) < 0:
            self.rotation[:, 2] *= -1

    def ras(self, ijk):
        return (self.matrix[:3, :3] @ ijk + self.matrix[:3, 3]).tolist()

    def ijk(self, ras):
        return (self.inverse[:3, :3] @ ras + self.inverse[:3, 3]).tolist()

    def inside(self, ijk):
        return all(-0.500001 <= x <= n - 0.499999 for x, n in zip(ijk, self.size))

    def point(self, ijk, clip=False):
        require(np.isfinite(ijk).all() and (clip or self.inside(ijk)), tr("Place the annotation inside the image"))
        return [0.0 if n == 1 else round(float(max(-0.5, min(n-0.5, q))), 6)
                for q, n in zip(ijk, self.size)]

    def normal_axis(self, normal):
        direction = np.abs(self.axes.T @ normal)
        axis = int(np.argmax(direction))
        require(direction[axis] > 0.99999, tr("Oblique slice. Select Fit to restore the image axes before drawing a box."))
        return axis

    def box_from_drag(self, a, b, normal_axis, depth_mm=None):
        """Include both selected voxel centres. A 2D box has a locked normal and layer."""
        require(self.inside(a), tr("Start the box inside the image"))
        require(normal_axis in (0, 1, 2), tr("Invalid slice axis"))
        if self.size[2] == 1:
            require(normal_axis == 2, tr("Use the frontal view for single-frame images"))
            depth_mm = None
        a, b = np.asarray(a), np.asarray(b)
        lo = np.floor(np.minimum(a, b) + 0.5).astype(int)
        hi = np.floor(np.maximum(a, b) + 0.5).astype(int) + 1
        k = normal_axis
        count = 1 if depth_mm is None else max(1, round(float(depth_mm)/self.spacing[k]))
        layer = min(self.size[k] - 1, max(0, math.floor(a[k]+0.5)))
        lo[k] = layer - (count-1)//2
        hi[k] = lo[k] + count
        return self.clamp_box(lo, hi, k if depth_mm is None else None)

    def clamp_box(self, lo, hi, axis):
        lo = np.clip(np.asarray(lo, dtype=int), 0, np.array(self.size)-1)
        hi = np.clip(np.maximum(lo+1, np.asarray(hi, dtype=int)), 1, self.size)
        return validate_box({"min_ijk": lo.tolist(), "max_ijk_exclusive": hi.tolist(),
                             "slice_axis": axis}, self.size)

    def pose(self, box):
        validate_box(box, self.size)
        lo = np.asarray(box["min_ijk"])
        hi = np.asarray(box["max_ijk_exclusive"])
        matrix = np.eye(4)
        matrix[:3, :3] = self.rotation
        matrix[:3, 3] = self.ras((lo+hi-1)/2)
        return matrix, (hi-lo)*self.spacing

    def translated_box(self, box, delta, normal_axis):
        """Move in the active slice plane. Stop the whole box at image boundaries."""
        lo = np.asarray(box["min_ijk"])
        hi = np.asarray(box["max_ijk_exclusive"])
        shift = np.clip(np.rint(delta).astype(int), -lo, np.asarray(self.size)-hi)
        shift[normal_axis] = 0
        if box["slice_axis"] is not None:
            shift[box["slice_axis"]] = 0
        return self.clamp_box(lo+shift, hi+shift, box["slice_axis"])

    def resized_box(self, box, delta, sides):
        """Snap the dragged sides, preserving the opposite sides and a 1-voxel minimum."""
        lo = np.asarray(box["min_ijk"])
        hi = np.asarray(box["max_ijk_exclusive"])
        shift = np.rint(delta).astype(int)
        side = np.array(sides)
        if box["slice_axis"] is not None:
            side[box["slice_axis"]] = 0
        start = np.clip(lo + shift*(side < 0), 0, hi-1)
        stop = np.clip(hi + shift*(side > 0), lo+1, np.asarray(self.size))
        return self.clamp_box(start, stop, box["slice_axis"])

    def box_from_pose(self, center_ras, length_mm, previous):
        center = np.array(self.ijk(center_ras))
        radius = np.abs(length_mm) / self.spacing * 0.5
        lo, hi = np.rint(center-radius+0.5).astype(int), np.rint(center+radius+0.5).astype(int)
        axis = previous["slice_axis"]
        if axis is not None:
            lo[axis] = previous["min_ijk"][axis]
            hi[axis] = lo[axis]+1
        return self.clamp_box(lo, hi, axis)

    def cropped_matrix(self, start_ijk):
        m = self.matrix.copy()
        m[:3, 3] = self.ras(start_ijk)
        return m

    def describe(self, array):
        require(array.shape == self.size[::-1], tr("Select a scalar grayscale image"))
        digest = hashlib.sha256(array.dtype.str.encode("ascii"))
        if array.flags.c_contiguous:
            digest.update(memoryview(array).cast("B"))
        else:
            for plane in array:
                digest.update(np.ascontiguousarray(plane))
        return {"size_ijk": list(self.size), "ijk_to_ras": self.matrix.tolist(), "sha256": digest.hexdigest()}


def box_grip(box, ijk, normal, pixels_per_voxel):
    """Pick a visible corner/edge by press position, independent of the last hover event.

    A signed triple selects the low/high side of each axis. All zeros means
    translate inside the box. None leaves an unrelated click for Slicer.
    """
    lo = np.asarray(box["min_ijk"]) - 0.5
    hi = np.asarray(box["max_ijk_exclusive"]) - 0.5
    if not lo[normal]-1e-6 <= ijk[normal] <= hi[normal]+1e-6:
        return None
    u, v = (normal+1) % 3, (normal+2) % 3
    half = (hi-lo)*pixels_per_voxel*0.5
    pos = (np.asarray(ijk) - (lo+hi)*0.5)*pixels_per_voxel
    inside = abs(pos[u]) <= half[u] and abs(pos[v]) <= half[v]
    # Always leave a draggable interior on a tiny box, even when handles overlap.
    if inside and abs(pos[u]) <= 0.45*half[u] and abs(pos[v]) <= 0.45*half[v]:
        return (0, 0, 0)
    result = (0, 0, 0) if inside else None
    distance = 5.5**2  # logical Qt pixels
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            if not (a or b):
                continue
            d2 = (pos[u] - a*half[u])**2 + (pos[v] - b*half[v])**2
            if d2 > distance:
                continue
            sides = [0, 0, 0]
            sides[u], sides[v] = a, b
            if box["slice_axis"] is not None:
                sides[box["slice_axis"]] = 0
            if any(sides):
                result, distance = tuple(sides), d2
    return result


def box_extents(boxes):
    """Pack the selected box and potential obstacles once for all viewports."""
    bounds = np.asarray([(b["min_ijk"], b["max_ijk_exclusive"]) for b in boxes], dtype=float)
    lo, hi = bounds[:, 0], bounds[:, 1]
    return (lo+hi-1)*0.5, (hi-lo)*0.5


def projected_boxes(extents, ijk_to_xy, dimensions, viewport):
    """Return the selected ROI and nearby obstacles in logical Qt pixels.

    Project all boxes in one batch using half-voxel margins. Slicer XY is
    bottom-up and measured in render pixels, which may differ from Qt pixels.
    """
    width, height = viewport
    if min(width, height, *dimensions[:2]) <= 0:
        return None, ()
    centers, radii = extents
    transform = ijk_to_xy[:3, :3].T
    center = centers @ transform + ijk_to_xy[:3, 3]
    radius = radii @ np.abs(transform)
    cut = np.abs(center[:, 2]) <= radius[:, 2]+1e-6
    if not cut[0]:
        return None, ()
    x, y = width/dimensions[0], height/dimensions[1]
    lo = center[cut, :2] - radius[cut, :2]
    hi = center[cut, :2] + radius[cut, :2]
    rects = np.column_stack((lo[:, 0]*x, height-hi[:, 1]*y, hi[:, 0]*x, height-lo[:, 1]*y))
    return rects[0], rects[1:].tolist()


def toolbar_position(viewport, size, rect=None, margin=8, gap=10):
    """Dock bottom right, moving along the nearest edge to clear the selected ROI."""
    width, height = viewport
    w, h = size
    if w > width or h > height:
        return None
    x, y = max(0, width - w - margin), max(0, height - h - margin)
    if rect is None:
        return x, y
    left, top, right, bottom = rect
    if right + gap <= x or bottom + gap <= y or left >= width or top >= height:
        return x, y
    above, beside = math.floor(top - h - gap), math.floor(left - w - gap)
    if above >= margin and (beside < margin or y - above <= x - beside):
        return x, above
    if beside >= margin:
        return beside, y
    # A zoomed-in box can cover almost the entire view. Clear its handles
    # instead of making the only way to turn them on again disappear.
    return (max(0, min(x, math.floor(right - w - gap))),
            max(0, min(y, math.floor(bottom - h - gap))))


def outside_position(rect, viewport, button, obstacles=(), gap=9, margin=4):
    """Prefer above the ROI. Never cover the ROI or move a tag off-screen."""
    if rect is None:
        return None
    left, top, right, bottom = rect
    width, height = viewport
    w, h = button
    if right < 0 or bottom < 0 or left > width or top > height:
        return None
    max_x, max_y = width-w-margin, height-h-margin
    xs = [min(max_x, max(margin, round(x))) for x in (left, right-w)]
    ys = [min(max_y, max(margin, round(y))) for y in (top, bottom-h)]
    candidates = [(x, y) for y in (math.floor(top-gap-h), math.ceil(bottom+gap)) for x in xs]
    candidates += [(x, y) for x in (math.ceil(right+gap), math.floor(left-gap-w)) for y in ys]
    for x, y in candidates:
        if margin <= x <= max_x and margin <= y <= max_y and all(
                x+w+2 < left or x-2 > right or y+h+2 < top or y-2 > bottom
                for left, top, right, bottom in obstacles):
            return x, y
    return None


def slices_for(start, size):
    return tuple(slice(a, a+n) for a, n in zip(start[::-1], size[::-1]))


def align_document(document, actual, array):
    """Slicer sometimes reverses K to restore right-handedness on volume load.

    Require BOTH the exact flipped affine and the original complete pixel
    digest. General resampling, changes in spacing and registrations are refused.
    """
    original = document["image"]
    result = copy.deepcopy(document)
    flip = False
    if original["size_ijk"] == actual["size_ijk"]:
        source = Geometry(original["size_ijk"], original["ijk_to_ras"])
        n = source.size[2]
        k_swap = np.eye(4)
        k_swap[2, 2], k_swap[2, 3] = -1, n-1
        flip = np.allclose(source.matrix @ k_swap, actual["ijk_to_ras"], rtol=0, atol=1e-5)
    if not flip:
        check_source(original, actual)
        return result, False
    check_source(original, source.describe(array[::-1]))
    result["image"] = actual
    def reverse(pos):
        pos[2] = round(n - 1 - pos[2], 6)
    for obj in result["instances"]:
        if obj["box"]:
            lo, hi = obj["box"]["min_ijk"], obj["box"]["max_ijk_exclusive"]
            lo[2], hi[2] = n-hi[2], n-lo[2]
        if obj["mask"]:
            m = obj["mask"]
            m["start_ijk"][2] = n-m["start_ijk"][2]-m["size_ijk"][2]
        for pos in obj["points"].values():
            reverse(pos)
    for pos in result["points"].values():
        reverse(pos)
    for curve in result["curves"]:
        for pos in curve["points_ijk"]:
            reverse(pos)
    return result, True


def tight_crop(start_ijk, data):
    """Crop without allocating a list of foreground voxels."""
    require(data.ndim == 3, tr("A mask must be a 3D array with one slice for single-frame data"))
    if not data.size or not data.any():
        return None
    bounds = []
    for dim in range(3):
        used = np.flatnonzero(data.any(axis=tuple(i for i in range(3) if i != dim)))
        bounds.append(slice(int(used[0]), int(used[-1] + 1)))
    start = [a + r.start for a, r in zip(start_ijk, bounds[::-1])]
    return start, np.ascontiguousarray(data[tuple(bounds)], dtype=np.uint8)


def threshold_in_box(array, box, low, high, largest=False, seed_ijk=None):
    require(math.isfinite(low) and math.isfinite(high) and low <= high, tr("The lower threshold cannot exceed the upper threshold"))
    validate_box(box, array.shape[::-1])
    lo, hi = box["min_ijk"], box["max_ijk_exclusive"]
    size = [b-a for a, b in zip(lo, hi)]
    connected = largest or seed_ijk is not None
    require(math.prod(size) <= (32_000_000 if connected else 128_000_000), tr("The region is too large. Try a smaller box."))
    region = array[slices_for(lo, size)]
    result = (region >= low) & (region <= high)
    require(result.any(), tr("No voxels in the box match the thresholds. Adjust the range."))
    if connected:
        from scipy import ndimage
        if seed_ijk is not None:
            local = np.floor(np.asarray(seed_ijk)+0.5).astype(int) - lo
            require(np.all((local >= 0) & (local < size)), tr("Click a seed inside the current box"))
            index = tuple(local[::-1])
            require(result[index], tr("The intensity {0:g} is outside the range. Click again or right-click to cancel.", region[index]))
        labelled, count = ndimage.label(result)
        if seed_ijk is not None:
            result = labelled == labelled[index]
        elif count > 1:
            sizes = np.bincount(labelled.ravel())
            result = labelled == int(1 + np.argmax(sizes[1:]))
    return tight_crop(lo, result)
