"""Build synthetic DR fixtures for the optional Slicer checks. No external data.

Development dependencies only: numpy, pydicom 3 and imagecodecs with a lossless
JPEG encoder. Run once, outside Slicer, with an empty destination directory.
"""

import io
import json
from pathlib import Path
import sys
import zipfile

import numpy as np
import pydicom
from pydicom.encaps import encapsulate
import imagecodecs as ic

from test_dr_batch import image_bytes, seg, GROUPS


def pattern(bits, signed, seed, height=48, width=64):
    y, x = np.indices((height, width))
    a = (x * 211 + y * 719 + x * y * 73 + seed * 1291) % (1 << bits)
    a[0, :5] = [0, 1, (1 << (bits - 1)) - 1, 1 << (bits - 1), (1 << bits) - 1]
    if signed:
        a -= 1 << (bits - 1)
    return a.astype(("i" if signed else "u") + ("2" if bits > 8 else "1"))


def render(key, codec, bits, signed, invert, variant, height=48, width=64, precision=None):
    ref = pattern(bits, signed, variant, height, width)
    raw = ref if not signed else (ref.astype("int32") % (1 << bits)).astype("uint16")
    photo = "MONOCHROME1" if invert else "MONOCHROME2"
    scale, offset = (1.5, -512) if variant % 3 == 1 else (1, 0)
    d = pydicom.dcmread(io.BytesIO(image_bytes()))
    d.PatientName = "Synthetic^DoNotForward"
    d.PatientID = "MA-SYNTHETIC-NO-PATIENT"
    d.Modality = ["DX", "CR", "DR"][variant % 3]
    d.PhotometricInterpretation = photo
    d.SOPInstanceUID = d.file_meta.MediaStorageSOPInstanceUID = key
    d.Rows, d.Columns = ref.shape
    d.BitsAllocated = ref.itemsize * 8
    d.BitsStored, d.HighBit = bits, bits - 1
    d.PixelRepresentation = int(signed)
    d.RescaleSlope, d.RescaleIntercept = scale, offset
    d.PixelData = ref.tobytes()
    fragments = 3 if variant % 3 == 2 else 1
    if codec == "rle":
        d.compress(pydicom.uid.RLELossless, generate_instance_uid=False)
    elif codec != "plain":
        if codec in ("57", "70"):
            blob = ic.jpeg_encode(
                raw, lossless=True, predictor=1 if codec == "70" else 6, bitspersample=precision or bits
            )
            assert np.array_equal(ic.jpeg_decode(blob), raw)
        elif codec == "80":
            blob = ic.jpegls_encode(raw, bitspersample=bits)
            assert np.array_equal(ic.jpegls_decode(blob), raw)
        elif codec == "90":
            blob = ic.jpeg2k_encode(ref, codecformat="J2K", bitspersample=bits, reversible=True, numthreads=1)
            assert np.array_equal(ic.jpeg2k_decode(blob), ref)
        else:
            raise ValueError(codec)
        d.file_meta.TransferSyntaxUID = "1.2.840.10008.1.2.4." + codec
        d.PixelData = encapsulate([blob], fragments_per_frame=fragments, has_bot=variant % 2 == 0)
        d["PixelData"].is_undefined_length = True
        d["PixelData"].VR = "OB"
    buf = io.BytesIO()
    d.save_as(buf, enforce_file_format=True)
    return (
        buf.getvalue(),
        ref,
        dict(key=key, codec=codec, bits=bits, signed=signed, invert=invert, scale=scale, offset=offset),
    )


def make(destination):
    dest = Path(destination)
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise FileExistsError("Use an empty test folder")
    (dest / "matrix").mkdir()
    (dest / "six").mkdir()
    records = []
    variants = [(8, False), (12, False), (14, False), (16, False), (12, True), (16, True)]
    with (
        zipfile.ZipFile(dest / "six.zip", "w", zipfile.ZIP_DEFLATED) as images,
        zipfile.ZipFile(dest / "with-masks.zip", "w", zipfile.ZIP_DEFLATED) as paired,
    ):
        for codec in ["70", "57", "80", "90", "rle", "plain"]:
            for i, (bits, signed) in enumerate(variants):
                key = "1.2.826.0.1.3680043.10.999.20261223." + str(len(records) + 101)
                data, ref, rec = render(key, codec, bits, signed, i % 2 == 1, i)
                (dest / "matrix" / (key + ".dcm")).write_bytes(data)
                np.save(dest / "matrix" / (key + ".npy"), ref, allow_pickle=False)
                records.append(rec)
                if codec == "70":
                    folder = dest / "six" / key
                    folder.mkdir()
                    (folder / (key + ".dcm")).write_bytes(data)
                    images.writestr(key + "/" + key + ".dcm", data)
                    paired.writestr(key + "/" + key + ".dcm", data)
                    for role in GROUPS:
                        paired.writestr(key + "/" + key + "_" + role + ".seg.nrrd", seg(role))
    # Odd width/height and a 16-bit container for 12 stored bits.
    for name, shape, precision in [("full", (3073, 2501), 12), ("packed", (303, 415), 16)]:
        key = "1.2.826.0.1.3680043.10.999.20261223." + str(200 + precision)
        data, ref, _ = render(key, "70", 12, False, True, 2, *shape, precision=precision)
        (dest / (name + ".dcm")).write_bytes(data)
        np.save(dest / (name + ".npy"), ref, allow_pickle=False)
    (dest / "matrix.json").write_text(json.dumps(records, indent=2), encoding="utf8")
    print("Synthetic single-frame cases generated:", len(records))


if __name__ == "__main__":
    make(sys.argv[1])
