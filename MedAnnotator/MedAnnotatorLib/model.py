"""Versioned, language-independent annotation model. No Slicer or Qt dependencies."""
import copy
import json
import math
import re
import uuid
from pathlib import Path

from .i18n import tr, template_view

TEMPLATE = "medannotator.template/v1"
FORMAT = "medannotator.case/v1"
MAX_TEMPLATE_BYTES = 1_048_576
MAX_DOCUMENT_BYTES = 16_777_216
MAX_INSTANCES = 2048
MAX_CURVES = 512
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")
EMPTY_LANDMARKS = {"points": [], "edges": []}


class ValidationError(ValueError):
    """An actionable, user-facing error, also used by the CLI reader."""


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, tr("Duplicate JSON key {0}", key))
        obj[key] = value
    return obj


def decode(raw, max_bytes=MAX_DOCUMENT_BYTES):
    require(len(raw) <= max_bytes, tr("JSON file is too large"))
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        def invalid(value):
            raise ValidationError(tr("Invalid JSON number {0}", value))
        return json.loads(raw, object_pairs_hook=_unique, parse_constant=invalid)
    except json.JSONDecodeError as exc:
        raise ValidationError(tr("Invalid JSON at line {0}, column {1}. {2}", exc.lineno, exc.colno, exc.msg)) from exc
    except (UnicodeError, RecursionError) as exc:
        raise ValidationError(tr("Use UTF-8 and check the nesting depth of the JSON")) from exc


def encode(obj, pretty=False):
    return json.dumps(obj, ensure_ascii=False, indent=2 if pretty else None,
                      separators=None if pretty else (",", ":"), allow_nan=False)


def _shape(item, required, extras, where):
    require(isinstance(item, dict), tr("{0} must be an object", where))
    missing = set(required) - item.keys()
    extra = item.keys() - set(required) - set(extras)
    require(not missing, tr("{0} is missing {1}", where, ', '.join(sorted(missing))))
    require(not extra, tr("{0} contains unknown fields {1}", where, ', '.join(sorted(extra))))


def _items(value, where, maximum=128, minimum=0):
    require(isinstance(value, list) and minimum <= len(value) <= maximum,
            tr("{0} must be an array of {1} to {2} entries", where, minimum, maximum))
    return value


def _text(value, where, maximum=80, empty=False):
    require(isinstance(value, str) and (empty or value.strip()) and len(value) <= maximum
            and not any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value),
            tr("{0} requires {1}single-line text up to {2} characters", where, tr("nonempty ") if not empty else '', maximum))
    return value


def _id(value, where):
    require(isinstance(value, str) and IDENT.fullmatch(value),
            tr("Use up to 64 ASCII letters, digits, periods, hyphens or underscores for the {0} ID. Start with a letter or digit.", where))
    return value


def _number(value, where, low=-1e12, high=1e12):
    require(type(value) in (int, float) and low <= value <= high and math.isfinite(value),
            tr("{0} must be a number between {1:g} and {2:g}", where, low, high))
    return value


def _named(items, where, extra=(), required=(), minimum=0, maximum=128):
    seen = set()
    for i, item in enumerate(_items(items, where, maximum, minimum)):
        tag = tr("{0} item {1}", where, i+1)
        _shape(item, ("id", "name", *required), extra, tag)
        ident = _id(item["id"], tag)
        require(ident not in seen, tr("Duplicate ID {1} in {0}", where, ident))
        seen.add(ident)
        _text(item["name"], tag)
        if "required" in item:
            require(type(item["required"]) is bool, tr("Set required to true or false for {0}", tag))
    return seen


def _fields(fields, where, classes=None):
    _named(fields, where, ("required", "options", "classes", "min", "max", "unit"), ("type",), maximum=48)
    for field in fields:
        name, kind = field["name"], field["type"]
        require(kind in ("choice", "multi", "text", "number"), tr("Invalid type for {0}", name))
        if "classes" in field:
            values = _items(field["classes"], name, minimum=1)
            require(classes is not None and all(isinstance(c, str) and c in classes for c in values),
                    tr("Invalid class filter for {0}", name))
        if kind in ("choice", "multi"):
            _named(field.get("options"), tr("Options for {0}", name), minimum=1)
        else:
            require("options" not in field, tr("Remove options from the non-choice field {0}", name))
        if kind == "number":
            _text(field.get("unit", ""), name, 16, True)
            lo = _number(field.get("min", -1e12), name)
            hi = _number(field.get("max", 1e12), name)
            require(lo <= hi, tr("The minimum for {0} cannot exceed its maximum", name))
        else:
            require({"unit", "min", "max"}.isdisjoint(field), tr("Remove the range and unit from the non-numeric field {0}", name))


def _landmarks(spec, where):
    _shape(spec, ("points", "edges"), (), where)
    ids = _named(spec["points"], where, ("required",), maximum=256)
    seen = set()
    for edge in _items(spec["edges"], where, 1024):
        a, b = _items(edge, where, 2, 2)
        require(isinstance(a, str) and isinstance(b, str) and a in ids and b in ids and a != b,
                tr("Each edge in {0} needs two distinct, defined landmark IDs", where))
        pair = frozenset(edge)
        require(pair not in seen, tr("Duplicate edge in {0} between {1} and {2}", where, a, b))
        seen.add(pair)


def validate_template(t):
    _shape(t, ("format", "id", "name", "modality", "image_fields", "classes", "instance_fields",
               "landmarks", "windows"), ("instance_landmarks",), tr("Template"))
    require(t["format"] == TEMPLATE, tr("Select a template with format {0}", TEMPLATE))
    _id(t["id"], tr("Template"))
    _text(t["name"], tr("Template name"))
    require(t["modality"] in ("CT", "MR", "DX", "ANY"), tr("Modality must be CT, MR, DX or ANY"))
    classes = _named(t["classes"], tr("Instance classes"), required=("color",), minimum=1)
    for c in t["classes"]:
        require(isinstance(c["color"], str) and COLOR.fullmatch(c["color"]), tr("Use #RRGGBB for colors"))
    _fields(t["image_fields"], tr("Image classification"))
    _fields(t["instance_fields"], tr("Instance attributes"), classes)
    _landmarks(t["landmarks"], tr("Image landmarks"))
    _landmarks(t.get("instance_landmarks", EMPTY_LANDMARKS), tr("Instance landmarks"))
    for w in _items(t["windows"], tr("Window and level"), 24):
        _shape(w, ("name", "width", "level"), (), tr("Window and level"))
        _text(w["name"], tr("Preset name"), 20)
        _number(w["width"], w["name"], 0.001, 1e9)
        _number(w["level"], w["name"], -1e9, 1e9)
    require(len(encode(t).encode("utf-8")) <= MAX_TEMPLATE_BYTES, tr("Template exceeds 1 MiB"))
    return t


def read_template(path):
    with Path(path).open("rb") as stream:
        return validate_template(decode(stream.read(MAX_TEMPLATE_BYTES + 1), MAX_TEMPLATE_BYTES))


def applicable_fields(t, class_id):
    return [f for f in t["instance_fields"] if "classes" not in f or class_id in f["classes"]]


def class_info(t, class_id):
    for c in t["classes"]:
        if c["id"] == class_id:
            return c
    raise ValidationError(tr("Unknown template class {0}", class_id))


def new_case(template, image, modality=None):
    validate_template(template)
    return {"format": FORMAT, "status": "draft", "template": copy.deepcopy(template),
            "image": copy.deepcopy(image), "modality": modality or template["modality"],
            "image_values": {}, "instances": [], "points": {}, "curves": []}


def new_instance(case, class_id, box=None):
    require(len(case["instances"]) < MAX_INSTANCES, tr("Instance limit reached"))
    class_info(case["template"], class_id)
    serial = max((obj["number"] for obj in case["instances"]), default=0) + 1
    return {"id": uuid.uuid4().hex, "number": serial, "class_id": class_id, "name": "",
            "values": {}, "box": box, "points": {}, "mask": None}


def caption(t, obj):
    label = obj["name"] or class_info(template_view(t), obj["class_id"])["name"]
    return f"#{obj['number']:02d}  {label}"


def change_class(t, obj, class_id):
    class_info(t, class_id)
    allowed = {f["id"] for f in applicable_fields(t, class_id)}
    obj["values"] = {k: v for k, v in obj["values"].items() if k in allowed}
    obj["class_id"] = class_id


def parse_number(text, field):
    try:
        number = float(text)
    except (TypeError, ValueError) as exc:
        raise ValidationError(tr("Enter a number for “{0}”", field['name'])) from exc
    return _number(number, field["name"], field.get("min", -1e12), field.get("max", 1e12))


def _values(fields, values, prefix, issues, linked=()):
    _shape(values, (), [f["id"] for f in fields], prefix)
    for f in fields:
        key, name = f["id"], prefix + " · " + f["name"]
        if key not in values:
            if f.get("required", False) and key not in linked:
                issues.append(name + tr(" is missing"))
            continue
        val = values[key]
        if f["type"] == "text":
            _text(val, name, 500)
        elif f["type"] == "number":
            _number(val, name, f.get("min", -1e12), f.get("max", 1e12))
        else:
            ids = {c["id"] for c in f["options"]}
            selected = [val] if f["type"] == "choice" else _items(val, name, minimum=1)
            require(all(isinstance(v, str) and v in ids for v in selected)
                    and len(selected) == len(set(selected)), tr("Invalid or duplicate option for {0}", name))


def _ints(v, name, minimum):
    _items(v, name, 3, 3)
    require(all(type(n) is int and minimum <= n <= 32767 for n in v), tr("{0} must contain three integers", name))


def validate_image(image):
    _shape(image, ("size_ijk", "ijk_to_ras", "sha256"), (), tr("Image information"))
    size = image["size_ijk"]
    _ints(size, tr("Image dimensions"), 1)
    m = _items(image["ijk_to_ras"], tr("Image geometry matrix"), 4, 4)
    for row in m:
        for n in _items(row, tr("Image geometry matrix"), 4, 4):
            _number(n, tr("Image geometry matrix"))
    require(m[3] == [0, 0, 0, 1], tr("Invalid IJK to RAS transform"))
    require(isinstance(image["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", image["sha256"]),
            tr("Missing image fingerprint"))
    return size


def check_source(expected, actual):
    validate_image(expected)
    validate_image(actual)
    require(expected["size_ijk"] == actual["size_ijk"], tr("Dimensions differ. Select the original image."))
    require(all(abs(a-b) <= 1e-5 for ra, rb in zip(expected["ijk_to_ras"], actual["ijk_to_ras"])
                for a, b in zip(ra, rb)), tr("Orientation, spacing or origin differs. Select the original image."))
    require(expected["sha256"] == actual["sha256"], tr("Pixel fingerprint differs. Check the series and whether the image has changed."))


def validate_box(box, size):
    _shape(box, ("min_ijk", "max_ijk_exclusive", "slice_axis"), (), tr("Bounding box"))
    lo, hi, axis = box["min_ijk"], box["max_ijk_exclusive"], box["slice_axis"]
    _ints(lo, tr("Box start"), 0)
    _ints(hi, tr("Box end"), 1)
    require(all(a < b <= n for a, b, n in zip(lo, hi, size)), tr("Box is empty or outside the image"))
    require(axis is None or (type(axis) is int and 0 <= axis < 3 and hi[axis] - lo[axis] == 1),
            tr("A 2D box must cover exactly one slice"))
    require(size[2] != 1 or axis == 2, tr("Single-frame images require 2D boxes"))
    return box


def validate_position(pos, size):
    for v, n in zip(_items(pos, tr("Point coordinates"), 3, 3), size):
        _number(v, tr("Point coordinates"), -0.5, n - 0.5)
        require(n != 1 or v == 0, tr("The single-slice coordinate must be zero"))
    return pos


# Optional v1 convention. Only this exact field/point pairing opts in.
POINT_STATES = ("visible", "estimated", "out_of_fov", "unlocalizable")
LOCATED = POINT_STATES[:2]


def status_fields(spec, fields):
    optional = {"status_" + p["id"]: p["id"] for p in spec["points"] if not p.get("required", True)}
    return {optional[f["id"]]: f for f in fields if f["id"] in optional and
            f["type"] == "choice" and f.get("required") and
            {o["id"] for o in f["options"]} == set(POINT_STATES)}


def status_field(point):
    labels = (tr("Visible"), tr("Estimate"), tr("Out of view"), tr("Unlocatable"))
    return {"id": "status_" + point["id"], "name": point["name"], "type": "choice",
            "required": True, "options": [{"id": k, "name": v} for k, v in zip(POINT_STATES, labels)]}


def missing(spec, points, linked=None, values=None):
    """Include both unresolved states and inconsistent state/coordinate pairs."""
    result = []
    for p in spec["points"]:
        key = p["id"]
        if linked and key in linked:
            state = (values or {}).get(linked[key]["id"])
            if state not in POINT_STATES or (state in LOCATED) != (key in points):
                result.append(p)
        elif p.get("required", True) and key not in points:
            result.append(p)
    return result


def _points(spec, points, size, prefix, issues, fields, values):
    linked = status_fields(spec, fields)
    _values(fields, values, prefix, issues, {f["id"] for f in linked.values()})
    _shape(points, (), [p["id"] for p in spec["points"]], prefix)
    for pos in points.values():
        validate_position(pos, size)
    names = []
    for p in missing(spec, points, linked, values):
        key = p["id"]
        if key not in linked:
            names.append(p["name"])
            continue
        state = values.get(linked[key]["id"])
        if not state:
            names.append(p["name"])
        else:
            reason = (tr("Place the point or change its status") if state in LOCATED else
                      tr("Clear the coordinate or change its status"))
            issues.append(prefix + " · " + p["name"] + " · " + reason)
    if names:
        issues.append(prefix + tr(" · Missing landmarks — ") + tr(", ").join(names))


def validate_mask(mask, size):
    _shape(mask, ("start_ijk", "size_ijk", "voxel_count", "sha256"), (), tr("Segmentation mask"))
    _ints(mask["start_ijk"], tr("Mask origin"), 0)
    _ints(mask["size_ijk"], tr("Mask size"), 1)
    require(all(a + b <= c for a, b, c in zip(mask["start_ijk"], mask["size_ijk"], size)),
            tr("Mask extends outside the image"))
    require(type(mask["voxel_count"]) is int and 0 < mask["voxel_count"] <= math.prod(mask["size_ijk"]),
            tr("Invalid mask voxel count"))
    require(isinstance(mask["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", mask["sha256"]),
            tr("Invalid mask checksum"))


def review(case):
    """Raise on corrupt input, return all correctable omissions (allowed in drafts)."""
    _shape(case, ("format", "status", "template", "image", "modality", "image_values",
                  "instances", "points", "curves"), (), tr("Labels"))
    require(case["format"] == FORMAT, tr("Unknown annotation format version"))
    require(case["status"] in ("draft", "complete"), tr("Invalid annotation status"))
    require(case["modality"] in ("CT", "MR", "DX", "ANY"), tr("Invalid annotation modality"))
    t = template_view(validate_template(case["template"]))
    size = validate_image(case["image"])
    issues = []
    _points(t["landmarks"], case["points"], size, tr("Image"), issues,
            t["image_fields"], case["image_values"])
    seen, numbers = set(), set()
    for obj in _items(case["instances"], tr("Annotation instances"), MAX_INSTANCES):
        _shape(obj, ("id", "number", "class_id", "name", "values", "box", "points", "mask"), (), tr("Instances"))
        ident = _id(obj["id"], tr("Instances"))
        require(re.fullmatch(r"[0-9a-f]{32}", ident) and ident not in seen, tr("Invalid or duplicate instance ID"))
        seen.add(ident)
        num = obj["number"]
        require(type(num) is int and 0 < num <= 999999 and num not in numbers, tr("Invalid or duplicate instance number"))
        numbers.add(num)
        _text(obj["name"], tr("Instance name"), 80, True)
        class_info(t, obj["class_id"])
        prefix = caption(t, obj)
        _points(t.get("instance_landmarks", EMPTY_LANDMARKS), obj["points"], size, prefix, issues,
                applicable_fields(t, obj["class_id"]), obj["values"])
        if obj["box"] is not None:
            validate_box(obj["box"], size)
        if obj["mask"] is not None:
            validate_mask(obj["mask"], size)
        if not obj["box"] and not obj["mask"] and not obj["points"]:
            issues.append(prefix + tr(" · Add a box, mask or landmark"))
    for curve in _items(case["curves"], tr("Path"), MAX_CURVES):
        _shape(curve, ("id", "name", "points_ijk"), (), tr("Path"))
        ident = _id(curve["id"], tr("Path"))
        require(re.fullmatch(r"[0-9a-f]{32}", ident) and ident not in seen, tr("Invalid or duplicate path ID"))
        seen.add(ident)
        _text(curve["name"], tr("Path name"))
        for pos in _items(curve["points_ijk"], tr("Path coordinates"), 10000, 2):
            validate_position(pos, size)
        require(any(p != curve["points_ijk"][0] for p in curve["points_ijk"][1:]),
                tr("Use at least two distinct vertices for a path"))
    return issues
