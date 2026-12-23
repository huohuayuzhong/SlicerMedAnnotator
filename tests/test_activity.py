"""No Slicer dependency. These tests exercise the wire format, time/step semantics and mask math."""
import copy
import csv
import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "MedAnnotator"), str(ROOT / "tools")]
from MedAnnotatorLib import activity, activity_masks, bundle
from MedAnnotatorLib.activity import Activity
from MedAnnotatorLib.activity_masks import Packed, MaskChanges, difference
import export_activity


class Clock:
    def __init__(self):
        self.ms = 0

    def advance(self, ms):
        self.ms += ms

    def wall(self):
        now = datetime.datetime(2026, 1, 1) + datetime.timedelta(milliseconds=self.ms)
        return now.isoformat(timespec="milliseconds") + "Z"

    def open(self, prior=None):
        return Activity(prior, clock=lambda: self.ms, wall=self.wall)


class ActivityTests(unittest.TestCase):
    def test_sleep_and_wall_clock_jumps(self):
        wall = Clock()
        awake = Clock()
        a = Activity(clock=lambda: awake.ms, wall=wall.wall)
        a.foreground(True)
        a.edit()
        awake.advance(3500)
        wall.advance(8 * 3600_000 + 3500)
        a.foreground(False)
        stamp = a.prepare(False, 0)
        self.assertTrue(stamp["saved_at"].endswith("08:00:03.500Z"))
        self.assertEqual(stamp["session"]["window_active_ms"], 3500)
        self.assertEqual(stamp["session"]["active_ms"], 3500)
        wall.advance(-9 * 3600_000)
        awake.advance(1000)
        self.assertEqual(a.prepare(False, 0)["session"]["elapsed_ms"], 4500)

    @unittest.skipUnless(sys.platform == "win32", "Windows awake clock")
    def test_windows_awake_clock(self):
        import ctypes
        ticks = ctypes.c_ulonglong()
        query = ctypes.windll.kernel32.QueryUnbiasedInterruptTime
        self.assertTrue(query(ctypes.byref(ticks)))
        lower = ticks.value // 10000
        clock = activity._duration_clock()
        measured = clock()
        self.assertTrue(query(ctypes.byref(ticks)))
        self.assertLessEqual(lower, measured)
        self.assertLessEqual(measured, ticks.value // 10000)

    def test_time_windows_idle_and_offline_gap(self):
        clock = Clock()
        a = clock.open()
        clock.advance(1200)
        a.foreground(True)
        clock.advance(1000)
        a.auxiliary()
        clock.advance(30000)
        a.edit()
        clock.advance(75000)
        a.foreground(False)
        clock.advance(40000)
        a.foreground(True)
        clock.advance(10000)
        a.edit()
        clock.advance(500)
        saved = a.prepare(False, 0)
        self.assertEqual(saved["session"]["elapsed_ms"], 157700)
        self.assertEqual(saved["session"]["window_active_ms"], 116500)
        self.assertEqual(saved["session"]["active_ms"], 90500)
        self.assertEqual(saved["session"]["total_steps"], 3)
        self.assertEqual(saved["session"]["effective_steps"], 2)
        a.committed(saved)
        clock.advance(500)
        second = a.prepare(True, 0)
        self.assertEqual(second["totals"]["elapsed_ms"], 158200)
        self.assertEqual(second["save_count"], 2)
        self.assertEqual(second["open_count"], 1)
        self.assertEqual(second["session"], second["totals"])
        clock.advance(5 * 86400_000)
        b = clock.open(second)
        b.foreground(True)
        b.edit()
        clock.advance(800)
        later = b.prepare(True, 0)
        self.assertEqual(later["totals"]["elapsed_ms"], 159000)
        self.assertEqual(later["totals"]["active_ms"], 91800)
        self.assertEqual(later["totals"]["effective_steps"], 3)
        self.assertEqual(later["session"]["effective_steps"], 1)
        self.assertEqual(later["open_count"], 2)
        self.assertEqual(later["save_count"], 3)
        self.assertEqual(later["first_opened_at"], saved["opened_at"])
        self.assertNotEqual(later["opened_at"], saved["opened_at"])
        self.assertEqual(activity.read_comment(activity.encode_comment(later)), later)

    def test_gesture_and_wheel_grouping(self):
        clock = Clock()
        a = clock.open()
        a.foreground(True)
        a.gesture_start()
        for _ in range(120):
            a.edit()
            a.auxiliary()
            clock.advance(7)
        a.gesture_end()
        a.gesture_start()
        a.gesture_end()
        for _ in range(10):
            a.wheel(1)
            clock.advance(50)
        a.wheel(2)
        clock.advance(251)
        a.wheel(2)
        a.edit("undo")
        a.edit("redo")
        t = a.totals()
        self.assertEqual(t["total_steps"], 7)
        self.assertEqual(t["effective_steps"], 3)
        self.assertEqual(t["undo_steps"], 1)
        self.assertEqual(t["redo_steps"], 1)

    def test_save_history_is_bounded_and_transactional(self):
        clock = Clock()
        a = clock.open()
        a.edit()
        for i in range(130):
            clock.advance(30)
            discarded = a.prepare(False, 0)
            record = a.prepare(i % 2 == 1, 0)
            self.assertEqual(discarded["save_count"], i + 1)
            self.assertEqual(record["save_count"], i + 1)
            a.committed(record)
        self.assertLess(len(activity.encode_comment(record)), 16000)
        self.assertEqual(len(record["recent_saves"]), activity.KEEP_SAVES)
        self.assertEqual(record["recent_saves"][-1]["saved_at"], record["saved_at"])
        self.assertEqual(record["recent_saves"][-1]["status"], "complete")
        resume = Activity.restore(json.dumps(a.checkpoint()))
        stored = resume.prepare(True, 0)
        self.assertEqual(stored["totals"]["effective_steps"], 1)
        self.assertEqual(stored["session"]["effective_steps"], 0)
        self.assertEqual(stored["save_count"], 131)
        self.assertEqual(stored["task_id"], record["task_id"])
        activity.validate(stored)

    def test_invalid_optional_metadata_never_blocks_annotations(self):
        good = Clock().open().prepare(False, 0)
        for raw in (b"", b"{", b"\x80", b"[]", b"null", b'{"task_id": "x"}', b"[" * 2000):
            self.assertIsNone(activity.read_comment(raw))
        for key, value in (("task_id", "=formula"), ("opened_at", "2026-04-31T00:00:00.000Z"),
                           ("extra", "private"), ("save_count", True), ("net_changed_voxels", 5)):
            bad = dict(good, **{key: value})
            self.assertIsNone(activity.read_comment(json.dumps(bad).encode()))
        for k, v in (("elapsed_ms", -1), ("total_steps", True), ("active_ms", 5),
                     ("undo_steps", 1), ("changed_voxels", 3)):
            bad = copy.deepcopy(good)
            bad["totals"][k] = v
            self.assertIsNone(activity.read_comment(json.dumps(bad).encode()))
        self.assertNotEqual(Activity.restore("{}").task_id, good["task_id"])

    def test_manifest_and_bundle_compatibility(self):
        source = ROOT / "MedAnnotator/Resources/Examples/CT.medanno.zip"
        metrics = Clock().open().prepare(True, 0)
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "case.medanno.zip"
            with bundle.Bundle(source) as old:
                self.assertIsNone(old.activity)
                doc = old.verify()
                items = {obj["id"]: obj for obj in doc["instances"]}
                before = Path(temp) / "without.medanno.zip"
                def get_mask(sid):
                    return old.mask(items[sid])
                bundle.write_bundle(before, doc, get_mask, True)
                bundle.write_bundle(dest, doc, get_mask, True, activity=metrics)
                with bundle.Bundle(dest) as new, zipfile.ZipFile(before) as plain:
                    self.assertEqual(new.verify(), doc)
                    self.assertEqual(new.activity, metrics)
                    self.assertEqual(set(new.zip.namelist()), set(old.zip.namelist()))
                    self.assertEqual(new.zip.namelist(), plain.namelist())
                    for name in plain.namelist():
                        self.assertEqual(new.zip.read(name), plain.read(name))


class MaskTests(unittest.TestCase):
    def test_crop_math_random_against_independent_dense_counts(self):
        rng = np.random.default_rng(18212)

        def crop(corner=None, shape=None):
            shape = tuple(rng.integers([1, 1, 1], [9, 12, 32])) if shape is None else shape
            corner = tuple(rng.integers(0, 12, size=3)) if corner is None else corner
            i, j, k = corner
            z, y, x = shape
            dense = np.zeros((24, 24, 48), dtype=bool)
            piece = rng.integers(0, 2, size=shape, dtype=np.uint8)
            dense[k:k+z, j:j+y, i:i+x] = piece
            return Packed((corner, piece)), dense

        # Force the bounded memory loop, including non-byte-aligned starting columns.
        with mock.patch.object(activity_masks, "_BLOCK", 33):
            for i in range(200):
                a, da = crop()
                b, db = crop(a.start, tuple(n-m for n, m in zip(a.end, a.start))[::-1]) if i % 3 == 0 else crop()
                added = int(np.count_nonzero(db & ~da))
                removed = int(np.count_nonzero(da & ~db))
                self.assertEqual(difference(a, b), (added, removed))
                self.assertEqual(difference(b, a), (removed, added))

    def test_independent_overlaps_sparse_offsets_and_rework(self):
        m = MaskChanges()
        mask = np.ones((1, 10, 33), np.uint8)
        a, b = ([3, 2, 1], mask), ([1000000, 1000000, 2], mask)
        m.load("a", a)
        self.assertIs(m.initial["a"], m.current["a"])
        self.assertEqual(m.current["a"].data.nbytes, 50)
        self.assertEqual(m.update("b", a), (330, 0))
        self.assertEqual(m.net_changed(), 330)
        self.assertEqual(m.update("a", b), (330, 330))
        self.assertEqual(m.net_changed(), 990)
        self.assertEqual(m.update("a", a), (330, 330))
        self.assertEqual(m.update("b", None), (0, 330))
        self.assertEqual(m.net_changed(), 0)


class ReportTests(unittest.TestCase):
    def test_latest_per_task_and_legacy_csv(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            clock = Clock()
            a = clock.open()
            a.edit()

            def write(name, raw):
                path = base / (name + ".medanno.zip")
                path.parent.mkdir(exist_ok=True)
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr("annotations.json", b"must not be parsed")
                    z.comment = raw

            record = a.prepare(False, 0)
            a.committed(record)
            write("draft", activity.encode_comment(record))
            a.edit()
            clock.advance(2000)
            write("other/完成", activity.encode_comment(a.prepare(True, 0)))
            write("=HYPERLINK()", b"")
            write("invalid", b"unrelated")
            (base / "damaged.medanno.zip").write_bytes(b"not ZIP")
            self.assertEqual(len(export_activity.collect([base], True)), 5)
            rows = export_activity.collect([base, base])
            self.assertEqual(len(rows), 4)
            result = {r["result"]: r for r in rows}
            self.assertEqual(set(result), {"ok", "no_activity", "invalid_activity", "invalid_bundle"})
            self.assertEqual(result["ok"]["file"], "完成.medanno.zip")
            self.assertEqual(result["ok"]["total_steps"], 2)
            self.assertEqual(result["ok"]["session_elapsed_ms"], 2000)
            self.assertEqual(result["ok"]["status"], "complete")
            self.assertTrue(result["no_activity"]["file"].startswith("'="))
            dest = base / "report.csv"
            export_activity.write_csv(dest, rows)
            with dest.open(encoding="utf-8-sig", newline="") as stream:
                parsed = list(csv.DictReader(stream))
            self.assertEqual(len(parsed), 4)
            self.assertTrue(all(x["active_ms"] == "" for x in parsed if x["result"] != "ok"))
            with self.assertRaises(FileExistsError):
                export_activity.write_csv(dest, rows)


if __name__ == "__main__":
    unittest.main()
