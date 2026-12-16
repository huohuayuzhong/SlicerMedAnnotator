"""Small, oriented binary labelmaps between Slicer and independent instances."""
import numpy as np
import vtk
from vtk.util import numpy_support
import slicer

from .geometry import tight_crop
from .model import require

from .i18n import tr


def set_crop(node, sid, geometry, start_ijk, data):
    require(node.GetSegmentation().GetSegment(sid) is not None, tr("The instance mask has been removed"))
    require(data.ndim == 3 and data.size > 0 and data.max() == 1 and data.min() >= 0,
            tr("Provide a nonempty binary mask"))
    extent = []
    for start, count, n in zip(start_ijk, data.shape[::-1], geometry.size):
        require(0 <= start and start+count <= n, tr("Mask extends outside the image"))
        extent.extend((int(start), int(start+count-1)))
    image = slicer.vtkOrientedImageData()
    image.SetExtent(*extent)
    image.SetGeometryFromImageToWorldMatrix(slicer.util.vtkMatrixFromArray(geometry.matrix))
    scalars = numpy_support.numpy_to_vtk(np.ascontiguousarray(data, dtype=np.uint8).ravel(), deep=True)
    scalars.SetName("ImageScalars")
    image.GetPointData().SetScalars(scalars)
    logic = slicer.modules.segmentations.logic()
    require(logic.SetBinaryLabelmapToSegment(image, node, sid, logic.MODE_REPLACE),
            tr("Could not write the mask to Slicer"))


def has_voxels(node, sid):
    """A fast hint for the list. Full geometry and counts are checked on export."""
    if not node or not node.GetSegmentation().GetSegment(sid):
        return False
    rep = node.GetBinaryLabelmapInternalRepresentation(sid)
    return bool(rep and rep.GetNumberOfPoints() and rep.GetPointData().GetScalars())


def get_crop(node, sid, geometry):
    if not node or not node.GetSegmentation().GetSegment(sid):
        return None
    require(not node.GetParentTransformNode(), tr("Remove the extra transform from the segmentation before saving"))
    binary = slicer.vtkOrientedImageData()
    require(node.GetBinaryLabelmapRepresentation(sid, binary),
            tr("Restore the binary labelmap before saving"))
    if not binary.GetNumberOfPoints() or not binary.GetPointData().GetScalars():
        return None
    matrix = vtk.vtkMatrix4x4()
    binary.GetImageToWorldMatrix(matrix)
    relative = geometry.inverse @ slicer.util.arrayFromVTKMatrix(matrix)
    offset = relative[:3, 3]
    k_flipped = np.allclose(relative[:3, :3], np.diag([1, 1, -1]), rtol=0, atol=1e-5)
    require((k_flipped or np.allclose(relative[:3, :3], np.eye(3), rtol=0, atol=1e-5))
            and np.allclose(offset, offset.round(), atol=1e-4, rtol=0),
            tr("The mask grid differs from the image. Set the image as the reference geometry."))
    start = (np.array(binary.GetExtent()[::2]) + offset.round().astype(int)).tolist()
    data = numpy_support.vtk_to_numpy(binary.GetPointData().GetScalars()).reshape(binary.GetDimensions()[::-1])
    if k_flipped:
        start[2] = int(round(offset[2])) - binary.GetExtent()[5]
        data = data[::-1]
    crop = tight_crop(start, data != 0)
    if crop is not None:
        corner, cropped = crop
        require(all(0 <= a and a+b <= n for a, b, n in zip(corner, cropped.shape[::-1], geometry.size)),
                tr("Correct the mask outside the image bounds"))
    return crop


def segment_at(node, sid, ras):
    """Probe the shared labelmap without creating a full-volume mask."""
    if not has_voxels(node, sid):
        return False
    data = node.GetBinaryLabelmapInternalRepresentation(sid)
    m = vtk.vtkMatrix4x4()
    data.GetImageToWorldMatrix(m)
    m.Invert()
    ijk = np.floor(np.asarray(m.MultiplyPoint((*ras, 1))[:3]) + 0.5).astype(int).tolist()
    ext = data.GetExtent()
    if any(q < lo or q > hi for q, lo, hi in zip(ijk, ext[::2], ext[1::2])):
        return False
    value = node.GetSegmentation().GetSegment(sid).GetLabelValue()
    return int(data.GetScalarComponentAsDouble(*ijk, 0)) == value
