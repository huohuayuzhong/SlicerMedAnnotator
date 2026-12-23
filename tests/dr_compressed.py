"""Exercise real encoded frames from make_dr_compressed.py, without changing the installed Python."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pydicom
import slicer, qt
from MedAnnotatorLib import dr_batch as dr, model, bundle, views, widgets, i18n
from slicer_scene import template
from MedAnnotatorLib.workbench import Workbench

FIX = Path(__file__).resolve().parents[1] / ".work" / "codec-fixtures"


@unittest.skipUnless(
    slicer.app.testingEnabled() and (FIX / "matrix.json").is_file(), "Generate synthetic codec fixtures first"
)
class CodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(i18n.configure, i18n.language())
        i18n.configure("en")
        cls.cases = json.loads((FIX / "matrix.json").read_text(encoding="utf8"))
        cls.log = (FIX.parent / ("codec-check-" + slicer.app.applicationVersion + ".txt")).open(
            "w", encoding="utf8", buffering=1
        )
        print("pydicom", pydicom.__version__, file=cls.log)

    @classmethod
    def tearDownClass(cls):
        cls.log.close()

    def verify_pixels(self, force=False):
        self.assertEqual(len(self.cases), 36)
        for rec in self.cases:
            path = FIX / "matrix" / rec["key"]
            raw = Path(str(path) + ".dcm").read_bytes()
            d = pydicom.dcmread(io.BytesIO(raw))
            if force and str(d.file_meta.TransferSyntaxUID) not in dr.LOSSLESS_UIDS:
                continue
            label = (rec["codec"], rec["bits"], rec["signed"])
            with self.subTest(case=label, force=force):
                a = np.load(str(path) + ".npy", allow_pickle=False)
                if force:
                    actual = dr.gdcm_pixels(d, dr.compressed_frame(d))
                    self.assertEqual(actual.dtype, a.dtype)
                else:
                    result, mat, preset, inv = dr.read_dr(raw)
                    self.assertEqual(result.shape, (1, 48, 64))
                    actual = result[0]
                    self.assertEqual(inv, rec["invert"])
                    self.assertEqual(preset, (1024, 512))
                    np.testing.assert_array_equal(mat, np.diag([-0.5, -0.25, 1.0, 1.0]))
                    if rec["scale"] != 1 or rec["offset"] != 0:
                        a = a.astype(np.float32) * rec["scale"] + rec["offset"]
                print(
                    "native" if force else "normal",
                    *label,
                    actual.dtype,
                    "different",
                    int(np.count_nonzero(actual != a)),
                    file=self.log,
                )
                np.testing.assert_array_equal(actual, a)

    def test_all_decoders(self):
        self.verify_pixels()

    def test_large_odd_sized_jpeg_and_stored_bit_alignment(self):
        for name, shape in (("full", (3073, 2501)), ("packed", (303, 415))):
            with self.subTest(name=name):
                raw = (FIX / (name + ".dcm")).read_bytes()
                a = np.load(FIX / (name + ".npy"), allow_pickle=False)
                self.assertEqual(a.shape, shape)
                result, mat, preset, inv = dr.read_dr(raw)
                self.assertTrue(inv)
                self.assertEqual(preset, (1024, 512))
                self.assertEqual(result.dtype, a.dtype)
                np.testing.assert_array_equal(result[0], a)
                print(name, shape, "different", int(np.count_nonzero(result[0] != a)), file=self.log)

    def test_fallback_raw_storage(self):
        self.verify_pixels(True)

    def test_voi_and_rescale_with_compressed_monochrome1(self):
        # This file combines three display choices that must each be applied just once.
        rec = self.cases[1]
        d = pydicom.dcmread(FIX / "matrix" / (rec["key"] + ".dcm"))
        lut = pydicom.dataset.Dataset()
        lut.LUTDescriptor = [2, 0, 16]
        lut.LUTData = b"\x00\x00\xff\xff"
        d.VOILUTSequence = [lut]
        d.WindowWidth, d.WindowCenter = [0, 430], [80, -36]

        def encode():
            buf = io.BytesIO()
            d.save_as(buf)
            return buf.getvalue()

        pixels, matrix, preset, inverted = dr.read_dr(encode())
        self.assertEqual(preset, (430, -36))
        self.assertTrue(inverted)
        ref = np.load(FIX / "matrix" / (rec["key"] + ".npy"), allow_pickle=False)
        np.testing.assert_array_equal(pixels[0], ref.astype(np.float32) * 1.5 - 512)
        del d.WindowWidth
        with self.assertRaisesRegex(model.ValidationError, "grayscale LUT"):
            dr.read_dr(encode())

    def test_bad_compressed_inputs_are_rejected(self):
        from pydicom.encaps import encapsulate

        for index in (1, 7, 13, 19):
            d = pydicom.dcmread(FIX / "matrix" / (self.cases[index]["key"] + ".dcm"))
            frame = dr.compressed_frame(d)
            with self.subTest(codec=self.cases[index]["codec"]):
                for broken in (frame[:-8], b"\xff\xd8\xff\xd9", frame[4:]):
                    d.PixelData = encapsulate([broken])
                    with self.assertRaises(model.ValidationError):
                        dr.stored_pixels(d)
                for bot in (True, False):
                    d.PixelData = encapsulate([frame, frame], has_bot=bot)
                    with self.assertRaises(model.ValidationError):
                        dr.stored_pixels(d)
                d.PixelData = encapsulate([frame])
                d.Columns += 1
                with self.assertRaisesRegex(model.ValidationError, "dimensions"):
                    dr.stored_pixels(d)

    def test_temporary_frame_is_minimal_and_removed_even_on_error(self):
        import SimpleITK as sitk

        actual = sitk.ReadImage
        d = pydicom.dcmread(FIX / "matrix" / (self.cases[1]["key"] + ".dcm"))
        data = dr.compressed_frame(d)
        paths = []

        def inspect(filename, **kw):
            path = Path(filename)
            paths.append(path)
            wrapped = pydicom.dcmread(path)
            self.assertEqual(wrapped.PhotometricInterpretation, "MONOCHROME2")
            self.assertNotEqual(wrapped.SOPInstanceUID, d.SOPInstanceUID)
            for keyword in (
                "PatientName",
                "PatientID",
                "ImagePositionPatient",
                "WindowWidth",
                "RescaleIntercept",
                "RescaleSlope",
            ):
                self.assertNotIn(keyword, wrapped)
            self.assertEqual(dr.compressed_frame(wrapped), data)
            if len(paths) == 2:
                raise RuntimeError("test read failure")
            return actual(filename, **kw)

        with patch.object(sitk, "ReadImage", side_effect=inspect):
            np.testing.assert_array_equal(
                dr.gdcm_pixels(d, data),
                np.load(FIX / "matrix" / (self.cases[1]["key"] + ".npy"), allow_pickle=False),
            )
            with self.assertRaisesRegex(model.ValidationError, "decoding failed"):
                dr.gdcm_pixels(d, data)
        self.assertEqual(len(paths), 2)
        self.assertTrue(all(not p.exists() and not p.parent.exists() for p in paths))

    def test_decoder_rejects_mismatched_output(self):
        import SimpleITK as sitk

        d = pydicom.dcmread(FIX / "matrix" / (self.cases[0]["key"] + ".dcm"))
        data = dr.compressed_frame(d)
        for a in (
            np.zeros((1, 24, 64), np.uint8),
            np.zeros((1, 48, 64), np.int8),
            np.zeros((1, 48, 64), np.uint16),
        ):
            with patch.object(sitk, "ReadImage", return_value=sitk.GetImageFromArray(a)):
                with self.assertRaises(model.ValidationError):
                    dr.gdcm_pixels(d, data)

    def test_six_dicom_frames_directory_and_zip(self):
        with tempfile.TemporaryDirectory() as folder:
            for src in ("six.zip", "six"):
                q = dr.Worklist(FIX / src, folder, template("leg"))
                self.assertEqual(len(q.rows), 6)
                for j, row in enumerate(q.rows):
                    with self.subTest(source=src, index=j):
                        a, m, win, inv, crops = q.read(j)
                        self.assertFalse(crops)
                        self.assertEqual(row.key, self.cases[j]["key"])
                        self.assertEqual(inv, self.cases[j]["invert"])
                        self.assertEqual(win, (1024, 512))
                        self.assertEqual(a.shape, (1, 48, 64))

    def test_both_templates_roundtrip(self):
        errors = []
        p = patch.object(widgets, "report", errors.append)
        p.start()
        self.addCleanup(p.stop)
        host = qt.QWidget()
        host.setAttribute(qt.Qt.WA_DontShowOnScreen, True)
        self.addCleanup(host.deleteLater)
        u = Workbench(qt.QVBoxLayout(host))
        self.addCleanup(u.cleanup)
        u.entered = True
        with tempfile.TemporaryDirectory() as folder:
            for task in ("leg", "dx"):
                src = FIX / ("six.zip" if task == "leg" else "with-masks.zip")
                w = dr.Worklist(src, folder, template(task))
                self.assertEqual(len(w.rows), 6)
                for i in range(6):
                    self.assertTrue(u.open_entry(w, i))
                    s = u.session
                    self.assertFalse(u.multi_button.checked)
                    self.assertFalse(s.dirty)
                    d = s.volume.GetDisplayNode()
                    self.assertEqual(
                        d.GetColorNodeID(), views.INVERTED_GREY if self.cases[i]["invert"] else views.GREY
                    )
                    u.multi_button.click()
                    self.assertTrue(u.multi_button.checked)
                    self.assertEqual(
                        d.GetColorNodeID(), views.GREY if self.cases[i]["invert"] else views.INVERTED_GREY
                    )
                    if task == "leg":
                        self.assertFalse(s.items)
                        self.assertEqual(len(s.point_missing()), 6)
                        s.set_point(None, "lh", [10, 15, 0])
                    else:
                        self.assertEqual(len(s.items), 3)
                        s.set_value(None, "finding", "positive")
                    self.assertTrue(u.write_result(task == "dx"))
                    with bundle.Bundle(w.rows[i].result) as reader:
                        self.assertEqual(reader.verify()["status"], "draft" if task == "leg" else "complete")
                        self.assertEqual(reader.activity["totals"]["changed_voxels"], 0)
                reopened = dr.Worklist(src, folder, template(task))
                for i in range(6):
                    self.assertTrue(u.open_entry(reopened, i))
                    self.assertFalse(u.multi_button.checked)
                    self.assertFalse(u.session.dirty)
                    if task == "leg":
                        self.assertEqual(u.session.case["points"]["lh"], [10, 15, 0])
                        self.assertEqual(len(u.session.point_missing()), 5)
                    else:
                        self.assertEqual(len(u.session.items), 3)
                        self.assertFalse(u.session.issues())
            self.assertEqual(len(list(Path(folder).glob("*.medanno.zip"))), 12)
        self.assertFalse(errors, list(map(str, errors)))
