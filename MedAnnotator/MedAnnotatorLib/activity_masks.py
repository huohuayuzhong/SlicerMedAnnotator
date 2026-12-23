"""Per-instance binary changes. Keep tight masks packed, never allocate the full image grid."""
import numpy as np


# Compatible with both NumPy 1.x and 2.x in Slicer.
_POPCOUNT = np.array([bin(n).count("1") for n in range(256)], dtype=np.uint8)
_BLOCK = 1024 * 1024


class Packed:
    def __init__(self, crop):
        corner, a = crop
        self.start = tuple(int(i) for i in corner)
        self.end = tuple(i + n for i, n in zip(self.start, a.shape[::-1]))
        self.count = int(np.count_nonzero(a))
        self.data = np.packbits(a, axis=2)

    def block(self, lo, hi):
        i, j, k = (p-q for p, q in zip(lo, self.start))
        x, y, z = (p-q for p, q in zip(hi, self.start))
        packed = self.data[k:z, j:y, i//8:(x+7)//8]
        return np.unpackbits(packed, axis=2)[:, :, i % 8:i % 8 + (x-i)]


def difference(old, new):
    """Return counts of 0→1 and 1→0, including moved crops with equal foreground counts."""
    if old is new:
        return 0, 0
    if old is None:
        return new.count, 0
    if new is None:
        return 0, old.count
    if old.start == new.start and old.end == new.end:
        if np.array_equal(old.data, new.data):
            return 0, 0
        a, b = old.data.ravel(), new.data.ravel()
        changes = sum(int(_POPCOUNT[a[t:t+_BLOCK] ^ b[t:t+_BLOCK]].sum())
                      for t in range(0, a.size, _BLOCK))
        added = (changes + new.count - old.count) // 2
        return added, changes - added

    # Crops can be arbitrarily far apart. Decode only overlapping rows, in bounded slabs.
    start = tuple(map(max, old.start, new.start))
    end = tuple(map(min, old.end, new.end))
    common = 0
    if all(b > a for a, b in zip(start, end)):
        width, height = end[0] - start[0], end[1] - start[1]
        rows = max(1, _BLOCK // width)
        planes = max(1, rows // height)
        for k in range(start[2], end[2], planes):
            for j in range(start[1], end[1], rows):
                lo = start[0], j, k
                hi = end[0], min(j + rows, end[1]), min(k + planes, end[2])
                common += int(np.count_nonzero(old.block(lo, hi) & new.block(lo, hi)))
    return new.count - common, old.count - common


class MaskChanges:
    """Current and opening snapshots share the same packed object until the first edit."""
    def __init__(self):
        self.initial = {}
        self.current = {}

    def load(self, sid, crop):
        if crop is not None:
            self.initial[sid] = self.current[sid] = Packed(crop)

    def update(self, sid, crop):
        old = self.current.get(sid)
        new = Packed(crop) if crop is not None else None
        added, removed = difference(old, new)
        if added or removed:
            if new is None:
                self.current.pop(sid, None)
            else:
                self.current[sid] = new
        return added, removed

    def net_changed(self):
        return sum(sum(difference(self.initial.get(sid), self.current.get(sid)))
                   for sid in self.initial.keys() | self.current.keys())
