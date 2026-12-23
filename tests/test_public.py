"""Public data, language separation and offline documentation regression tests."""
import ast
import contextlib
import copy
import io
import json
import re
import string
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "MedAnnotator"
RES = MODULE / "Resources"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(MODULE))
from MedAnnotatorLib import bundle, demo, i18n, model
from MedAnnotatorLib.zh_CN import STRINGS
from tools import make_examples, parse_examples, read_annotation


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchors = set()
        self.links = []

    def handle_starttag(self, tag, attrs):
        kv = dict(attrs)
        if "id" in kv:
            self.anchors.add(kv["id"])
        for name in ("href", "src"):
            if name in kv:
                self.links.append((tag, kv[name]))


class PublicTests(unittest.TestCase):
    def setUp(self):
        self.previous = i18n.language()
        i18n.configure("en")

    def tearDown(self):
        i18n.configure(self.previous)

    def test_locales_and_preference(self):
        self.assertEqual(i18n.configure("", "zh_CN"), "zh")
        self.assertEqual(i18n.tr("Center"), "定位")
        self.assertEqual(i18n.configure("en", "zh_CN"), "en")
        self.assertEqual(i18n.configure("unknown", "es_ES"), "en")
        self.assertEqual(i18n.tr("Center"), "Center")

    def test_all_literal_messages_and_formats(self):
        fmt = string.Formatter()

        def fields(text):
            return sorted((k, spec, mode) for _, k, spec, mode in fmt.parse(text) if k is not None)

        for path in MODULE.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for call in ast.walk(tree):
                if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "tr":
                    if isinstance(call.args[0], ast.Constant):
                        self.assertIn(call.args[0].value, STRINGS, f"{path.name}:{call.lineno}")
        for en, zh in STRINGS.items():
            self.assertTrue(zh)
            self.assertEqual(fields(en), fields(zh), en)

    def test_templates_are_immutable_and_custom_labels_are_verbatim(self):
        files = sorted((RES / "Templates").glob("*.json"))
        specs = [model.read_template(f) for f in files]
        self.assertEqual([t["id"] for t in specs], ["general", "lung", "mr", "dx", "leg", "spine", "axes"])
        i18n.configure("zh")
        for t in specs:
            before = copy.deepcopy(t)
            view = i18n.template_view(t)
            self.assertNotEqual(view["name"], t["name"])
            self.assertEqual(t, before)
            self.assertEqual([c["id"] for c in view["classes"]], [c["id"] for c in t["classes"]])
            model.validate_template(view)
            custom = copy.deepcopy(t)
            custom["name"] = "Custom · 中文"
            custom["classes"][0]["name"] = "Lung"
            self.assertIs(i18n.template_view(custom), custom)
            self.assertEqual(custom["classes"][0]["name"], "Lung")
            self.assertEqual(i18n.template_view(t), view)

    def test_examples_are_synthetic(self):
        expected = {key + bundle.SUFFIX for key in demo.CASES} | {"MR.nrrd"}
        self.assertEqual({p.name for p in (RES / "Examples").iterdir() if p.is_file()}, expected)
        make_examples.verify_examples()

    def test_example_counts_and_mask_cropping(self):
        expected = {"MR": (0, 0, 0, 0, 0, 0, 0), "CTBoxes": (2, 2, 0, 0, 0, 0, 0),
                    "DRBox": (1, 1, 0, 0, 0, 0, 0), "CT": (2, 2, 1, 0, 0, 0, 0),
                    "DR": (0, 0, 0, 6, 4, 0, 0), "Axes": (2, 2, 0, 8, 4, 1, 0),
                    "DRDraft": (0, 0, 0, 5, 3, 0, 1)}
        for name, counts in expected.items():
            path = RES / "Examples" / (name + bundle.SUFFIX)
            item = parse_examples.parse_case(path)
            self.assertEqual(parse_examples.counts(item), counts)
            self.assertEqual(item["status"], "draft" if name == "DRDraft" else "complete")
        with bundle.Bundle(RES / "Examples/CT.medanno.zip") as reader:
            doc = reader.verify()
            obj = doc["instances"][0]
            info = parse_examples.box_info(obj["box"], reader.geometry)
            self.assertEqual(info["shape_kji"], [9, 33, 34])
            self.assertEqual(info["center_ijk"], [235.5, 156, 30])
            self.assertEqual(reader.mask(obj)[1].shape, (7, 17, 21))
            self.assertEqual(read_annotation.full_mask(reader, obj).sum(), 1623)
            self.assertIsNone(read_annotation.full_mask(reader, doc["instances"][1]))

    def test_documented_json_and_parser(self):
        with bundle.Bundle(RES / "Examples/CT.medanno.zip") as reader:
            expected = reader.verify()["instances"][0]
        for lang in ("en", "zh"):
            source = (ROOT / "docs" / lang / "format.md").read_text(encoding="utf-8")
            marker = chr(96) * 3
            self.assertEqual(json.loads(source.split(marker + "json\n")[1].split(marker)[0]), expected)
            scope = {}
            code = re.findall(marker + r"python\n(.*?)" + marker, source, re.DOTALL)
            self.assertEqual(len(code), 2)
            with contextlib.redirect_stdout(io.StringIO()):
                for snippet in code:
                    exec(snippet, scope)
                self.assertEqual(scope["validate_pair"](scope["file"], *demo.chest_data())["status"], "complete")

    def test_local_help_and_cross_language_links(self):
        pages = {}
        for path in (RES / "Help").rglob("*.html"):
            page = Links()
            page.feed(path.read_text(encoding="utf-8"))
            pages[path.resolve()] = page
        self.assertEqual(len(pages), 7)
        self.assertIn((RES / "Help" / "activity.html").resolve(), pages)
        for path, page in pages.items():
            for tag, link in page.links:
                parsed = urlparse(link)
                if parsed.scheme:
                    self.assertEqual(tag, "a")
                    self.assertEqual((parsed.scheme, parsed.netloc), ("https", "github.com"))
                    continue
                target = (path.parent / parsed.path).resolve() if parsed.path else path
                self.assertTrue(target.is_file(), str(target))
                self.assertIn(RES, target.parents)
                if parsed.fragment:
                    self.assertIn(parsed.fragment, pages[target].anchors)
            if path.name == "quickstart.html":
                self.assertTrue({a for _, _, a in demo.lessons()} <= page.anchors)
            if path.parent.name == "en":
                self.assertEqual(page.anchors, pages[path.parents[1] / "zh" / path.name].anchors)


if __name__ == "__main__":
    unittest.main()
