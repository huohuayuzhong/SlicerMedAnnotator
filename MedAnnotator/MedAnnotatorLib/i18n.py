"""Module-local UI translation. Values entered by annotators never go through tr()."""
import json
from functools import lru_cache
from pathlib import Path

from .zh_CN import STRINGS

_language = "en"


def language():
    return _language


def configure(preference="", system_locale="en"):
    """Use the module preference, falling back to the OS language, independent of Slicer."""
    global _language
    _language = preference if preference in ("en", "zh") else (
        "zh" if str(system_locale).lower().startswith("zh") else "en")
    return _language


def tr(message, *args):
    text = STRINGS.get(message, message) if _language == "zh" else message
    return text.format(*args) if args else text


def _translated(value):
    if isinstance(value, list):
        return [_translated(x) for x in value]
    if isinstance(value, dict):
        return {k: STRINGS.get(v, v) if k in ("name", "unit") else _translated(v)
                for k, v in value.items()}
    return value


@lru_cache(maxsize=1)
def _builtins():
    """Cache the seven label sets. The data layer can also run without GUI resources."""
    result = {}
    templates = Path(__file__).resolve().parents[1] / "Resources" / "Templates"
    for path in sorted(templates.glob("*.json")):
        original = json.loads(path.read_text(encoding="utf-8-sig"))
        result[original["id"]] = (original, _translated(original))
    return result


def template_view(template):
    """Return a read-only display view. Only exact copies of shipped templates qualify.

    A custom template may reuse a built-in ID and still have a different vocabulary.
    Never translate free text, mutate a session or write this view into a case.
    """
    if _language == "zh":
        pair = _builtins().get(template["id"])
        if pair and template == pair[0]:
            return pair[1]
    return template
