"""Small PythonQt helpers used by the workbench and its dialogs."""
from contextlib import contextmanager
import logging
import traceback
import qt
import slicer

from . import EMAIL, model

from .i18n import tr, template_view

PRIMARY = """QPushButton { background-color: #087b71; color: white; font-weight:600;
 border: 1px solid #087268; border-radius: 4px; padding: 4px 8px; }
 QPushButton:hover { background-color: #09695f; }
 QPushButton:pressed { background-color:#03534d; }
 QPushButton:disabled { background-color:#8da5a4; border-color:#8da5a4; color:#eef3f2; }"""
SELECTED = """QPushButton:checked { background-color: #0a7169; border:1px solid #0a7169;
 color:#ffffff; font-weight:600; border-radius:4px; }"""
DANGER = "QPushButton:enabled { color: #cc514b; }"


def style_panel(frame):
    families = qt.QFontDatabase().families()
    for family in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"):
        if family in families:
            frame.setFont(qt.QFont(family, 9))
            break
    dark = frame.palette.color(qt.QPalette.Window).lightness() < 128
    border, bg, hover, active, alt, ink = (
        ("#536165", "#364247", "#405357", "#214c4b", "#303c42", "#73e1d0")
        if dark else ("#cfdbdc", "#f9fbfb", "#e9f3f3", "#e1f3f0", "#f5f8f8", "#076a61"))
    frame.setStyleSheet(f"""
      QWidget {{ font-family:"{frame.font.family()}"; font-size:9pt; }}
      QPushButton {{ border:1px solid {border}; border-radius:4px; padding:1px 6px; background:{bg}; }}
      QPushButton:hover:enabled {{ border-color:#399589; background:{hover}; }}
      QPushButton:pressed:enabled {{ background:{active}; }}
      QPushButton:disabled {{ color:#96a2a5; }}
      QPushButton::menu-indicator {{ subcontrol-position: center right; right:4px; }}
      QComboBox, QLineEdit, QDoubleSpinBox, QSpinBox {{ min-height:23px; }}
      QTabWidget::pane {{ border:1px solid {border}; border-radius:3px; }}
      QTabBar::tab {{ border:0; border-bottom:2px solid transparent; padding:5px 9px; }}
      QTabBar::tab:selected {{ color:{ink}; border-bottom:2px solid #139884; background:{hover}; }}
      QTabBar::tab:hover {{ background:{hover}; }}
      QTreeWidget {{ border:1px solid {border}; border-radius:3px; alternate-background-color:{alt}; }}
      QHeaderView::section {{ background:{alt}; border:0; border-bottom:1px solid {border}; padding:3px; }}
    """)


def protect(callback):
    def run(*args):
        try:
            return callback(*args)
        except Exception as exc:
            report(exc)
    return run


def report(exc):
    if not isinstance(exc, model.ValidationError):
        logging.error(traceback.format_exc())
    dialog = qt.QMessageBox(slicer.util.mainWindow())
    dialog.setWindowTitle(tr("MedAnnotator"))
    dialog.setIcon(qt.QMessageBox.Warning)
    dialog.setTextFormat(qt.Qt.PlainText)
    dialog.setText(str(exc) or tr("Could not complete the action. Check your input."))
    dialog.addButton(tr("Got it"), qt.QMessageBox.AcceptRole).toolTip = tr("Close this message and return to annotation.")
    dialog.exec_()


def confirm(title, message, action=None, cancel=None, parent=None):
    action, cancel = action or tr("Continue"), cancel or tr("Cancel")
    dialog = qt.QMessageBox(parent or slicer.util.mainWindow())
    dialog.setWindowTitle(title)
    dialog.setIcon(qt.QMessageBox.Question)
    dialog.setTextFormat(qt.Qt.PlainText)
    dialog.setText(message)
    yes = dialog.addButton(action, qt.QMessageBox.AcceptRole)
    no = dialog.addButton(cancel, qt.QMessageBox.RejectRole)
    yes.toolTip = {
        tr("Switch image"): tr("Switch images and keep the current task in this scene."),
        tr("Create copy"): tr("Apply the spatial transform to a new copy and keep the source."),
        tr("Clear and switch"): tr("Clear annotations for this image and use the new template."),
        tr("Change"): tr("Change class and clear fields that no longer apply."),
        tr("Place missing"): tr("Jump to the first missing required landmark."),
        tr("Save anyway"): tr("Keep the current results and add missing points later."),
        tr("Delete"): tr("Confirm deletion of the selection."),
        tr("Replace"): tr("Replace the current content.")
    }.get(action, tr("Confirm and continue."))
    no.toolTip = tr("Return to the missing required landmark.") if cancel == tr("Return to points") else tr("Keep the current content and go back.")
    dialog.setDefaultButton(no)
    dialog.setEscapeButton(no)
    dialog.exec_()
    return dialog.clickedButton() == yes


@contextmanager
def busy():
    qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
    try:
        yield
    finally:
        qt.QApplication.restoreOverrideCursor()


@contextmanager
def blocked(widget):
    old = widget.blockSignals(True)
    try:
        yield widget
    finally:
        widget.blockSignals(old)


def layout(widget=None, horizontal=False, spacing=5, margin=0):
    cls = qt.QHBoxLayout if horizontal else qt.QVBoxLayout
    obj = cls(widget) if widget is not None else cls()
    obj.setSpacing(spacing)
    obj.setContentsMargins(margin, margin, margin, margin)
    return obj


def row(*widgets, spacing=4):
    h = layout(horizontal=True, spacing=spacing)
    for w in widgets:
        if w is None:
            h.addStretch(1)
        elif isinstance(w, tuple):
            h.addWidget(*w)
        elif isinstance(w, qt.QLayout):
            h.addLayout(w)
        else:
            h.addWidget(w)
    return h


def label(text="", bold=False, wrap=False):
    l = qt.QLabel()
    l.setTextFormat(qt.Qt.PlainText)
    l.text = text
    l.wordWrap = wrap
    if bold:
        l.setStyleSheet("font-weight: 600;")
    if wrap:
        l.setMinimumWidth(30)
        l.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Preferred)
    return l


def line():
    w = qt.QFrame()
    w.setFrameShape(qt.QFrame.HLine)
    w.setFrameShadow(qt.QFrame.Sunken)
    return w


def credit_label():
    credit = label(EMAIL)
    credit.objectName = "MedAnnotatorCredit"
    credit.setStyleSheet("font-size:11px; padding:3px 0;")
    credit.setAlignment(qt.Qt.AlignCenter)
    credit.setTextInteractionFlags(qt.Qt.TextSelectableByMouse | qt.Qt.TextSelectableByKeyboard)
    credit.toolTip = tr("Select the address and press Ctrl+C to copy.")
    return credit


def common_tips():
    return {
        tr("Got it"): tr("Close help and return to annotation."),
        tr("Cancel"): tr("Discard this action and close the dialog."),
        tr("OK"): tr("Confirm these settings."),
        tr("Apply"): tr("Set the box to the specified voxel bounds."),
        tr("Start painting"): tr("Create a mask of the selected class and start editing."),
        tr("Apply and remember"): tr("Set width and level and update the current session’s custom window.")
    }


def button(text, callback=None, style="", tip="", checkable=False):
    b = qt.QPushButton(text)
    b.setAutoDefault(False)
    b.setMinimumHeight(26)
    b.setCheckable(checkable)
    if style or checkable:
        b.styleSheet = style or SELECTED
    b.toolTip = tip or common_tips()[text]
    if callback:
        b.connect("clicked()", protect(callback))
    return b


def combo(callback=None):
    c = qt.QComboBox()
    c.minimumContentsLength = 3
    c.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
    c.setMinimumHeight(26)
    if callback:
        c.connect("currentIndexChanged(int)", protect(callback))
    return c


def fill_combo(combo_box, items, index=0):
    with blocked(combo_box):
        combo_box.clear()
        for item in items:
            combo_box.addItem(item)
        combo_box.currentIndex = index


def clear(layout_obj):
    # Keep the widget parent until Qt processes DeferredDelete. Detaching hidden
    # controls as top-level windows can crash Qt when Slicer shuts down.
    while layout_obj.count():
        item = layout_obj.takeAt(0)
        child = item.widget()
        if child:
            child.hide()
            child.deleteLater()
        elif item.layout():
            clear(item.layout())
            item.layout().deleteLater()


def spin(value, minimum, maximum, decimals=0, suffix=""):
    s = qt.QDoubleSpinBox() if decimals else qt.QSpinBox()
    if decimals:
        s.decimals = decimals
    s.setRange(minimum, maximum)
    s.value = value
    s.suffix = suffix
    s.setKeyboardTracking(False)
    return s


def dialog(title, width=370):
    d = qt.QDialog(slicer.util.mainWindow())
    style_panel(d)
    d.setWindowTitle(title)
    d.setMinimumWidth(width)
    return d, layout(d, margin=14, spacing=9)


def actions(d, ok=None, on_ok=None):
    ok = ok or tr("OK")
    action = button(ok, on_ok or d.accept, PRIMARY)
    return row(None, button(tr("Cancel"), d.reject), action)


def list_widget(columns, height):
    tree = qt.QTreeWidget()
    tree.setColumnCount(len(columns))
    tree.setHeaderLabels(columns)
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    tree.setAlternatingRowColors(True)
    tree.setSelectionMode(qt.QAbstractItemView.SingleSelection)
    tree.setEditTriggers(qt.QAbstractItemView.NoEditTriggers)
    tree.setFixedHeight(height)
    tree.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarAlwaysOff)
    tree.header().setStretchLastSection(False)
    for i in range(len(columns)):
        tree.header().setSectionResizeMode(i, qt.QHeaderView.Stretch if i == 0 else qt.QHeaderView.ResizeToContents)
    tree.styleSheet = """QTreeWidget::item { padding: 3px 2px; }
        QTreeWidget::item:selected {background-color:#116e6b; color: white;}"""
    return tree


def swatch(code):
    pixmap = qt.QPixmap(11, 11)
    pixmap.fill(qt.QColor(code))
    return qt.QIcon(pixmap)


class Fields(qt.QWidget):
    """Bind template fields to stable IDs. The UI never persists translated labels."""
    def __init__(self):
        super().__init__()
        self.form = layout(self, spacing=6)
        self.controls = {}
        self.finishers = []

    def flush(self):
        """Keyboard shortcuts do not move focus away from a line edit."""
        if self.isEnabled():
            for finish in self.finishers:
                finish()

    def build(self, session, sid=None):
        clear(self.form)
        self.controls = {}
        self.finishers = []
        if not session:
            return
        if sid:
            obj = session.instance(sid)
            values, schema = obj["values"], model.applicable_fields(template_view(session.template), obj["class_id"])
        else:
            values, schema = session.case["image_values"], template_view(session.template)["image_fields"]
        linked = {f["id"] for f in session.point_fields(sid).values()}
        schema = [f for f in schema if f["id"] not in linked]
        for f in schema:
            self._field(session, sid, f, values.get(f["id"]))
        if not schema:
            self.form.addWidget(label(tr("This template has no fields"), wrap=True))
        self.setEnabled(sid not in session.locked and sid not in session.hidden)

    def _field(self, session, sid, f, selected):
        key = f["id"]
        title = label(f["name"] + (" *" if f.get("required") else ""))
        title.setMinimumWidth(min(110, max(72, qt.QFontMetrics(title.font).horizontalAdvance(title.text) + 5)))
        title.setMaximumWidth(110)
        title.wordWrap = True
        title.toolTip = f["name"]
        def submit(value):
            if not session.closed:
                session.set_value(sid, key, value)
        if f["type"] == "choice":
            control = combo()
            options = f["options"]
            ids = [None] + [o["id"] for o in options]
            fill_combo(control, [tr("Select…")] + [o["name"] for o in options], ids.index(selected))
            control.connect("currentIndexChanged(int)", protect(lambda i: submit(ids[i])))
        elif f["type"] == "multi" and len(f["options"]) > 8:
            # Bound the sidebar even for a long vocabulary. Cancel leaves the form intact.
            selected_ids = list(selected or [])
            control = button("", tip=f["name"])
            control.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)

            def summary():
                names = [o["name"] for o in f["options"] if o["id"] in selected_ids]
                control.text = (tr("{0} selected…", len(names)) if names else tr("Choose options…"))
                control.toolTip = "\n".join(names) if names else f["name"]

            def choose():
                d, form = dialog(f["name"], 410)
                scroll = qt.QScrollArea()
                scroll.setWidgetResizable(True)
                panel = qt.QWidget()
                grid = qt.QGridLayout(panel)
                options = {}
                for i, o in enumerate(f["options"]):
                    cb = qt.QCheckBox(o["name"])
                    cb.toolTip = o["name"]
                    cb.checked = o["id"] in selected_ids
                    grid.addWidget(cb, i // 2, i % 2)
                    options[o["id"]] = cb
                scroll.setWidget(panel)
                scroll.setMinimumHeight(min(320, 48 + 32 * ((len(options) + 1) // 2)))
                form.addWidget(scroll)
                form.addLayout(actions(d))
                if d.exec_():
                    picked = [key for key, cb in options.items() if cb.checked]
                    if set(picked) != set(selected_ids):
                        submit(picked)
                        selected_ids[:] = picked
                        summary()

            summary()
            control.connect("clicked()", protect(choose))
        elif f["type"] == "multi":
            control = qt.QWidget()
            grid = qt.QGridLayout(control)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(4)
            boxes = {}
            for i, option in enumerate(f["options"]):
                cb = qt.QCheckBox(option["name"])
                cb.toolTip = tr("Toggle “{0}”. Multiple answers are allowed.", option['name'])
                cb.checked = option["id"] in (selected or [])
                boxes[option["id"]] = cb
                cb.connect("clicked()", protect(lambda: submit([k for k, c in boxes.items() if c.checked])))
                grid.addWidget(cb, i//2, i % 2)
        else:
            control = qt.QLineEdit()
            control.maxLength = 500
            control.connect("textEdited(QString)", lambda *_: session.activity.touch())
            control.text = "" if selected is None else str(selected)
            if f["type"] == "number":
                control.placeholderText = " ".join(
                    [str(f.get("min", "")), "–", str(f.get("max", "")), f.get("unit", "")]).strip()
            else:
                control.placeholderText = tr("Enter text")
            committed = control.text
            def finish():
                nonlocal committed
                text = control.text.strip()
                if session.closed or control.text == committed:
                    return
                try:
                    submit(model.parse_number(text, f) if text and f["type"] == "number" else text or None)
                    committed = control.text
                except Exception:
                    data = session.instance(sid)["values"] if sid else session.case["image_values"]
                    control.text = str(data.get(key, ""))
                    committed = control.text
                    raise
            self.finishers.append(finish)
            control.connect("editingFinished()", protect(finish))
        self.controls[key] = control
        self.form.addLayout(row(title, (control, 1)))
