"""Local single-frame DR worklists. No archive extraction and no DICOM database writes."""

from dataclasses import dataclass
import copy
import gzip
import io
import os
from pathlib import Path, PurePosixPath
import re
import struct
import zipfile

import numpy as np

from . import model, bundle
from .geometry import tight_crop
from .model import require
from .i18n import tr

LIMIT = 128 * 1024**2
MAX_PIXELS = 32 * 1024**2
MAX_MASK_BYTES = 256 * 1024**2


@dataclass
class Entry:
    key: str
    files: dict
    result: Path
    state: str = "new"
    error: str = ""
    signature: object = None
    visited: bool = False

    def status_text(self):
        return {
            "new": tr("To annotate"),
            "predicted": tr("To review"),
            "draft": tr("Draft saved"),
            "complete": tr("Complete"),
        }[self.state]

    def inspect(self, template, expect_masks):
        if self.error:
            return
        if self.result.is_symlink():
            self.error = tr("The result path is a symbolic link.")
            return
        if self.result.exists():
            try:
                require(self.result.is_file(), tr("Invalid result path."))
                self.signature = stamp(self.result)
                with bundle.Bundle(self.result) as reader:
                    require(reader.case["template"] == template, tr("The saved template is different."))
                    self.state = reader.case["status"]
            except Exception as exc:
                self.error = tr("Cannot open the existing result. It has been preserved. {0}", str(exc)[:120])
        elif len(self.files) > 1:
            self.state = "predicted"
        elif expect_masks:
            self.error = tr("Missing segmentation in a batch with masks.")


def stamp(path):
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return st.st_size, st.st_mtime_ns, st.st_ino


class Worklist:
    """Index names once, then read only the selected image and its sidecars."""

    def __init__(self, source, output, template, masks=True):
        model.validate_template(template)
        require(template["modality"] in ("DX", "ANY"), tr("Choose a DX or general template."))
        self.template = copy.deepcopy(template)
        self.task = template["id"]
        self.source, self.output = Path(source).resolve(), Path(output).resolve()
        self.zip = self.source.is_file()
        require(
            (self.zip or self.source.is_dir()) and self.output.is_dir(),
            tr("Select an input and a results folder."),
        )
        require(self.source != self.output, tr("Use a separate folder for results."))
        self.rows, self.orphans, self.file_stamps = [], [], {}
        self.src_stamp = stamp(self.source) if self.zip else None
        images, sidecars = {}, []

        def add(name, size):
            p = PurePosixPath(name)
            if "__MACOSX" in p.parts or any(k.startswith(".") and k != ".." for k in p.parts):
                return
            require(
                not p.is_absolute()
                and ".." not in p.parts
                and "\\" not in name
                and ":" not in name
                and p.as_posix() == name,
                tr("Unsafe path in the input."),
            )
            base, parent = p.name.casefold(), str(p.parent)
            if base.endswith(".dcm"):
                images.setdefault((parent, base[:-4]), []).append((name, size))
            elif masks and base.endswith(".seg.nrrd"):
                sidecars.append((parent, base[:-9], name, size))
            else:
                return
            if not self.zip:
                self.file_stamps[name] = stamp(self.source / name)

        if self.zip:
            with zipfile.ZipFile(self.source) as archive:
                require(len(archive.infolist()) <= 60000, tr("Too many files. Split the batch."))
                for item in archive.infolist():
                    if not item.is_dir():
                        add(item.filename, item.file_size)
        else:
            for base, dirs, files in os.walk(self.source, followlinks=False):
                dirs[:] = [
                    n
                    for n in dirs
                    if not n.startswith(".")
                    and not (Path(base) / n).is_symlink()
                    and (Path(base) / n).resolve() != self.output
                ]
                for name in files:
                    p = Path(base) / name
                    if p.is_symlink() or not p.is_file():
                        continue
                    add(p.relative_to(self.source).as_posix(), p.stat().st_size)
        require(images, tr("No .dcm radiographs found. Choose a folder or ZIP."))
        paired, ambiguous = {}, set()
        for parent, stem, name, size in sorted(sidecars):
            exact = (parent, stem)
            matches = (
                [exact]
                if exact in images
                else [
                    (parent, stem[:i])
                    for i, char in enumerate(stem[:129])
                    if char == "_" and i + 1 < len(stem) and (parent, stem[:i]) in images
                ]
            )
            if len(matches) != 1:
                self.orphans.append(name)
                ambiguous.update(matches)
            else:
                paired.setdefault(matches[0], []).append((name, size))
        seen = {}
        for ident, group in sorted(images.items(), key=lambda item: (item[0][1], item[0][0])):
            image = group[0][0]
            key = PurePosixPath(image).stem
            require(
                re.fullmatch(r"[\w.-]{1,128}", key) and not key.endswith(".") and not key.startswith("."),
                tr("Use a case ID of up to 128 letters, digits, dots, underscores or hyphens."),
            )
            result = self.output / (key + "_" + self.task + bundle.SUFFIX)
            parts = paired.get(ident, [])
            files = {"image": image}
            files.update({f"mask{i}": item[0] for i, item in enumerate(parts)})
            row = Entry(key, files, result)
            if len(group) != 1 or len({p[0].casefold() for p in parts}) != len(parts):
                row.error = tr("Duplicate image or segmentation name.")
            elif ident in ambiguous:
                row.error = tr("A segmentation matches multiple images. Separate the cases into folders.")
            elif len(parts) > model.MAX_INSTANCES or any(not 0 < n <= LIMIT for _, n in group + parts):
                row.error = tr("Too many masks, or a file is empty or exceeds 128 MiB.")
            if key.casefold() in seen:
                row.error = seen[key.casefold()].error = tr("Duplicate case ID across folders.")
            seen[key.casefold()] = row
            row.inspect(self.template, bool(sidecars))
            self.rows.append(row)

    def _read(self, name, z):
        if z:
            with z.open(name) as stream:
                raw = stream.read(LIMIT + 1)
        else:
            p = (self.source / name).resolve()
            require(self.source in p.parents and p.is_file(), tr("Cannot find an input file."))
            require(stamp(p) == self.file_stamps[name], tr("An input file changed. Reopen the batch."))
            with p.open("rb") as stream:
                raw = stream.read(LIMIT + 1)
            require(
                stamp(p) == self.file_stamps[name],
                tr("An input file changed while reading. Reopen the batch."),
            )
        require(0 < len(raw) <= LIMIT, tr("The input file is empty or too large."))
        return raw

    def read(self, index):
        row = self.rows[index]
        require(not row.error, row.error)
        require(
            stamp(row.result) == row.signature, tr("The result has changed. Reopen the batch and check it.")
        )
        if self.zip:
            require(stamp(self.source) == self.src_stamp, tr("The ZIP has changed. Reopen the batch."))
        archive = zipfile.ZipFile(self.source) if self.zip else None
        try:
            pixels, matrix, window, inverse = read_dr(self._read(row.files["image"], archive))
            crops = []
            if row.signature is None:
                budget = MAX_MASK_BYTES
                for role, path in row.files.items():
                    if role == "image":
                        continue
                    try:
                        more = decode_seg(
                            self._read(path, archive), self.template, pixels.shape, matrix, budget
                        )
                    except (OSError, KeyError, ValueError, TypeError, EOFError) as exc:
                        raise model.ValidationError(
                            tr("Cannot read {0}. {1}", PurePosixPath(path).name, str(exc))
                        ) from exc
                    crops.extend(more)
                    require(len(crops) <= model.MAX_INSTANCES, tr("Instance limit reached"))
                    budget -= sum(crop[1].nbytes for _, crop in more)
            return pixels, matrix, window, inverse, crops
        finally:
            if archive:
                archive.close()


def window_preset(d):
    """Read matching width/center alternatives, never mix two presets."""

    def values(value):
        if value is None:
            return ()
        return value if hasattr(value, "__iter__") and not isinstance(value, str) else (value,)

    widths, levels = values(d.get("WindowWidth")), values(d.get("WindowCenter"))
    if len(widths) != len(levels):
        return None
    for width, level in zip(widths, levels):
        try:
            width, level = float(width), float(level)
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite([width, level]).all() and (
            width >= 1 or (d.get("VOILUTFunction") == "LINEAR_EXACT" and width > 0)
        ):
            return width, level
    return None


# Lossless JPEG process 14, its predictor-1 profile, JPEG-LS and JPEG 2000.
LOSSLESS_UIDS = {"1.2.840.10008.1.2.4." + uid for uid in ("57", "70", "80", "90")}


def compressed_frame(d):
    """Check one complete codestream and its dimensions before passing it to a native decoder."""
    from pydicom import encaps

    uid = str(d.file_meta.TransferSyntaxUID)
    require(
        uid in LOSSLESS_UIDS and int(d.get("NumberOfFrames", 1)) == 1,
        tr("Expected one losslessly compressed frame."),
    )
    try:
        if hasattr(encaps, "generate_fragmented_frames"):
            frames = encaps.generate_fragmented_frames(d.PixelData, number_of_frames=1)
        else:
            frames = encaps.generate_pixel_data(d.PixelData, nr_frames=1)
        fragments = next(frames)
        more = next(frames, None)
    except (ValueError, TypeError, OSError, StopIteration, AttributeError, struct.error) as exc:
        raise model.ValidationError(tr("Invalid compressed frame structure.")) from exc
    # With an empty offset table, a file incorrectly declaring just one frame
    # can make pydicom join two complete images as if they were fragments.
    end = (b"\xff\xd9", b"\xff\xd9\x00")
    start = b"\xff\x4f" if uid.endswith(".90") else b"\xff\xd8"
    require(
        more is None
        and not any(a.endswith(end) and b.startswith(start) for a, b in zip(fragments, fragments[1:])),
        tr("More than one compressed frame was found."),
    )
    data = b"".join(fragments)
    require(data.endswith(end), tr("The compressed frame is incomplete."))
    # GDCM uses the DICOM dimensions for allocation. Compare them to SOF or SIZ first.
    if uid.endswith(".90"):
        require(len(data) >= 45 and data.startswith(b"\xff\x4f\xff\x51"), tr("Invalid JPEG 2000 header."))
        x1, y1, x0, y0 = struct.unpack_from(">IIII", data, 8)
        width, height = x1 - x0, y1 - y0
        channels = int.from_bytes(data[40:42], "big")
        precision = (data[42] & 127) + 1
    else:
        require(data.startswith(b"\xff\xd8"), tr("Invalid JPEG header."))
        pos = 2
        marker = 0xF7 if uid.endswith(".80") else 0xC3
        while pos + 10 <= len(data) and data[pos] == 0xFF:
            if data[pos + 1] == 0xFF:
                pos += 1
                continue
            length = int.from_bytes(data[pos + 2 : pos + 4], "big")
            require(length >= 2 and pos + length + 2 <= len(data), tr("Invalid JPEG marker length."))
            if data[pos + 1] == marker:
                require(length >= 11, tr("Incomplete JPEG frame header."))
                precision, height, width, channels = struct.unpack_from(">BHHB", data, pos + 4)
                break
            require(data[pos + 1] not in (0xDA, 0xD9), tr("JPEG coding does not match the declared format."))
            pos += length + 2
        else:
            raise model.ValidationError(tr("Missing lossless JPEG frame header."))
    require(
        (height, width, channels) == (d.Rows, d.Columns, 1) and 0 < precision <= d.BitsAllocated,
        tr("Compressed dimensions, channels or bit depth do not match the image."),
    )
    return data


def stored_pixels(d):
    """Return stored samples, leaving rescale and display inversion to the caller."""
    uid = str(d.file_meta.TransferSyntaxUID)
    frame = compressed_frame(d) if uid in LOSSLESS_UIDS else None
    try:
        return np.asarray(d.pixel_array)
    except OverflowError as exc:
        # pydicom 2.x's Pillow handler can overflow at signed JPEG 2000's level shift.
        if not (uid.endswith(".4.90") and frame is not None and d.PixelRepresentation == 1):
            raise model.ValidationError(tr("Numeric overflow while decoding pixels.")) from exc
    except (RuntimeError, ImportError) as exc:
        if frame is None:
            raise model.ValidationError(
                tr("Cannot decode this format. Check the image in the Slicer DICOM browser.")
            ) from exc
    return gdcm_pixels(d, frame)


def gdcm_pixels(d, codestream):
    import pydicom
    from pydicom.encaps import encapsulate

    # Slicer bundles GDCM through SimpleITK even without the gdcm Python bindings.
    # Only pass the compressed frame and pixel format to avoid double rescaling,
    # MONOCHROME1 inversion and copying identifying DICOM tags into the temp file.
    import tempfile
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import SecondaryCaptureImageStorage, generate_uid

    meta = FileMetaDataset()
    meta.TransferSyntaxUID = d.file_meta.TransferSyntaxUID
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    with tempfile.TemporaryDirectory(prefix="medanno-") as temp:
        path = str(Path(temp) / "frame.dcm")
        frame = FileDataset(path, {}, file_meta=meta, preamble=bytes(128))
        frame.SOPClassUID = meta.MediaStorageSOPClassUID
        frame.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
        frame.Modality = "OT"
        frame.PhotometricInterpretation = "MONOCHROME2"
        for tag in (
            "SamplesPerPixel",
            "Rows",
            "Columns",
            "BitsAllocated",
            "BitsStored",
            "HighBit",
            "PixelRepresentation",
        ):
            setattr(frame, tag, getattr(d, tag))
        frame.PixelData = encapsulate([codestream])
        frame["PixelData"].VR = "OB"
        frame["PixelData"].is_undefined_length = True
        # 5.10.0 bundles pydicom 2.4, 5.12.4 bundles 3.0.
        if int(pydicom.__version__.split(".", 1)[0]) >= 3:
            frame.save_as(path, enforce_file_format=True)
        else:
            frame.is_little_endian, frame.is_implicit_VR = True, False
            frame.save_as(path, write_like_original=False)
        try:
            import SimpleITK as sitk

            data = sitk.GetArrayFromImage(sitk.ReadImage(path, imageIO="GDCMImageIO"))
        except (ImportError, RuntimeError) as exc:
            raise model.ValidationError(
                tr("Lossless decoding failed. Check the original image and SimpleITK installation.")
            ) from exc
    require(data.shape == (1, int(d.Rows), int(d.Columns)), tr("Decoded dimensions do not match the image."))
    require(
        data.dtype.kind == ("i" if d.PixelRepresentation else "u") and data.itemsize * 8 == d.BitsAllocated,
        tr("The decoded pixel type does not match the image."),
    )
    return data[0]


def read_dr(raw):
    import pydicom

    d = pydicom.dcmread(io.BytesIO(raw))
    require(
        d.get("Modality") in ("CR", "DX", "DR")
        and int(d.get("NumberOfFrames", 1)) == 1
        and int(d.SamplesPerPixel) == 1
        and d.PhotometricInterpretation in ("MONOCHROME1", "MONOCHROME2"),
        tr("Batch accepts only single-frame grayscale DR, DX or CR images."),
    )
    require(
        0 < int(d.Rows) * int(d.Columns) <= MAX_PIXELS and int(d.BitsAllocated) in (8, 16),
        tr("Unsupported dimensions or bit depth."),
    )
    require(
        "PixelData" in d and getattr(d.file_meta, "TransferSyntaxUID", None),
        tr("Missing DICOM pixel data or transfer syntax."),
    )
    require(
        0 < int(d.BitsStored) <= int(d.BitsAllocated)
        and int(d.HighBit) == int(d.BitsStored) - 1
        and int(d.PixelRepresentation) in (0, 1),
        tr("Inconsistent bit depth, high bit or signedness."),
    )
    spacing = d.get("PixelSpacing") or d.get("ImagerPixelSpacing")
    require(
        spacing is not None and len(spacing) == 2 and min(map(float, spacing)) > 0,
        tr("Missing or invalid pixel spacing."),
    )
    x, y = np.array(d.get("ImageOrientationPatient", [1, 0, 0, 0, 1, 0]), dtype=float).reshape(2, 3)
    axes = np.stack((x, y))
    require(
        np.isfinite(axes).all() and np.allclose(axes @ axes.T, np.eye(2), atol=1e-4),
        tr("The image axes are not orthonormal."),
    )
    m = np.eye(4)
    m[:3, :3] = np.column_stack((x * float(spacing[1]), y * float(spacing[0]), np.cross(x, y)))
    m[:3, 3] = d.get("ImagePositionPatient", [0, 0, 0])
    m[:2] *= -1  # LPS to RAS. Pixel indices and left/right stay unchanged.
    require(np.isfinite(m).all(), tr("Invalid spacing, origin or orientation."))
    window = window_preset(d)
    # VOI LUT and window presets are alternative display choices.
    require(
        "ModalityLUTSequence" not in d
        and ("VOILUTSequence" not in d or window is not None)
        and d.get("VOILUTFunction", "LINEAR") in ("LINEAR", "LINEAR_EXACT"),
        tr("Unsupported grayscale LUT. Check this image in the Slicer DICOM browser."),
    )
    a = stored_pixels(d)
    require(a.shape == (d.Rows, d.Columns), tr("Stored dimensions do not match the image."))
    slope, intercept = float(d.get("RescaleSlope", 1)), float(d.get("RescaleIntercept", 0))
    require(np.isfinite([slope, intercept]).all() and slope != 0, tr("Invalid intensity transform."))
    if slope != 1 or intercept != 0:
        a = a.astype(np.float32) * slope + intercept
        require(np.isfinite(a).all(), tr("Intensity transform out of range."))
    return np.ascontiguousarray(a[None]), m, window, d.PhotometricInterpretation == "MONOCHROME1"


def vector(txt):
    arr = np.asarray([float(n) for n in txt.strip("()").split(",")])
    require(arr.shape == (3,) and np.isfinite(arr).all(), tr("Invalid segmentation space vector."))
    return arr


def decode_seg(raw, template, shape, matrix, budget=MAX_MASK_BYTES):
    """Read only embedded scalar labelmaps with a full, matching, single-frame grid."""
    cut = re.search(b"\r?\n\r?\n", raw[:262144])
    require(cut and raw.startswith(b"NRRD000"), tr("The segmentation is not a valid NRRD file."))
    hdr = {}
    for line in raw[: cut.start()].decode("utf8").splitlines()[1:]:
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        require(sep and key not in hdr, tr("Invalid or duplicate NRRD field."))
        hdr[key] = value.lstrip("=").strip()
    require(
        hdr["dimension"] == "3" and tuple(map(int, hdr["sizes"].split())) == shape[::-1],
        tr("Mask dimensions differ. Automatic resizing is disabled."),
    )
    require(
        hdr["space"].lower() in ("left-posterior-superior", "lps")
        and hdr.get("Segmentation_ReferenceImageExtentOffset", "0 0 0") == "0 0 0"
        and not {"data file", "datafile", "line skip", "byte skip"}.intersection(hdr),
        tr("Use an embedded LPS segmentation on the full image grid."),
    )
    m = np.eye(4)
    directions = re.findall(r"\([^)]+\)", hdr["space directions"])
    require(len(directions) == 3, tr("Invalid direction matrix."))
    m[:3, :3] = np.column_stack([vector(x) for x in directions])
    m[:3, 3] = vector(hdr["space origin"])
    m[:2] *= -1
    require(
        np.allclose(m, matrix, rtol=0, atol=1e-5),
        tr("The mask orientation, origin or spacing differs from the image."),
    )
    kind = {
        "unsigned short": "u2",
        "ushort": "u2",
        "uint16": "u2",
        "uint16_t": "u2",
        "uchar": "u1",
        "unsigned char": "u1",
        "uint8": "u1",
        "uint8_t": "u1",
    }.get(hdr["type"].lower())
    require(
        kind and hdr.get("endian", "little") in ("little", "big"),
        tr("Unsupported labelmap type or byte order."),
    )
    dtype = np.dtype((">" if hdr.get("endian") == "big" else "<") + kind)
    size = int(np.prod(shape)) * dtype.itemsize
    data = raw[cut.end() :]
    require(hdr["encoding"] in ("gzip", "gz", "raw"), tr("Only gzip and raw encoding are supported."))
    if hdr["encoding"] != "raw":
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            data = f.read(size + 1)
    require(len(data) == size, tr("Unexpected segmentation payload size."))
    a = np.frombuffer(data, dtype=dtype).reshape(shape)
    classes = template["classes"]
    ids = {c["id"] for c in classes}
    labels = {}
    for key, name in hdr.items():
        if not re.fullmatch(r"Segment\d+_Name", key):
            continue
        prefix = key[:-4]
        val = int(hdr[prefix + "LabelValue"])
        require(
            0 < val <= np.iinfo(dtype).max and val not in labels and hdr.get(prefix + "Layer", "0") == "0",
            tr("Invalid segmentation layer or label value."),
        )
        # Prefer language-independent IDs. A display name must be unambiguous.
        candidates = [name] if name in ids else [c["id"] for c in classes if c["name"] == name]
        require(len(candidates) == 1, tr("Unknown or ambiguous segment name {0}. Use the class ID.", name))
        labels[val] = candidates[0]
    require(
        labels
        and len(labels) <= model.MAX_INSTANCES
        and set(np.flatnonzero(np.bincount(a.ravel()))) - {0} <= set(labels),
        tr("The segmentation contains undeclared labels or too many segments."),
    )
    crops = []
    for value, class_id in labels.items():
        crop = tight_crop([0, 0, 0], a == value)
        if crop is not None:
            budget -= crop[1].nbytes
            require(budget >= 0, tr("The masks exceed the memory limit."))
            crops.append((class_id, crop))
    require(crops, tr("The segmentation contains no labeled pixels."))
    return crops
