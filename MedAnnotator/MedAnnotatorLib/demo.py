"""Deterministic geometric phantoms for offline practice, never derived from patient data."""
import numpy as np

from .i18n import tr

# Keep this order in sync with the numbered offline walkthroughs.
def lessons():
    return (
        ("MR", tr("MR image classification"), "mr"),
        ("CTBoxes", tr("CT boxes and attributes"), "box"),
        ("DRBox", tr("Single-frame radiograph detection"), "drbox"),
        ("CT", tr("CT segmentation inside a box"), "mask"),
        ("DR", tr("Radiograph landmarks and review"), "points"),
        ("Axes", tr("Long and short axes with a freehand path"), "axes"),
    )


CASES = tuple(key for key, _, _ in lessons()) + ("DRDraft",)


def chest_data():
    rng = np.random.default_rng(81)
    z, y, x = np.ogrid[-30:31, -128:128, -160:160]
    body = (x/148)**2 + (y/110)**2 + (z/88)**2 < 1
    arr = np.full(body.shape, -1000, np.int16)
    arr[body] = -85
    arr[(x/141)**2 + (y/103)**2 + (z/80)**2 < 1] = 40
    for sign in (-1, 1):
        lung = ((x-sign*63)/54)**2 + ((y+5)/87)**2 + (z/38)**2 < 1
        arr[lung] = -805
        for i in range(8):
            theta = (i-3.5)*0.39
            for step in range(12):
                u = int(sign*(30 + step*6*np.cos(theta)))
                v = int(-5 + step*7*np.sin(theta))
                thickness = max(1, 4-step//3)
                area = np.s_[0:61, 128+v-thickness:129+v+thickness, 160+u-thickness:161+u+thickness]
                local = lung[area] & (np.abs(z[0:61]+(i-4)*2+step*(1 if i % 2 else -1)) < thickness+1)
                arr[area][local] = 65
    arr[((x+12)/40)**2 + ((y-32)/45)**2 + ((z+3)/24)**2 < 1] = 45
    arr[(x/18)**2 + ((y+75)/15)**2 < 1 - (z/120)**2] = 610
    arr[(x/15)**2 + ((y+75)/12)**2 < 1 - (z/120)**2] = 180
    arr[(x/12)**2 + ((y+22)/12)**2 < 1 - (z/90)**2] = 145
    arr[((x-76)/11)**2 + ((y-26)/9)**2 + (z/4)**2 < 1] = 100
    arr[((x+92)/7)**2 + ((y+35)/6)**2 + ((z-2)/3)**2 < 1] = 25
    for plane in arr:
        plane += rng.normal(0, 15, plane.shape).astype(np.int16)
    return arr, np.array([[0.85, 0, 0, -136], [0, 0.85, 0, -108.8],
                          [0, 0, 2.2, -66], [0, 0, 0, 1]])


def chest():
    import slicer
    volume = slicer.util.addVolumeFromArray(*chest_data(), tr("Practice · 3D phantom"))
    volume.SetAttribute("MedAnnotator.Modality", "CT")
    return volume


def leg_data():
    y, x = np.ogrid[:880, :560]
    a = np.zeros((880, 560), dtype=np.float32) + 80
    for sign in (-1, 1):
        for i, j, width in ((162, 760, 30), (180, 440, 32), (170, 105, 27)):
            px = 280 + sign*(280-i)
            r = ((x-px)/width)**2 + ((y-j)/width)**2
            a += 640*np.exp(-r) + 160*np.exp(-((r-0.75)*6)**2)
        for x0, x1, y0, y1 in ((170, 180, 105, 440), (180, 162, 440, 760)):
            cx = 280+sign*(280-x0-(x1-x0)*(y-y0)/(y1-y0))
            dx = x-cx
            a += (300*np.exp(-(dx/27)**2)+320*np.exp(-((np.abs(dx)-14)/4)**2))*(
                (y > y0+15) & (y < y1-15))
    a += np.random.default_rng(71).normal(0, 12, a.shape)
    return a.astype(np.uint16)[None], np.diag([0.8, 0.8, 1, 1])


def legs():
    import slicer
    v = slicer.util.addVolumeFromArray(*leg_data(), tr("Practice · 2D phantom"))
    v.SetAttribute("MedAnnotator.Modality", "DX")
    return v
