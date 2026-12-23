"""Atomic, local annotation bundles. No extraction or external file references.

NIfTI-1 single-file binary masks use an explicit sform. Only our own bounded
uint8 profile is accepted on import. No implicit orientation or label merging.
"""
from contextlib import contextmanager
import copy
import gzip
import hashlib
import math
import os
from pathlib import Path
import struct
import tempfile
import zipfile
import numpy as np

from .activity import encode_comment, read_comment
from .geometry import Geometry, tight_crop
from .model import (MAX_DOCUMENT_BYTES, MAX_INSTANCES, check_source, decode, encode,
                    require, review, validate_mask, validate_template)

from .i18n import tr

MAX_MASK = 512 * 1024**2
MAX_TOTAL = 2 * 1024**3
MANIFEST = "annotations.json"
SUFFIX = ".medanno.zip"


@contextmanager
def atomic_target(path, *, before_replace=None):
    dest = Path(path)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".medanno-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        if before_replace:
            before_replace()
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_template(path, template):
    validate_template(template)
    require(str(path).lower().endswith(".json"), tr("Save templates with a .json extension"))
    with atomic_target(path) as target:
        target.write((encode(template, True) + "\n").encode("utf-8"))


def nifti_header(size, affine):
    """Standard little-endian NIfTI-1, XYZ in mm, one channel, no extensions."""
    buf = bytearray(352)
    struct.pack_into("<i", buf, 0, 348)
    struct.pack_into("<8h", buf, 40, 3, *size, 1, 1, 1, 1)
    struct.pack_into("<hh", buf, 70, 2, 8)  # DT_UINT8
    zooms = np.linalg.norm(affine[:3, :3], axis=0)
    struct.pack_into("<8f", buf, 76, 1.0, *zooms, 1, 1, 1, 1)
    struct.pack_into("<ff", buf, 108, 352.0, 1.0)
    buf[123] = 2  # NIFTI_UNITS_MM
    struct.pack_into("<hh", buf, 252, 0, 1)  # sform = scanner anatomical
    struct.pack_into("<12f", buf, 280, *affine[:3, :].flatten())
    buf[344:348] = b"n+1\0"
    return bytes(buf)


def mask_path(instance):
    return "masks/" + instance["id"] + ".nii.gz"


def describe_mask(start, data):
    require(data.nbytes <= MAX_MASK and data.flags.c_contiguous
            and data.dtype == np.uint8 and data.max() == 1, tr("Use a nonempty binary mask. Each crop must fit within 512 MiB."))
    return {"start_ijk": list(start), "size_ijk": list(data.shape[::-1]),
            "voxel_count": int(np.count_nonzero(data)), "sha256": hashlib.sha256(data).hexdigest()}


def write_bundle(path, case, get_mask, complete=False, *, activity=None, before_replace=None):
    """get_mask(id) returns (start_ijk, data_kji) or None. Peak I/O is one mask."""
    require(str(path).lower().endswith(SUFFIX), tr("Save as a {0} file", SUFFIX))
    doc = copy.deepcopy(case)
    doc["status"] = "complete" if complete else "draft"
    for obj in doc["instances"]:
        obj["mask"] = None
    review(doc)
    image = doc["image"]
    geom = Geometry(image["size_ijk"], image["ijk_to_ras"])
    total = 0
    with atomic_target(path, before_replace=before_replace) as out, zipfile.ZipFile(out, "w", allowZip64=True) as z:
        for obj in doc["instances"]:
            crop = get_mask(obj["id"])
            if crop is None:
                continue
            start, data = crop
            require(data.dtype in (np.dtype("uint8"), np.dtype("bool")), tr("Mask data must be uint8 or bool"))
            crop = tight_crop(start, data)
            if crop is None:
                continue
            start, data = crop
            mask = obj["mask"] = describe_mask(start, data)
            validate_mask(mask, geom.size)
            total += data.nbytes
            require(total <= MAX_TOTAL, tr("Masks exceed 2 GiB. Split the annotations into smaller tasks."))
            with z.open(mask_path(obj), "w") as entry, gzip.GzipFile(
                    filename="", mode="wb", fileobj=entry, compresslevel=3, mtime=0) as compressed:
                compressed.write(nifti_header(mask["size_ijk"], geom.cropped_matrix(start)))
                compressed.write(memoryview(data).cast("B"))
            del data, crop
        issues = review(doc)
        if complete:
            require(not issues, tr("Complete the following items\n") + "\n".join(issues))
        payload = (encode(doc, True) + "\n").encode("utf-8")
        require(len(payload) <= MAX_DOCUMENT_BYTES, tr("Annotation data exceeds 16 MiB. Split the task."))
        z.writestr(MANIFEST, payload, compress_type=zipfile.ZIP_DEFLATED)
        # Older strict readers reject extra members and extra keys in annotations.json.
        if activity is not None:
            z.comment = encode_comment(activity)
    return doc


class Bundle:
    """Read and validate the manifest before adding any content to a scene."""
    def __init__(self, path, expected=None):
        self.path = path
        self.expected = expected

    def __enter__(self):
        self.zip = zipfile.ZipFile(self.path, "r")
        try:
            self._inspect()
            self.activity = read_comment(self.zip.comment)
        except Exception:
            self.zip.close()
            raise
        return self

    def __exit__(self, *exc):
        self.zip.close()

    def _inspect(self):
        items = self.zip.infolist()
        names = {i.filename for i in items}
        require(0 < len(items) <= MAX_INSTANCES+1 and len(items) == len(names) and MANIFEST in names,
                tr("The archive is missing annotations.json or has duplicate entries"))
        require(all(not (i.flag_bits & 1) and i.compress_type in (0, 8) for i in items),
                tr("Open an unencrypted MedAnnotator bundle"))
        require(self.zip.getinfo(MANIFEST).file_size <= MAX_DOCUMENT_BYTES, tr("The annotation manifest is too large"))
        doc = self.case = decode(self.zip.read(MANIFEST))
        self.issues = review(doc)
        if doc["status"] == "complete":
            require(not self.issues, tr("A completed bundle contains missing fields. Check the file."))
        image = doc["image"]
        if self.expected:
            check_source(image, self.expected)
        self.geometry = Geometry(image["size_ijk"], image["ijk_to_ras"])
        masks = {mask_path(obj): obj["mask"] for obj in doc["instances"] if obj["mask"]}
        require(names == set(masks) | {MANIFEST}, tr("The bundle has missing masks or unexpected files"))
        total = 0
        for name, m in masks.items():
            n = math.prod(m["size_ijk"])
            total += n
            require(n <= MAX_MASK and total <= MAX_TOTAL, tr("Mask exceeds the size limit"))
            require(self.zip.getinfo(name).file_size <= n*1.01 + 4096, tr("Invalid compressed mask length"))

    def mask(self, instance):
        meta = instance["mask"]
        if not meta:
            return None
        start, size = meta["start_ijk"], meta["size_ijk"]
        header = nifti_header(size, self.geometry.cropped_matrix(start))
        length = math.prod(size)
        with self.zip.open(mask_path(instance)) as entry, gzip.GzipFile(fileobj=entry, mode="rb") as f:
            require(f.read(352) == header, tr("The NIfTI orientation, data type or size does not match the annotation"))
            payload = f.read(length + 1)
            require(len(payload) == length and hashlib.sha256(payload).hexdigest() == meta["sha256"],
                    tr("The mask is incomplete or failed verification"))
        data = np.frombuffer(payload, dtype=np.uint8).reshape(size[::-1])
        require(data.max() == 1 and int(np.count_nonzero(data)) == meta["voxel_count"], tr("The mask voxel count is inconsistent"))
        return start, data

    def verify(self):
        for obj in self.case["instances"]:
            self.mask(obj)
        return self.case
