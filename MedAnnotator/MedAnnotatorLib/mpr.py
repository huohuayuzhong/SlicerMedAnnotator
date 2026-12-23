"""Small, session-local controls for the three standard slice views."""
import math

import qt
import slicer

from .activity_ui import command
from .geometry import toolbar_position
from .widgets import layout, protect

from .i18n import tr


PLANES = ("Red", "Yellow", "Green")


def shows_volume(w, session):
    node = w.mrmlSliceNode()
    return (w.sliceView().visible and node and node.GetScene()
            and node.GetLayoutGridRows() == 1 and node.GetLayoutGridColumns() == 1
            and w.mrmlSliceCompositeNode().GetBackgroundVolumeID() == session.volume.GetID())


class FollowDrag:
    """Only the other planes move, by offset. Preserve their pan and zoom."""
    def __init__(self, session, targets):
        self.session = session
        self.targets = [(w, w.sliceLogic().GetSliceOffset()) for w in targets]
        self.previous = None

    def update(self, ijk):
        # Snap in the volume's own axes so oblique acquisitions also land on voxels.
        g = self.session.geometry
        voxel = tuple(max(0, min(n - 1, math.floor(p + 0.5))) for p, n in zip(ijk, g.size))
        if voxel == self.previous:
            return
        self.previous = voxel
        ras = g.ras(voxel)
        for w, _ in self.targets:
            if shows_volume(w, self.session):
                w.mrmlSliceNode().JumpSliceByOffsetting(*ras)

    def cancel(self):
        if self.previous is None or self.session.closed or slicer.mrmlScene.IsClosing():
            return
        for w, offset in self.targets:
            if shows_volume(w, self.session):
                w.sliceLogic().SetSliceOffset(offset)


def switch_icon(on):
    """Draw once per state, without an external icon font or image files."""
    pix = qt.QPixmap(48, 28)
    pix.fill(qt.Qt.transparent)
    p = qt.QPainter(pix)
    try:
        p.setRenderHint(qt.QPainter.Antialiasing)
        p.setPen(qt.Qt.NoPen)
        p.setBrush(qt.QColor("#65ead6" if on else "#6c7c85"))
        p.drawRoundedRect(1, 1, 46, 26, 13, 13)
        p.setBrush(qt.QColor("#073735" if on else "#f4f7f9"))
        p.drawEllipse(24 if on else 4, 4, 20, 20)
    finally:
        p.end()
    return qt.QIcon(pix)


class SliceBar:
    def __init__(self, owner, w):
        self.owner, self.widget = owner, w
        self.frame = qt.QFrame(w.sliceView())
        self.frame.objectName = "MedAnnotatorMPR"
        self.frame.setFont(owner.ui.frame.font)
        self.frame.setStyleSheet("""
            QFrame#MedAnnotatorMPR { background:rgba(11,24,31,220);
                border:1px solid rgba(183,203,204,120); border-radius:6px; }
            QPushButton { color:#f4f9fa; background:transparent; font-size:12px;
                padding:1px 5px; border:1px solid transparent; border-radius:4px; }
            QPushButton:checked { background:#0b514e; border-color:#19746b; }
            QPushButton:disabled { color:#99acb1; background:transparent; border-color:transparent; }
            QPushButton:hover:enabled { background:#106d66; border-color:#73dccc; }
            QPushButton:pressed:enabled { background:#003f3c; }
        """)
        self.frame.hide()
        row = layout(self.frame, horizontal=True, spacing=2, margin=3)

        def action(key, text, tip, fn, checkable=False):
            b = qt.QPushButton(text, self.frame)
            b.objectName = "MedAnnotatorMPR" + key
            b.setFont(owner.ui.frame.font)
            b.toolTip = tip
            b.setFocusPolicy(qt.Qt.NoFocus)
            b.setCheckable(checkable)
            b.setFixedHeight(23)
            b.setIconSize(qt.QSize(21, 12))
            b.connect("clicked()", protect(fn))
            row.addWidget(b)
            return b

        self.locate = action("Locate", tr("Center"), tr("Center slices on the selected box and preserve zoom."), owner.locate)
        self.controls = action("Controls", tr("Handles"), tr("Show or hide handles and numbered buttons. Hiding them disables dragging but keeps the outlines."),
                               owner.toggle_controls, True)
        self.follow = action("Follow", tr("Follow"), tr("Other planes track the pointer as you drag a box, edge or corner."), owner.toggle_follow, True)
        self.state = None

    def refresh(self, can_locate, can_follow, rect):
        q = self.widget.sliceView()
        on, follow = self.owner.show_handles, self.owner.follow
        compact = q.width < 202
        state = (on, follow, can_locate, can_follow, compact)
        if self.state != state:
            self.state = state
            self.locate.enabled = can_locate
            self.locate.toolTip = (tr("Center slices on the selected box and preserve zoom.") if can_locate else tr("Select an instance with a box first."))
            self.controls.checked = on
            self.follow.checked = follow
            self.follow.enabled = can_follow
            self.follow.toolTip = (tr("Other planes follow when moving or resizing a box. Esc restores the previous view.")
                                   if can_follow else tr("Show the same volume in multiple planes and enable Handles to use Follow."))
            for b in (self.controls, self.follow):
                b.setIcon(qt.QIcon() if compact else self.owner.icons[b.checked])
            self.frame.setFixedSize(self.frame.sizeHint)
        # Keep controls in the viewport in both standard and high-DPI layouts.
        pos = toolbar_position((q.width, q.height), (self.frame.width, self.frame.height), rect)
        if pos is None:
            self.frame.hide()
            return
        x, y = pos
        if (x, y) != (self.frame.x, self.frame.y):
            self.frame.move(x, y)
        if not self.frame.visible:
            self.frame.show()
        return (x, y, x + self.frame.width, y + self.frame.height)


class MPRTools:
    def __init__(self, ui):
        self.ui = ui
        self.bars = {}
        self.show_handles = True
        self.follow = False
        self.icons = {on: switch_icon(on) for on in (False, True)}

    def attach(self, w):
        name = w.mrmlSliceNode().GetLayoutName()
        if name in PLANES:
            self.bars[name] = SliceBar(self, w)

    def clear(self):
        for bar in self.bars.values():
            bar.frame.hide()
            bar.frame.deleteLater()
        self.bars.clear()

    def locate(self):
        s = self.ui.session
        if s and s.current and s.current["box"]:
            self.ui.locate()

    @command
    def toggle_controls(self):
        self.show_handles = not self.show_handles
        self.ui.update_box_controls()
        self.ui.hint(tr("Handles on. Drag inside to move or drag an edge or corner to resize.") if self.show_handles
                     else tr("Outlines remain visible. Enable Handles to drag boxes again."))

    @command
    def toggle_follow(self):
        self.follow = not self.follow
        self.ui.tools.box_tags.schedule()
        self.ui.hint(tr("Follow is on. Other planes track the pointer as you drag. Esc restores them.") if self.follow
                     else tr("Follow is off. Other planes stay on their current slices while you edit."))

    def targets(self, source, s):
        if s.geometry.size[2] == 1 or source.mrmlSliceNode().GetLayoutName() not in PLANES:
            return []
        group = source.mrmlSliceNode().GetViewGroup()
        return [bar.widget for bar in self.bars.values() if bar.widget != source
                and shows_volume(bar.widget, s) and bar.widget.mrmlSliceNode().GetViewGroup() == group]

    def tracker(self, source, s):
        if self.follow and self.show_handles and shows_volume(source, s):
            targets = self.targets(source, s)
            if targets:
                return FollowDrag(s, targets)

    def place(self, name, session, rect):
        bar = self.bars.get(name)
        if bar:
            if not session:
                bar.frame.hide()
                return
            can_follow = self.show_handles and bool(self.targets(bar.widget, session))
            return bar.refresh(bool(session.current and session.current["box"]), can_follow, rect)
