"""Synthetic DR fixtures. No clinical images or machine-specific paths."""

import gzip
import io
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "MedAnnotator"))
from MedAnnotatorLib import dr_batch as dr, model, i18n

try:
    import pydicom
except ImportError:
    pydicom = None


GROUPS = {"objects": ("lesion", "anatomy"), "extra": ("other",)}


def dx():
    return model.read_template(ROOT / "MedAnnotator/Resources/Templates/04_dx.json")


def image_bytes(delta=0, **overrides):
    d = pydicom.dataset.Dataset()
    d.file_meta = pydicom.dataset.FileMetaDataset()
    d.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    d.SOPClassUID = pydicom.uid.DigitalXRayImageStorageForPresentation
    d.SOPInstanceUID = pydicom.uid.generate_uid()
    d.Rows, d.Columns = 48, 64
    d.PhotometricInterpretation = "MONOCHROME2"
    d.Modality = "DX"
    d.SamplesPerPixel = 1
    d.BitsAllocated, d.BitsStored, d.HighBit, d.PixelRepresentation = 16, 12, 11, 0
    d.ImagerPixelSpacing = [0.25, 0.5]
    d.WindowWidth, d.WindowCenter = [1024, 256], [512, 128]
    d.PixelData = (np.arange(d.Rows * d.Columns, dtype="<u2") + delta).tobytes()
    for k, v in overrides.items():
        if v is None:
            delattr(d, k)
        else:
            setattr(d, k, v)
    stream = io.BytesIO()
    if int(pydicom.__version__.split(".")[0]) >= 3:
        pydicom.dcmwrite(stream, d, enforce_file_format=True)
    else:
        d.is_little_endian, d.is_implicit_VR = True, False
        pydicom.dcmwrite(stream, d, write_like_original=False)
    return stream.getvalue()


def seg(role, compressed=True, change=None, extra=None):
    names = GROUPS[role]
    pixels = np.zeros((1, 48, 64), dtype="<u2")
    header = [
        "NRRD0005",
        "dimension: 3",
        "sizes: 64 48 1",
        "space: left-posterior-superior",
        "space origin: (0,0,0)",
        "space directions: (0.5,0,0) (0,0.25,0) (0,0,1)",
        "encoding: " + ("gzip" if compressed else "raw"),
        "type: unsigned short",
        "endian: little",
    ]
    if extra:
        header.append(extra)
    for ix, name in enumerate(reversed(names)):
        n = names.index(name)
        start = "Segment%d_" % ix
        header.extend([start + "Name:=" + name, start + "LabelValue:=" + str(n + 7), start + "Layer:=0"])
        pixels[0, n + 5, 8:22] = n + 7
    if change:
        change(pixels)
    body = pixels.tobytes()
    return ("\n".join(header) + "\n\n").encode() + (gzip.compress(body) if compressed else body)


def populate(src, key, **kw):
    folder = src / key
    folder.mkdir()
    (folder / (key + ".dcm")).write_bytes(image_bytes(**kw))
    for role in GROUPS:
        (folder / (key + "_" + role + ".seg.nrrd")).write_bytes(seg(role))
    return folder


class InputTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.configure, i18n.language())
        i18n.configure("en")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / "输入"
        self.out = self.src.parent / "结果"
        self.src.mkdir()
        self.out.mkdir()
        self.path = self.src.parent / "批次.zip"
        self.mat = np.diag([-0.5, -0.25, 1.0, 1.0])
        self.shape = (1, 48, 64)

    def decode(self, raw):
        return dr.decode_seg(raw, dx(), self.shape, self.mat)

    def test_reordered_names_and_values(self):
        for compressed in (True, False):
            for kind, names in GROUPS.items():
                crops = dict(dr.decode_seg(seg(kind, compressed), dx(), self.shape, self.mat))
                self.assertEqual(set(crops), set(names))
                for n, name in enumerate(names):
                    start, crop = crops[name]
                    self.assertEqual(start, [8, 5 + n, 0])
                    self.assertEqual(int(crop.sum()), 14)

    def test_invalid_grid(self):
        raw = seg("objects")
        for a, b in [
            (b"sizes: 64", b"sizes: 65"),
            (b"(0,0,0)", b"(1,0,0)"),
            (b"(0.5,0,0)", b"(-0.5,0,0)"),
            (b"0.25", b"0.26"),
            (b"dimension: 3", b"dimension: 4"),
            (b"left-posterior-superior", b"ras"),
        ]:
            with self.subTest(value=b), self.assertRaises(model.ValidationError):
                self.decode(raw.replace(a, b))
        for extra in [
            "data file: elsewhere.raw",
            "line skip: 1",
            "byte skip: 1",
            "Segmentation_ReferenceImageExtentOffset:=2 0 0",
            "sizes: 64 48 1",
        ]:
            with self.subTest(extra=extra), self.assertRaises(model.ValidationError):
                self.decode(seg("objects", extra=extra))

    def test_invalid_labels_layer_size_and_undeclared_pixels(self):
        raw = seg("objects")
        for item in [
            raw.replace(b"anatomy", b"missing"),
            raw.replace(b"Value:=8", b"Value:=7"),
            raw.replace(b"Layer:=0", b"Layer:=1"),
            seg("objects", False)[:-2],
            seg("objects", False) + b"x",
            seg("objects", change=lambda a: a.fill(0)),
            seg("objects", change=lambda a: a.fill(42)),
        ]:
            with self.assertRaises(model.ValidationError):
                self.decode(item)

    def test_matching_template_ids_names_and_separate_instances(self):
        raw = seg("objects")
        self.assertEqual(
            [k for k, _ in self.decode(raw.replace(b"lesion", b"Lesion"))], ["anatomy", "lesion"]
        )
        repeated = self.decode(raw.replace(b"anatomy", b"lesion"))
        self.assertEqual([k for k, _ in repeated], ["lesion", "lesion"])
        self.assertNotEqual(repeated[0][1][0], repeated[1][1][0])
        t = dx()
        t["classes"][1]["name"] = "Lesion"
        with self.assertRaises(model.ValidationError):
            dr.decode_seg(raw.replace(b"lesion", b"Lesion"), t, self.shape, self.mat)
        with self.assertRaises(model.ValidationError):
            dr.decode_seg(raw, dx(), self.shape, self.mat, budget=6)

    def test_duplicate_and_incomplete_cases(self):
        with zipfile.ZipFile(self.path, "w") as z:
            for name in ("A.dcm", "B.dcm", "dir/b.dcm", "A_group.seg.nrrd", "C.dcm", "O.seg.nrrd"):
                z.writestr(name, b"sample")
        w = dr.Worklist(self.path, self.out, dx())
        self.assertEqual(len(w.rows), 4)
        self.assertEqual(len(w.orphans), 1)
        self.assertEqual(sum(bool(e.error) for e in w.rows), 3)
        self.assertEqual(w.rows[0].state, "predicted")
        w = dr.Worklist(self.path, self.out, dx(), masks=False)
        self.assertEqual(sum(bool(e.error) for e in w.rows), 2)
        self.assertFalse(w.orphans)

    def test_prefix_collisions_and_exact_pairs(self):
        with zipfile.ZipFile(self.path, "w") as z:
            for name in ("case.dcm", "case_A.dcm", "case_A_v2.seg.nrrd"):
                z.writestr(name, b"sample")
        w = dr.Worklist(self.path, self.out, dx())
        self.assertEqual(len(w.orphans), 1)
        self.assertTrue(all(e.error for e in w.rows))
        with zipfile.ZipFile(self.path, "w") as z:
            for name in ("case.dcm", "case_A.dcm", "case_A.seg.nrrd", "case.seg.nrrd"):
                z.writestr(name, b"sample")
        w = dr.Worklist(self.path, self.out, dx())
        self.assertTrue(all(not e.error and len(e.files) == 2 for e in w.rows))
        self.assertEqual(w.rows[1].files["mask0"], "case_A.seg.nrrd")

    def test_template_and_output_boundaries(self):
        (self.src / "A.dcm").write_bytes(b"sample")
        t = dx()
        with self.assertRaises(model.ValidationError):
            dr.Worklist(self.src, self.src, t)
        t["modality"] = "MR"
        with self.assertRaises(model.ValidationError):
            dr.Worklist(self.src, self.out, t)
        t["modality"] = "ANY"
        task = dr.Worklist(self.src, self.out, t)
        t["id"] = "another"
        self.assertNotEqual(task.rows[0].result, dr.Worklist(self.src, self.out, t).rows[0].result)
        self.assertEqual(task.template["id"], "dx")

    def test_pure_dicom_unpaired_and_unsafe_paths(self):
        (self.src / "原片_012.dcm").write_bytes(b"test")
        self.assertEqual(dr.Worklist(self.src, self.out, dx()).rows[0].state, "new")
        for name in ("../outside.dcm", "/wrong.dcm", "D:/private.dcm", "..\\b.dcm", "foo?.dcm"):
            with zipfile.ZipFile(self.path, "w") as z:
                z.writestr(name, b"test")
            with self.assertRaises(model.ValidationError):
                dr.Worklist(self.path, self.out, dx())
        self.assertEqual(list(self.out.iterdir()), [])

    def test_first_open_stale_input_and_result_protected(self):
        with zipfile.ZipFile(self.path, "w") as z:
            z.writestr("a.dcm", b"test")
        job = dr.Worklist(self.path, self.out, dx())
        with self.path.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(model.ValidationError, "ZIP has changed"):
            job.read(0)
        job = dr.Worklist(self.path, self.out, dx())
        job.rows[0].result.write_bytes(b"other")
        with self.assertRaisesRegex(model.ValidationError, "result has changed"):
            job.read(0)
        self.assertTrue(dr.Worklist(self.path, self.out, dx()).rows[0].error)
        self.assertEqual(job.rows[0].result.read_bytes(), b"other")

    @unittest.skipUnless(pydicom, "needs pydicom")
    def test_zip_and_folder_identical(self):
        populate(self.src, "测试01")
        with zipfile.ZipFile(self.path, "w", zipfile.ZIP_DEFLATED) as z:
            for f in self.src.rglob("*"):
                if f.is_file():
                    z.write(f, f.relative_to(self.src).as_posix())
        for source in (self.src, self.path):
            w = dr.Worklist(source, self.out, dx())
            a, m, preset, inverse, crops = w.read(0)
            self.assertEqual(len(crops), 3)
            np.testing.assert_array_equal(a, np.arange(48 * 64).reshape(1, 48, 64))
            np.testing.assert_array_equal(m, self.mat)
            self.assertEqual(preset, (1024, 512))
            self.assertFalse(inverse)
            self.assertFalse(dr.Worklist(source, self.out, dx(), masks=False).read(0)[-1])

    @unittest.skipUnless(pydicom, "needs pydicom")
    def test_unsupported_dicom_is_refused(self):
        for kw in [
            dict(Modality="MR"),
            dict(NumberOfFrames=2),
            dict(SamplesPerPixel=3),
            dict(PhotometricInterpretation="RGB"),
            dict(ImagerPixelSpacing=None),
            dict(ImageOrientationPatient=[1, 0, 0, 1, 0, 0]),
            dict(RescaleSlope=0),
            dict(ImagerPixelSpacing=[0.0, 1.0]),
            dict(VOILUTFunction="SIGMOID"),
        ]:
            with self.subTest(data=kw), self.assertRaises(model.ValidationError):
                dr.read_dr(image_bytes(**kw))

    @unittest.skipUnless(pydicom, "needs pydicom")
    def test_window_and_voi_lut_are_alternatives(self):
        lut = pydicom.dataset.Dataset()
        lut.LUTDescriptor = [2, 0, 16]
        lut.LUTData = b"\x00\x00\xff\xff"
        for attrs, expect in [
            ({}, (1024, 512)),
            (dict(WindowWidth=[0, 790], WindowCenter=[7, 120]), (790, 120)),
            (dict(WindowWidth=[321, 420], WindowCenter=[0, 55]), (321, 0)),
            (dict(WindowWidth=0.75, WindowCenter=-60, VOILUTFunction="LINEAR_EXACT"), (0.75, -60)),
        ]:
            with self.subTest(attrs=attrs):
                a, _, preset, inv = dr.read_dr(image_bytes(VOILUTSequence=[lut], **attrs))
                self.assertEqual(preset, expect)
                self.assertFalse(inv)
                np.testing.assert_array_equal(a.ravel(), np.arange(48 * 64))
        for attrs in [
            dict(WindowWidth=None),
            dict(WindowCenter=None),
            dict(WindowWidth=0, WindowCenter=40),
            dict(WindowWidth=20, WindowCenter=[40, 60]),
            dict(WindowWidth=0.75, WindowCenter=75),
            dict(VOILUTFunction="SIGMOID"),
            dict(ModalityLUTSequence=[lut]),
        ]:
            with self.subTest(attrs=attrs), self.assertRaisesRegex(model.ValidationError, "grayscale LUT"):
                dr.read_dr(image_bytes(VOILUTSequence=[lut], **attrs))

    @unittest.skipUnless(pydicom, "needs pydicom")
    def test_empty_or_invalid_window_defaults_to_auto(self):
        for attrs in [
            dict(WindowWidth=None, WindowCenter=None),
            dict(WindowWidth=0, WindowCenter=0),
            dict(WindowWidth=[], WindowCenter=[]),
            dict(WindowWidth=[0, 0], WindowCenter=[8, 9]),
        ]:
            with self.subTest(attrs=attrs):
                self.assertIsNone(dr.read_dr(image_bytes(**attrs))[2])

    @unittest.skipUnless(pydicom, "needs pydicom")
    def test_bad_storage_header_is_refused(self):
        for attrs in [
            dict(BitsStored=17, HighBit=16),
            dict(BitsStored=0),
            dict(HighBit=4),
            dict(PixelRepresentation=2),
            dict(PixelData=None),
        ]:
            with self.subTest(attrs=attrs), self.assertRaises(model.ValidationError):
                dr.read_dr(image_bytes(**attrs))

    @unittest.skipUnless(pydicom, "needs pydicom")
    def test_decoder_fallback_is_scoped(self):
        from unittest.mock import patch

        d = pydicom.dcmread(io.BytesIO(image_bytes()))
        from pydicom.dataset import Dataset

        for error in (
            RuntimeError("no handler"),
            NotImplementedError("unsupported"),
            OverflowError("overflow"),
        ):
            with (
                self.subTest(error=type(error)),
                patch.object(Dataset, "pixel_array", new=property(lambda _: (_ for _ in ()).throw(error))),
                patch.object(dr, "gdcm_pixels") as fallback,
            ):
                with self.assertRaises(model.ValidationError):
                    dr.stored_pixels(d)
                fallback.assert_not_called()

    @unittest.skipUnless(pydicom, "needs pydicom")
    def test_monochrome1_and_scaling(self):
        a, m, _, inverse = dr.read_dr(
            image_bytes(
                PhotometricInterpretation="MONOCHROME1",
                PixelSpacing=[0.15, 0.35],
                RescaleSlope=2,
                RescaleIntercept=-1000,
            )
        )
        self.assertTrue(inverse)
        self.assertEqual(m[0, 0], -0.35)
        self.assertEqual(m[1, 1], -0.15)
        np.testing.assert_array_equal(a.ravel(), np.arange(48 * 64) * 2 - 1000)
