"""Paginate every part in headless Chromium and assemble the final PDF.

Parts are rendered one at a time (Paged.js on a whole book is too slow), each
starting on a right-hand page. Page numbers run in two sequences: roman for the
front matter, arabic from chapter 1. The table of contents and the index are
rendered last, once every heading's page is known.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pymupdf
from playwright.sync_api import sync_playwright

from . import translation
from .render import layout_file, load_json

ROMAN_KINDS = ("front", "preface", "toc")
# bump when a change to the CSS or the build changes the PDFs: books built earlier are typeset again
# at startup, so the PDF (what the reader shows and what is downloaded) follows the app
LAYOUT_VERSION = 2


def roman(n: int) -> str:
    out = ""
    for v, r in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
                 (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out += r
            n -= v
    return out


def fmt(n: int, style: str) -> str:
    return roman(n) if style == "roman" else str(n)


def installed_chromium() -> str | None:
    """A Chromium-based browser already on this machine (Chrome, Edge, Brave, ...), so none has to be bundled."""
    if os.environ.get("REBIND_BROWSER"):
        return os.environ["REBIND_BROWSER"]
    if sys.platform == "darwin":
        names = ["Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium", "Vivaldi"]
        roots = [Path("/Applications"), Path.home() / "Applications"]
        candidates = [r / f"{n}.app" / "Contents" / "MacOS" / n for n in names for r in roots]
    elif os.name == "nt":
        rels = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        roots = [os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")]
        candidates = [Path(r) / rel for rel in rels for r in roots if r]
    else:
        candidates = []
    return next((str(p) for p in candidates if p.exists()), None)


def launch_browser(pw):
    exe = installed_chromium()
    try:
        # no executable found: fall back to Playwright's own download (development setups)
        return pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()
    except Exception as e:
        raise RuntimeError("PDF를 만들려면 Chrome이나 Edge 같은 Chromium 계열 브라우저가 필요합니다") from e


def build(book_dir: Path, base_url: str, progress=lambda pct, msg: None, translated: bool = False) -> Path:
    """Typeset the book, or with translated=True its translation (layout.tr.json, book.tr.pdf)."""
    book = load_json(book_dir / "book.json")
    if translated:
        book = translation.translated_book(book_dir, book)
    parts = book["parts"]
    pdf_dir = book_dir / ("pdf.tr" if translated else "pdf")
    pdf_dir.mkdir(exist_ok=True)
    layout = {"parts": {}, "anchors": {}, "v": LAYOUT_VERSION}

    # the previous layout and PDF stay in place (and readable) until the new ones are complete
    def save():
        layout_file(book_dir, translated, building=True).write_text(json.dumps(layout, ensure_ascii=False), encoding="utf-8")

    # render order: TOC last (it needs every page number), index after all text parts
    order = [p for p in parts if p["kind"] != "toc"] + [p for p in parts if p["kind"] == "toc"]
    nxt = {"roman": 1, "arabic": 1}
    toc_after_preface = 1
    links: dict[str, list] = {}

    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for k, part in enumerate(order):
            key, kind = part["key"], part["kind"]
            progress(k / len(order), f"페이지 조판 중: {part['title']}")
            style = "roman" if kind in ROMAN_KINDS else "arabic"
            if kind == "cover":
                start, style = 0, "none"
            elif kind == "toc":
                start = toc_after_preface
            else:
                start = nxt[style]
            layout["parts"][key] = {"start": start, "style": style}
            save()
            errors.clear()
            resp = page.goto(f"{base_url}/books/{book_dir.name}/render/{key}?start={start}&style={style}&build=1"
                             + ("&translated=1" if translated else ""))
            if not resp or not resp.ok:
                raise RuntimeError(f"{key}: 렌더 페이지를 열 수 없습니다 (HTTP {resp.status if resp else '?'})")
            try:
                page.wait_for_function("window.__layout !== undefined || window.__layoutError !== undefined", timeout=300_000)
            except Exception:
                raise RuntimeError(f"{key}: 조판이 끝나지 않았습니다 {errors[:3]}")
            data = page.evaluate("window.__layout")
            if data is None:
                raise RuntimeError(f"{key}: 조판 오류 — {page.evaluate('window.__layoutError')}")
            page.pdf(path=str(pdf_dir / f"{key}.pdf"), prefer_css_page_size=True, print_background=True)
            n = data["pages"]
            # what the PDF view needs besides the PDF: link boxes and anchor positions (pdfview.js)
            anchors = {a: [idx, round(data["anchorY"].get(a, 0), 1)] for a, idx in data["anchors"].items()}
            (pdf_dir / f"{key}.json").write_text(json.dumps(
                {"start": start, "style": style, "anchors": anchors, "links": data["viewLinks"]},
                ensure_ascii=False), encoding="utf-8")
            layout["parts"][key] |= {"pages": n, "label": fmt(start, style) if kind != "cover" else ""}
            for aid, idx in data["anchors"].items():
                layout["anchors"][aid] = {"part": key, "page": idx, "label": fmt(start + idx, style)}
            links[key] = data["links"]
            if kind != "cover":
                end = start + n - 1
                nxt[style] = end + 1 if (end + 1) % 2 == 1 else end + 2  # parts start on odd (right) pages
                if kind in ("front", "preface"):
                    toc_after_preface = nxt["roman"]
            save()
        browser.close()

    progress(0.97, "PDF 합치는 중")
    out = assemble(book, layout, pdf_dir, links, book_dir / ("book.tr.pdf" if translated else "book.pdf"))
    os.replace(layout_file(book_dir, translated, building=True), layout_file(book_dir, translated))
    progress(1.0, "완료")
    return out


def assemble(book: dict, layout: dict, pdf_dir: Path, links: dict, path: Path) -> Path:
    out = pymupdf.open()
    phys_start: dict[str, int] = {}
    reading = [p for p in book["parts"]]
    for part in reading:
        key = part["key"]
        src = pdf_dir / f"{key}.pdf"
        if not src.exists():
            continue
        if part["kind"] != "cover" and out.page_count % 2 == 1:
            w, h = out[-1].rect.width, out[-1].rect.height
            out.new_page(width=w, height=h)
        base = phys_start[key] = out.page_count
        with pymupdf.open(src) as d:
            out.insert_pdf(d)
            # same-part links (citations, figure/section refs): Chromium writes them as named
            # destinations, which insert_pdf drops; PyMuPDF resolves them, so re-add as plain GOTO links
            for i, pg in enumerate(d):
                for ln in pg.get_links():
                    if ln["kind"] == pymupdf.LINK_NAMED and ln.get("page", -1) >= 0:
                        # the resolved target point is in PDF space (y from the bottom)
                        to = pymupdf.Point(ln["to"].x, d[ln["page"]].rect.height - ln["to"].y)
                        out[base + i].insert_link({"kind": pymupdf.LINK_GOTO, "from": ln["from"],
                                                   "page": base + ln["page"], "to": to})

    # cross-part links
    for key, items in links.items():
        if key not in phys_start:
            continue
        for ln in items:
            a = layout["anchors"].get(ln["target"])
            if not a or a["part"] not in phys_start:
                continue
            pno = phys_start[key] + ln["page"]
            out[pno].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(ln["rect"]),
                                  "page": phys_start[a["part"]] + a["page"], "to": pymupdf.Point(0, 0)})

    toc = []
    for part in reading:
        key = part["key"]
        if key not in phys_start or part["kind"] == "cover":
            continue
        title = f'{part["num"]}. {part["title"]}' if part["kind"] == "chapter" else part["title"]
        toc.append([1, title, phys_start[key] + 1])
        for h in part.get("headings", []):
            a = layout["anchors"].get(h["id"])
            if a:
                t = f'{h["num"]} {h["text"]}' if h.get("num") else h["text"]
                toc.append([min(h["level"], toc[-1][0] + 1), t, phys_start[key] + a["page"] + 1])
    out.set_toc(toc)
    out.set_metadata({"title": book["title"], "author": book.get("author", ""), "creator": "rebind"})
    tmp = path.with_suffix(".next.pdf")
    out.save(tmp, garbage=3, deflate=True)
    os.replace(tmp, path)
    return path
