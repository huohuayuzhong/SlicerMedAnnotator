"""Optional read-only local QA. Input paths and all intermediate data stay outside the release."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import slicer
from MedAnnotatorLib.scene import Session, transformed_copy
from MedAnnotatorLib.views import window_level
from slicer_scene import ROOT, template

WORK = ROOT / ".work"
INPUT = WORK / "qa-inputs.json"


def synthetic_dx(filename):
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.1.1"
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.ImplementationClassUID = generate_uid()
    d = FileDataset(str(filename), {}, file_meta=meta, preamble=b"\0"*128)
    d.SOPClassUID, d.SOPInstanceUID = meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID
    d.StudyInstanceUID, d.SeriesInstanceUID = generate_uid(), generate_uid()
    d.PatientName, d.PatientID = "Synthetic^QA", "DRQA"
    d.SeriesNumber, d.InstanceNumber, d.Modality = 1, 1, "DX"
    d.ImageType = ["ORIGINAL", "PRIMARY"]
    d.StudyDate = d.SeriesDate = d.ContentDate = "20260101"
    d.StudyTime, d.SeriesTime = "120000", "120000"
    d.PhotometricInterpretation = "MONOCHROME2"
    d.SamplesPerPixel, d.PixelRepresentation = 1, 0
    d.BitsAllocated, d.BitsStored, d.HighBit = 16, 12, 11
    d.Rows, d.Columns = 1024, 768
    d.PixelSpacing = [0.24, 0.24]
    d.ImagerPixelSpacing = [0.24, 0.24]
    d.PatientOrientation = ["L", "F"]
    y, x = np.ogrid[:d.Rows, :d.Columns]
    arr = (100 + 1600*np.exp(-((x-380)**2+(y-500)**2)/65536.)).astype("<u2")
    d.PixelData = arr.tobytes()
    d.is_little_endian = True
    d.is_implicit_VR = False
    d.save_as(str(filename), write_like_original=False)


def source_fingerprint(path):
    paths = sorted(path.rglob("*")) if path.is_dir() else [path]
    return [(str(p.relative_to(path.parent)), p.stat().st_mtime_ns,
             hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths if p.is_file()]


def run_case(v, modality, folder):
    s = Session(v, template({"CT": "lung", "MR": "mr", "DX": "leg"}[modality]))
    try:
        dims = s.geometry.size
        assert (dims[2] == 1) == (modality == "DX")
        if modality == "CT":
            window_level(v, 1500, -600)
            assert v.GetDisplayNode().GetWindow() == 1500
            assert v.GetDisplayNode().GetLevel() == -600
        if modality == "DX":
            for i, point in enumerate(s.template["landmarks"]["points"]):
                s.set_point(None, point["id"], [180+300*(i//3), 200+250*(i%3), 0])
        else:
            s.set_value(None, "finding", "positive")
        center = [n//2 for n in dims]
        k = center[-1]
        box = s.geometry.box_from_drag([15, 24, k], [52, 61, k], 2, 10)
        a = s.add_instance(s.template["classes"][0]["id"], box)
        if modality == "CT":
            s.set_value(a["id"], "lobe", "unsure")
            s.set_value(a["id"], "density", "unsure")
        patch = np.ones((1, 12, 9), np.uint8)
        patch[0, 1:5, 4:7] = 0
        s.set_mask(a["id"], [18, 27, k], patch)
        path = folder / "qa.medanno.zip"
        doc = s.save(path, True)
        s.dispose()
        s = Session.load(v, path)
        assert not s.issues()
        assert s.case == doc
        np.testing.assert_array_equal(s.mask(a["id"])[1], patch)
        with (WORK / "images-log.txt").open("a", encoding="utf-8") as log:
            print(modality, "size", dims, "spacing", s.geometry.spacing.round(4).tolist(),
                  "mask", int(patch.sum()), "roundtrip OK", file=log)
    finally:
        s.dispose()
        slicer.mrmlScene.RemoveNode(v)


def load_dicom(directory, modality, work):
    from DICOMLib import DICOMUtils
    with DICOMUtils.TemporaryDICOMDatabase(str(work / "database")) as db:
        assert DICOMUtils.importDicom(str(directory), db, copyFiles=False)
        series = [s for p in db.patients() for study in db.studiesForPatient(p) for s in db.seriesForStudy(study)]
        assert len(series) == 1
        ids = DICOMUtils.loadSeriesByUID(series, enabledPluginClassNames=["DICOMScalarVolumePlugin"])
        vols = [slicer.mrmlScene.GetNodeByID(uid) for uid in ids]
        v = next(node for node in vols if node.IsA("vtkMRMLScalarVolumeNode"))
        if v.GetParentTransformNode():
            orig_id = v.GetTransformNodeID()
            orig_hash = hashlib.sha256(slicer.util.arrayFromVolume(v)).hexdigest()
            clone = transformed_copy(v)
            assert orig_id == v.GetTransformNodeID()
            assert hashlib.sha256(slicer.util.arrayFromVolume(v)).hexdigest() == orig_hash
            corrected = work / "corrected.nrrd"
            assert slicer.util.exportNode(clone, str(corrected))
            run_case(clone, modality, work)
            reloaded = slicer.util.loadVolume(str(corrected), {"show":False})
            reopened = Session.load(reloaded, work / "qa.medanno.zip")
            assert not reopened.issues()
            reopened.dispose()
            slicer.mrmlScene.RemoveNode(reloaded)
            with (WORK / "images-log.txt").open("a", encoding="utf-8") as log:
                print(modality, "clone hardened, original voxel data and transform unchanged", file=log)
            slicer.mrmlScene.RemoveNode(v)
        else:
            run_case(v, modality, work)


class ImageTests(unittest.TestCase):
    def test_generated_dx(self):
        with tempfile.TemporaryDirectory(dir=WORK, ignore_cleanup_errors=True) as base:
            folder = Path(base) / "synthetic"
            folder.mkdir()
            synthetic_dx(folder / "synthetic.dcm")
            load_dicom(folder, "DX", Path(base))

    @unittest.skipUnless(INPUT.is_file(), "Optional local samples not configured")
    def test_local_samples(self):
        for kind, location in json.loads(INPUT.read_text(encoding="utf8")).items():
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(dir=WORK, ignore_cleanup_errors=True) as base:
                path = Path(location)
                snapshot = source_fingerprint(path)
                self.assertTrue(snapshot)
                try:
                    if path.is_dir():
                        load_dicom(path, kind, Path(base))
                    else:
                        run_case(slicer.util.loadVolume(str(path), {"show":False, "name":"QA"}),
                                 kind.split("_")[0], Path(base))
                finally:
                    self.assertTrue(snapshot == source_fingerprint(path), "Sample source changed")
                    with (WORK / "images-log.txt").open("a", encoding="utf-8") as log:
                        print(kind, len(snapshot), "file(s) unchanged", file=log)
