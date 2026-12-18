"""Assemble the paginated HTML page for one part of a converted book."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path


WEB = Path(__file__).resolve().parent.parent / "web"
DEFAULT_STYLE = {"theme": "classic", "css": "", "font": "", "dark": False}

# characters that can't be part of a font family name in CSS (keeps the name inside its quotes)
FONT_NAME_JUNK = re.compile(r'["\\<>;{}\n]')


def load_json(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def themes() -> list[dict]:
    return load_json(WEB / "themes" / "themes.json", [])


def style_file(book_dir: Path, translated: bool = False, draft: bool = False) -> Path:
    """style.json for the original, style.tr.json for the translation: each edition has its own."""
    return book_dir / f"style{'.tr' if translated else ''}{'.draft' if draft else ''}.json"


def book_style(book_dir: Path, draft: bool = False, translated: bool = False) -> dict:
    """An edition's saved style; with draft, its unsaved preview style if there is one."""
    st = draft and load_json(style_file(book_dir, translated, draft=True))
    if not st:
        st = load_json(style_file(book_dir, translated)) or {}
        if translated and not st:
            # never styled on its own yet: it looks like the original (whose tr_font was its font)
            st = load_json(style_file(book_dir)) or {}
            st = st | {"font": st.get("tr_font", "")}
    st.pop("tr_font", None)
    return DEFAULT_STYLE | st


def is_lineart(path: Path) -> bool:
    """A diagram or icon (mostly white paper, few mid-tones) rather than a photo: on a dark page it can
    be inverted, a photo can't."""
    from PIL import Image
    try:
        im = Image.open(path)
        if im.width <= 48 and im.height <= 48:  # inline icons (callout numbers, symbols)
            return True
        if im.mode == "RGBA" or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBa")  # premultiplied, as MuPDF kept it
        elif im.mode != "RGB":
            im = im.convert("RGB")  # grayscale/CMYK (drops alpha)
        while im.width * im.height > 40_000:
            im = im.reduce(2)
        s = im.tobytes()
    except Exception:
        return False
    a = im.mode == "RGBa"
    n = 4 if a else 3
    white = mid = 0
    total = len(s) // n
    for i in range(0, len(s), n):
        if a and s[i + 3] < 128:  # transparent counts as paper
            white += 1
            continue
        hi, lo = max(s[i:i + 3]), min(s[i:i + 3])
        if lo > 230:
            white += 1
        elif 40 < hi < 215 and hi - lo < 60:
            mid += 1
    return white >= 0.45 * total and mid < 0.35 * total


def mark_lineart(book_dir: Path, body: str) -> str:
    """Add class="lineart" to the book's diagram images (cached per book in img/.lineart.json)."""
    cache_file = book_dir / "img" / ".lineart.json"
    cache = load_json(cache_file, {})
    changed = False

    def sub(m: re.Match) -> str:
        nonlocal changed
        name = m.group(2)
        if name not in cache:
            cache[name] = is_lineart(book_dir / "img" / name)
            changed = True
        return f'<img class="lineart" {m.group(1)}' if cache[name] else m.group(0)

    out = re.sub(r'<img (?![^>]*class=)([^>]*src="img/([^"/]+)")', sub, body)
    if changed:
        cache_file.write_text(json.dumps(cache), encoding="utf-8")
    return out


def opener_html(part: dict) -> str:
    oid = f' id="{part["opener_id"]}"' if part.get("opener_id") else ""
    title = html.escape(part["title"])
    if part["kind"] == "chapter":
        return (f'<header class="opener"{oid}><div class="rule"></div>'
                f'<div class="op-num">{part["num"]:02d}</div><div class="rule"></div>'
                f'<h1 class="op-title">{title}</h1><div class="rule"></div></header>\n')
    if part["kind"] in ("front", "cover"):
        return ""
    return f'<header class="plain-opener"{oid}><h1>{title}</h1></header>\n'


def toc_html(book: dict, layout: dict) -> str:
    rows = []
    for part in book["parts"]:
        if part["kind"] in ("cover", "front", "toc"):
            continue
        info = layout.get("parts", {}).get(part["key"], {})
        n = f'{part["num"]:02d}.' if part["kind"] == "chapter" else ""
        rows.append(f'<div class="toc-ch"><span class="n">{n}</span><span class="t">{html.escape(part["title"])}</span>'
                    f'<span class="pg">{info.get("label", "")}</span></div>')
        for h in part.get("headings", []):
            pg = layout.get("anchors", {}).get(h["id"], {}).get("label", "")
            num = h["num"] or ""
            rows.append(f'<div class="toc-row l{h["level"]}"><span class="n">{num}</span>'
                        f'<span class="t">{html.escape(h["text"])}</span><span class="pg">{pg}</span></div>')
    return "\n".join(rows)


def layout_file(book_dir: Path, translated: bool = False, building: bool = False) -> Path:
    """layout.json, or layout.tr.json for the translation; .next while a build is in progress."""
    return book_dir / f"layout{'.tr' if translated else ''}{'.next' if building else ''}.json"


def part_page(book_dir: Path, key: str, start: int | None = None, style: str | None = None,
              building: bool = False, draft: bool = False, translated: bool = False) -> str:
    from . import translation
    book = load_json(book_dir / "book.json")
    if translated:
        book = translation.translated_book(book_dir, book)
    # while a layout is being built, page numbers come from the build in progress
    final = load_json(layout_file(book_dir, translated), {})
    layout = (load_json(layout_file(book_dir, translated, building=True)) if building else None) or final
    part = next(p for p in book["parts"] if p["key"] == key)
    info = layout.get("parts", {}).get(key, {})
    start = start if start is not None else info.get("start", 1)
    style = style or info.get("style", "arabic")

    if part["kind"] == "cover":
        body = f'<img class="cover" src="{part["cover"]}" alt="cover"/>' if part.get("cover") else ""
    elif part["kind"] == "toc":
        body = toc_html(book, layout)
    else:
        src = translation.part_html(book_dir, key) if translated else book_dir / "parts" / f"{key}.html"
        body = src.read_text(encoding="utf-8")

    book_title = book["title"]
    if part["kind"] == "chapter":
        right = f'<b>{part["num"]:02d}.</b> {html.escape(part["title"])}'
        left = book_title
    else:
        right = html.escape(part["title"])
        left = part["title"]
    cfg = {
        "key": key, "kind": part["kind"], "start": start, "style": style,
        "heads": part["kind"] not in ("cover", "front"),
        "opener": part["kind"] not in ("cover", "front"),
        "leftHead": left, "rightHeadHtml": right,
    }
    if part["kind"] == "index":
        cfg["anchors"] = {k: v["label"] for k, v in layout.get("anchors", {}).items()}
    extra_css = ""
    if part["kind"] == "cover":
        extra_css = ("@page { margin: 0 } @page :left { margin: 0 } @page :right { margin: 0 } .kind-cover img.cover "
                     "{ width: var(--pagedjs-width); height: var(--pagedjs-height); object-fit: cover; }")
    look = book_style(book_dir, draft, translated)
    font = FONT_NAME_JUNK.sub("", look.get("font") or "").strip()
    if font:  # an installed family (fonts.py), with the theme's fonts for what it lacks
        extra_css += f' body {{ font-family: "{font}", var(--serif); }}'

    theme_link = ""
    if look["theme"] != "classic" and any(t["id"] == look["theme"] for t in themes()):
        theme_link = f'<link rel="stylesheet" href="/static/themes/{look["theme"]}.css">'
    dark = bool(look.get("dark"))
    if dark:
        theme_link += '\n<link rel="stylesheet" href="/static/dark.css">'
        body = mark_lineart(book_dir, body)
    user_css = look["css"].replace("</", "<\\/")  # keep the user's CSS inside its <style> element

    return f"""<!doctype html>
<html lang="{html.escape(book.get('lang') or 'en')}"{' class="dark"' if dark else ''}><head><meta charset="utf-8">
<title>{html.escape(part['title'])}</title>
<base href="/books/{book_dir.name}/">
<link rel="stylesheet" href="/static/book.css">
<link rel="stylesheet" href="/static/fonts-kr.css">
{theme_link}
<link rel="stylesheet" href="/static/viewer.css?v={int((WEB / "viewer.css").stat().st_mtime)}" media="screen" data-pagedjs-ignore>
<style>{extra_css}</style>
<style>{user_css}</style>
<script>window.PagedConfig = {{ auto: false }}; window.PART = {json.dumps(cfg, ensure_ascii=False)};</script>
<script src="/static/vendor/paged.polyfill.js"></script>
</head><body class="kind-{part['kind']}">
{opener_html(part)}<div class="content">
{body}
</div>
<script src="/static/render.js"></script>
</body></html>"""


def view_page(book_dir: Path, key: str, translated: bool = False) -> str | None:
    """The part as Chrome typeset it: its PDF drawn by PDF.js (pdfview.js), so the reader shows exactly
    what is downloaded. None while the part has no PDF from the current build format."""
    pdf_dir = book_dir / ("pdf.tr" if translated else "pdf")
    pdf, meta_file = pdf_dir / f"{key}.pdf", pdf_dir / f"{key}.json"
    meta = load_json(meta_file)
    if not meta or not pdf.exists():
        return None
    cfg = {"key": key, "pdf": f"/books/{book_dir.name}/part/{key}.pdf?translated={int(translated)}&m={int(pdf.stat().st_mtime)}",
           **meta}
    v = lambda name: int((WEB / name).stat().st_mtime)
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<title>{html.escape(key)}</title>
<link rel="stylesheet" href="/static/viewer.css?v={v("viewer.css")}">
<link rel="stylesheet" href="/static/pdfview.css?v={v("pdfview.css")}">
<script>window.VIEW = {json.dumps(cfg, ensure_ascii=False)};</script>
</head><body><div class="pagedjs_pages"></div>
<script type="module" src="/static/pdfview.js?v={v("pdfview.js")}"></script>
</body></html>"""
