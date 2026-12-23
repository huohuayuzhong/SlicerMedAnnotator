"""Build the six offline help pages from docs/{en,zh}. Requires markdown-it-py.

Run from any directory. Generated pages are included in the extension so the
application never installs packages, reads online content or runs this script.
"""
import argparse
import html
from pathlib import Path
import re

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "MedAnnotator" / "Resources" / "Help"
REPO = "https://github.com/huohuayuzhong/SlicerMedAnnotator/blob/main/"
PAGES = {
    "en": {"quickstart": "Quick start", "reference": "Reference", "format": "File format"},
    "zh": {"quickstart": "快速上手", "reference": "完整功能列表", "format": "标注包解析"},
}
PARSER = MarkdownIt("commonmark", {"html": True}).enable("table")
SECTIONS = re.compile(r'^<a id="([a-z0-9-]+)"></a>\n## (.+)$', re.MULTILINE)


def render(markdown, language):
    source = markdown.replace("../../MedAnnotator/Resources/Help/" + language + "/", "")
    source = source.replace("../../MedAnnotator/Resources/Examples/", "../../Examples/")
    source = source.replace("../../MedAnnotator/Resources/Help/activity.html", "../activity.html")
    source = source.replace("](../../tools/", "](" + REPO + "tools/")
    source = source.replace("](../../MedAnnotator/MedAnnotatorLib/", "](" + REPO + "MedAnnotator/MedAnnotatorLib/")
    source = re.sub(r"\]\((quickstart|reference|format)\.md", r"](\1.html", source)
    return PARSER.render(source)


def page(language, key):
    zh = language == "zh"
    md = (ROOT / "docs" / language / (key + ".md")).read_text(encoding="utf-8")
    other = "en" if zh else "zh"
    label = "English" if zh else "简体中文"
    links = []
    for name, title in PAGES[language].items():
        active = ' aria-current="page"' if name == key else ""
        links.append(f'<a href="{name}.html"{active}>{title}</a>')
    chunks = SECTIONS.split(md)
    if len(chunks) < 4:
        raise ValueError(key)
    toc, sections = [], []
    for index in range(1, len(chunks), 3):
        anchor, title, content = chunks[index:index + 3]
        title = html.escape(title)
        toc.append(f'<a href="#{anchor}">{title}</a>')
        body = render(content, language)
        sections.append(f'<section id="{anchor}"><h2>{title}</h2>\n{body}</section>')
    sub = "筛选本页章节" if zh else "Filter sections"
    return f"""<!DOCTYPE html>
<html lang="{'zh-CN' if zh else 'en'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self' file:; img-src 'self' file:; script-src 'self' file:; base-uri 'none'; form-action 'none'">
<title>{PAGES[language][key]} · MedAnnotator</title>
<link rel="stylesheet" href="../guide.css">
<script src="../guide.js" defer></script>
</head>
<body id="top">
<header><div><a class="brand" href="quickstart.html"><img src="../../Icons/MedAnnotator.png" width="32" height="32" alt=""> MedAnnotator</a>
<nav>{' '.join(links)}</nav>
<a id="language" href="../{other}/{key}.html" lang="{other}">{label}</a></div></header>
<div class="layout"><aside>
<div class="tools" hidden><input type="search" id="filter" placeholder="{sub}" aria-label="{sub}">
<button type="button" id="print">{'打印' if zh else 'Print'}</button></div>
<nav id="contents">{''.join(toc)}</nav>
<p id="empty" hidden role="status">{'没有匹配的章节' if zh else 'No matching sections'}</p>
</aside>
<main>{render(chunks[0], language)}{''.join(sections)}
<footer><a href="#top">{'回到页首' if zh else 'Back to top'}</a><span>huangyechong@sensecare.com</span></footer>
</main></div></body></html>
"""


def build(check=False):
    for lang, names in PAGES.items():
        for key in names:
            result = page(lang, key)
            p = OUT / lang / (key + ".html")
            if check:
                if not p.is_file() or p.read_text(encoding="utf-8") != result:
                    raise SystemExit(f"Regenerate {p.name} ({lang}) with tools/build_docs.py")
            else:
                p.parent.mkdir(exist_ok=True, parents=True)
                with p.open("w", encoding="utf-8", newline="\n") as stream:
                    stream.write(result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--check", action="store_true", help="Fail if generated pages differ")
    build(cli.parse_args().check)
