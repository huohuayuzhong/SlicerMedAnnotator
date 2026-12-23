"""Local task counters. No GUI, image data, input log, network or persistent user identifier."""
from datetime import datetime, timezone
import json
import re
import sys
import time
import uuid


FORMAT = "medannotator.activity/v1"
IDLE_MS = 60_000
KEEP_SAVES = 64
FIELDS = ("elapsed_ms", "window_active_ms", "active_ms", "total_steps", "effective_steps",
          "undo_steps", "redo_steps", "added_voxels", "removed_voxels", "changed_voxels")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _duration_clock():
    """Use an awake-time clock on Windows so standby cannot add a night to a task."""
    if sys.platform == "win32":
        try:
            import ctypes
            query = ctypes.windll.kernel32.QueryUnbiasedInterruptTime
            ticks = ctypes.c_ulonglong()
            if query(ctypes.byref(ticks)):
                def awake_ms():
                    query(ctypes.byref(ticks))
                    return ticks.value // 10000
                return awake_ms
        except (AttributeError, ImportError, OSError):
            pass
    return lambda: time.monotonic_ns() // 1_000_000


def _check(ok):
    if not ok:
        raise ValueError("Invalid MedAnnotator activity metadata")


def _counter(n):
    return type(n) is int and 0 <= n <= 2**53 - 1


def _time(value):
    _check(isinstance(value, str) and len(value) == 24 and value.isascii() and value.endswith("Z"))
    _check(datetime.fromisoformat(value[:-1]).isoformat(timespec="milliseconds") + "Z" == value)


def _counters(c):
    _check(isinstance(c, dict) and set(c) == set(FIELDS) and all(_counter(n) for n in c.values()))
    _check(c["active_ms"] <= c["window_active_ms"] <= c["elapsed_ms"])
    _check(c["undo_steps"] + c["redo_steps"] <= c["effective_steps"] <= c["total_steps"])
    _check(c["added_voxels"] + c["removed_voxels"] == c["changed_voxels"])


def validate(info):
    """Only ever carry the defined summary across imports, never arbitrary ZIP comments."""
    _check(isinstance(info, dict) and set(info) == {
        "format", "task_id", "first_opened_at", "opened_at", "saved_at", "open_count", "save_count",
        "idle_timeout_ms", "totals", "session", "net_changed_voxels", "recent_saves"})
    _check(info["format"] == FORMAT and type(info["idle_timeout_ms"]) is int and info["idle_timeout_ms"] == IDLE_MS)
    _check(isinstance(info["task_id"], str) and re.fullmatch("[0-9a-f]{32}", info["task_id"]))
    for k in ("first_opened_at", "opened_at", "saved_at"):
        _time(info[k])
    for k in ("open_count", "save_count"):
        _check(_counter(info[k]) and info[k] >= 1)
    _counters(info["totals"])
    _counters(info["session"])
    _check(all(info["totals"][k] >= info["session"][k] for k in FIELDS))
    _check(_counter(info["net_changed_voxels"]) and
           info["net_changed_voxels"] <= info["session"]["changed_voxels"])
    history = info["recent_saves"]
    _check(isinstance(history, list) and len(history) == min(KEEP_SAVES, info["save_count"]))
    for item in history:
        _check(isinstance(item, dict) and set(item) == {"opened_at", "saved_at", "status"})
        _check(item["status"] in ("draft", "complete"))
        _time(item["opened_at"])
        _time(item["saved_at"])
    _check(history[-1]["saved_at"] == info["saved_at"] and history[-1]["opened_at"] == info["opened_at"])
    return info


def encode_comment(info):
    data = json.dumps(validate(info), ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
    _check(len(data) <= 65535)
    return data


def read_comment(raw):
    """Optional metadata must never prevent recovery of an otherwise readable annotation."""
    if not raw:
        return None
    try:
        return validate(json.loads(raw))
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None


class Activity:
    """One open task. Prior totals are fixed until another file is actually opened."""

    def __init__(self, prior=None, *, clock=None, wall=utc_now):
        self._clock = clock or _duration_clock()
        self._wall = wall
        self._tick_at = self._clock()
        self._active_until = self._tick_at
        self._foreground = False
        self._gesture = False
        self._gesture_edited = False
        self._wheel = None
        self._current = dict.fromkeys(FIELDS, 0)
        self.opened_at = wall()
        self.task_id = prior["task_id"] if prior else uuid.uuid4().hex
        self.first_opened_at = prior["first_opened_at"] if prior else self.opened_at
        self.open_count = prior["open_count"] + 1 if prior else 1
        self.save_count = prior["save_count"] if prior else 0
        self._saves = list(prior["recent_saves"]) if prior else []
        self._prior = dict(prior["totals"]) if prior else dict.fromkeys(FIELDS, 0)

    def _tick(self):
        now = max(self._clock(), self._tick_at)
        dt = now - self._tick_at
        self._current["elapsed_ms"] += dt
        if self._foreground:
            self._current["window_active_ms"] += dt
            self._current["active_ms"] += max(0, min(self._active_until, now) - self._tick_at)
        self._tick_at = now
        return now

    def foreground(self, value):
        if self._foreground != bool(value):
            now = self._tick()
            self._foreground = bool(value)
            self._active_until = now
            self._wheel = None

    def touch(self):
        now = self._tick()
        if self._foreground:
            self._active_until = now + IDLE_MS
        return now

    @property
    def total_steps(self):
        return self._current["total_steps"]

    def gesture_start(self):
        self.gesture_end()
        self.auxiliary()
        self._gesture = True

    def gesture_end(self):
        self._gesture = self._gesture_edited = False

    def wheel(self, view):
        now = self.touch()
        if not self._wheel or self._wheel[0] != view or now - self._wheel[1] > 250:
            self._current["total_steps"] += 1
        self._wheel = view, now

    def auxiliary(self):
        self.touch()
        self._wheel = None
        if not self._gesture:
            self._current["total_steps"] += 1

    def edit(self, kind="edit"):
        self.touch()
        self._wheel = None
        if self._gesture and self._gesture_edited:
            return
        if not self._gesture:
            self._current["total_steps"] += 1
        else:
            self._gesture_edited = True
        self._current["effective_steps"] += 1
        if kind in ("undo", "redo"):
            self._current[kind + "_steps"] += 1

    def voxels(self, added, removed):
        self._current["added_voxels"] += added
        self._current["removed_voxels"] += removed
        self._current["changed_voxels"] += added + removed

    def totals(self):
        self._tick()
        return {k: self._prior[k] + self._current[k] for k in FIELDS}

    def prepare(self, complete, net):
        """Build a prospective record; a failed/aborted save must not increment save_count."""
        totals = self.totals()
        stamp = self._wall()
        item = {"opened_at": self.opened_at, "saved_at": stamp, "status": "complete" if complete else "draft"}
        return {"format": FORMAT, "task_id": self.task_id, "first_opened_at": self.first_opened_at,
                "opened_at": self.opened_at, "saved_at": stamp, "open_count": self.open_count,
                "save_count": self.save_count + 1, "idle_timeout_ms": IDLE_MS,
                "totals": totals, "session": dict(self._current), "net_changed_voxels": net,
                "recent_saves": (self._saves + [item])[-KEEP_SAVES:]}

    def committed(self, record):
        self.save_count = record["save_count"]
        self._saves = record["recent_saves"]

    def checkpoint(self):
        """In-memory MRML state. Scene saves never impersonate a bundle export."""
        return {"task_id": self.task_id, "first_opened_at": self.first_opened_at,
                "open_count": self.open_count, "save_count": self.save_count,
                "totals": self.totals(), "recent_saves": self._saves}

    @classmethod
    def restore(cls, raw):
        if raw:
            try:
                # Validate an MRML checkpoint using the same bounds as a saved record.
                prior = json.loads(raw)
                obj = cls(prior)
                validate(obj.prepare(False, 0))
                return obj
            except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
                pass
        return cls()
