"""PDF → structured book, for any text-based PDF.

Unlike extract.py (tuned to calibre-generated O'Reilly PDFs), everything here is
derived from the document itself: body size is the most common font size,
heading levels are the larger/bold styles ranked by size, running heads are
lines repeated at the top or bottom of many pages, code is monospace text,
tables come from ruling lines, figures from images and clusters of drawings.
Scanned books with an OCR text layer are read through ocr.py.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from pdfplumber.table import TableFinder, TableSettings

from . import ocr, pdftext
from .errors import MessageError
from . import extract
from .extract import TERMINAL, Blk, Emitter, Line, Run, collect_headings, new_id, plain, push, restyle, trim

MONO = re.compile(r"mono|courier|consol|menlo|code|inconsolata|typewriter|cmtt|nimbusmon|sfmono|mn-|fixed", re.I)
BOLD = re.compile(r"bold|black|heavy|semibold|demi", re.I)
ITALIC = re.compile(r"italic|oblique", re.I)
BULLET = re.compile(r"^\s*([•◦▪▫‣●○■□►▸–\-*·])\s+")
ORDERED = re.compile(r"^\s*(\(?\d{1,3}[.)]|\(?[a-z][.)]|\(?[ivx]{1,4}[.)])\s+")
CAPTION = re.compile(r"^(Figure|Fig\.|Table|Tab\.|Listing|Example|그림|표|도표)\s*[\dA-Z]+(?:[.\-]\d+)*\s*[.:]?", re.I)
NUMBERED_HEAD = re.compile(r"^(\d+(\.\d+)*\.?|[A-Z]\.|[IVX]+\.)\s+\S")
FOOTNOTE_MARK = re.compile(r"^\s*(\d{1,3}|[*†‡§¶])\s*")
TOC_LINE = re.compile(r"(\.\s?){4,}\s*[\dxivlc]+\s*$", re.I)
WORDY = re.compile(r"[가-힣]{2}|[A-Za-z]{3}")
CHAPTER_PREFIX = re.compile(r"^(chapter|chap\.|part|제)\s*\d+\s*(장|부)?\s*[.:—–-]?\s*", re.I)

KIND_BY_TITLE = [
    (re.compile(r"^(index|찾아보기|색인)$", re.I), "index"),
    (re.compile(r"^(table of )?contents$|^목차$|^차례$", re.I), "toc"),
    (re.compile(r"^(preface|foreword|introduction|prologue|acknowledg|dedicat|licen[cs]e|copyright|contributors|credits|"
                r"서문|머리말|들어가며|추천사|헌사)", re.I), "preface"),
    (re.compile(r"^(appendix|glossary|bibliography|references|notes|afterword|epilogue|about the|colophon|"
                r"부록|용어|참고\s*문헌|후기|맺음말)", re.I), "back"),
]


def norm(s: str) -> str:
    """Letters and digits only, for comparing titles (extract.norm keeps ASCII only, so all Korean
    titles would compare equal)."""
    return re.sub(r"[\W_]+", "", s.lower())


# ---------------------------------------------------------------- detection

def detect(pdf_path) -> str:
    """'oreilly' for calibre-made O'Reilly PDFs (handled by extract.py), else 'generic'."""
    doc = pdftext.Document(pdf_path)
    meta = " ".join((doc.metadata or {}).get(k) or "" for k in ("producer", "creator"))
    if "calibre" not in meta.lower():
        return "generic"
    fonts = Counter()
    for pno in range(min(doc.page_count, 40)):
        for b in doc.blocks(pno):
            for ln in b.get("lines", []):
                for s in ln["spans"]:
                    fonts[(s["font"], round(s["size"], 1))] += len(s["text"])
    top = fonts.most_common(1)
    return "oreilly" if top and top[0][0] == ("Tahoma", 15.0) else "generic"


# ---------------------------------------------------------------- survey

def style_key(size: float, bold: bool) -> tuple:
    return (round(size * 2) / 2, bool(bold))


def zone_key(text: str) -> str:
    return re.sub(r"\d+|[ivxlc]+$", "#", text.strip().lower())


@dataclass
class Survey:
    body: float = 10.0
    repeated: set = field(default_factory=set)  # running heads/feet (digits normalized)
    bands: set = field(default_factory=set)  # y buckets (2pt) of running heads/feet outside the body area
    words: set = field(default_factory=set)  # vocabulary, to tell line-break hyphens from real ones
    page_h: float = 792.0
    page_w: float = 612.0
    scan: ocr.Scan | None = None  # a scanned book: sizes and weights come from the scan


def survey(doc: pdftext.Document) -> Survey:
    sizes, zones, bands = Counter(), Counter(), Counter()
    sample = range(0, doc.page_count, max(1, doc.page_count // 300))  # long books: every Nth page is enough
    lines_by_page = []
    for pno in sample:
        H = doc[pno].get_height()
        seen, lines = set(), []
        for b in doc.blocks(pno, keep=True):
            for ln in b.get("lines", []):
                text = "".join(s["text"] for s in ln["spans"]).strip()
                if not text:
                    continue
                size = max(s["size"] for s in ln["spans"])
                for s in ln["spans"]:
                    sizes[round(s["size"] * 2) / 2] += len(s["text"].strip())
                y0, y1 = ln["bbox"][1], ln["bbox"][3]
                lines.append((y0, y1, size))
                if y1 < H * 0.12 or y0 > H * 0.88:
                    seen.add(zone_key(text))
        zones.update(seen)
        lines_by_page.append((H, lines))
    n = len(sample)
    body = sizes.most_common(1)[0][0] if sizes else 10.0
    # running heads/feet sit at a fixed height, set off from the text by a gap wider than the leading
    for H, ls in lines_by_page:
        ls.sort()
        for k, (y0, y1, _) in enumerate(ls):
            below = ls[k + 1][0] - y1 if k + 1 < len(ls) else 1e9
            above = y0 - ls[k - 1][1] if k else 1e9
            if (y1 < H * 0.12 and below > body * 1.3) or (y0 > H * 0.88 and above > body * 1.3):
                bands[int(y0 // 2)] += 1
    st = Survey(body=body, page_h=doc[0].get_height(), page_w=doc[0].get_width())
    st.repeated = {k for k, c in zones.items() if n >= 4 and c >= max(3, n * 0.2)}
    st.bands = {b for b, c in bands.items() if n >= 4 and c >= n * 0.25}
    return st


def ensure_text(doc: pdftext.Document) -> bool:
    """Whether the book is a scan with an OCR text layer (an error if it has no text at all)."""
    n = min(doc.page_count, 12)
    chars = sum(len(doc.text(i).strip()) for i in range(n))
    if chars < 40 * n:
        raise MessageError("스캔 PDF는 지원하지 않습니다 (글자 정보가 없는 PDF)")
    # an OCR'd scan has text, but only as an invisible layer over each page's image
    sample = range(0, doc.page_count, max(1, doc.page_count // 40))
    return sum(pdftext.scanned(doc[i], doc.objects(i)) for i in sample) >= len(sample) / 2


# ---------------------------------------------------------------- page reading

def span_runs(spans: list[dict], link_at) -> tuple[list[Run], list[float]]:
    sizes = Counter()
    for s in spans:
        sizes[round(s["size"], 1)] += len(s["text"].strip())
    main = sizes.most_common(1)[0][0] if sizes else 10
    base = max((s["origin"][1] for s in spans if s["size"] >= main * 0.9), default=0)
    runs: list[Run] = []
    prev_x1 = None
    for s in spans:
        text = s["text"]
        if not text:
            continue
        # words placed apart without a space character (common in TeX and InDesign output)
        if prev_x1 is not None and s["bbox"][0] - prev_x1 > s["size"] * 0.2 and runs \
                and not runs[-1].text.endswith(" ") and not text.startswith(" "):
            push(runs, Run(" ", i=runs[-1].i))
        prev_x1 = s["bbox"][2]
        font, flags = s["font"], s["flags"]
        va = None
        if s["size"] < main * 0.92 and text.strip():
            va = "sup" if s["origin"][1] < base - main * 0.15 else "sub" if s["origin"][1] > base + 1 else None
        bb = s["bbox"]
        color = s["color"] if s["color"] not in (0, 0x231F20) else 0
        push(runs, Run(text, i=bool(flags & 2) or bool(ITALIC.search(font)), b=bool(flags & 16) or bool(BOLD.search(font)),
                       code=bool(flags & 8) or bool(MONO.search(font)), va=va,
                       link=link_at((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2), color=color))
    return runs, [s["bbox"][0] for s in spans]


def block_attrs(blk: Blk, spans: list[dict]):
    sizes, nb, nc, nall = Counter(), 0, 0, 0
    for s in spans:
        k = len(s["text"].strip())
        if not k:
            continue
        sizes[round(s["size"] * 2) / 2] += k
        nall += k
        nb += k * (bool(s["flags"] & 16) or bool(BOLD.search(s["font"])))
        nc += k * (bool(s["flags"] & 8) or bool(MONO.search(s["font"])))
    blk.size = sizes.most_common(1)[0][0] if sizes else 0
    blk.bold = nall > 0 and nb >= nall * 0.9
    blk.code = nall > 0 and nc >= nall * 0.85


def rule_grids(drawings: list[dict]) -> dict:
    """Table lines for pdfplumber where a table is drawn only as horizontal rules cut at the column
    edges (Chrome and calibre draw them so): a run of rules cut at the same x positions spans a grid."""
    rows = defaultdict(list)
    for d in drawings:
        r = d["rect"]
        if d["fill"] and r.height <= 2.2 and r.width > 15:
            rows[round(r.y0)].append((r.x0, r.x1))
    by_cols = defaultdict(list)
    for y, segs in rows.items():
        segs = sorted(set(segs))  # a rule can be drawn twice
        if len(segs) >= 2 and all(abs(a[1] - b[0]) < 0.5 for a, b in zip(segs, segs[1:])):
            by_cols[tuple(round(x * 2) / 2 for x in [s[0] for s in segs] + [segs[-1][1]])].append(y)
    vs, hs = [], []
    for xs, ys in by_cols.items():
        ys.sort()
        runs = [[ys[0]]]
        for y in ys[1:]:
            if y - runs[-1][-1] < 100:
                runs[-1].append(y)
            else:
                runs.append([y])
        for run in runs:
            if len(run) < 3:
                continue
            top, bottom = run[0], run[-1]
            vs += [{"x0": x, "x1": x, "top": top, "bottom": bottom, "height": bottom - top, "width": 0,
                    "orientation": "v", "object_type": "line"} for x in xs]
            hs += [{"x0": xs[0], "x1": xs[-1], "top": y, "bottom": y, "width": xs[-1] - xs[0], "height": 0,
                    "orientation": "h", "object_type": "line"} for y in run]
    return {"explicit_vertical_lines": vs, "explicit_horizontal_lines": hs}


def has_edges(drawings: list[dict]) -> bool:
    """Whether the lines could make a 2x2 grid: pdfplumber needs vertical edges (3pt or longer) at three
    x positions and horizontal ones at three y positions (others are skipped)."""
    xs, ys = set(), set()
    for d in drawings:
        for it in d["items"]:
            if it[0] == "re":
                r = it[1]
                if r.height >= 3:
                    xs.update((r.x0, r.x1))
                if r.width >= 3:
                    ys.update((r.y0, r.y1))
            elif it[0] == "l":
                (x0, y0), (x1, y1) = it[1], it[2]
                if y0 == y1:
                    if abs(x1 - x0) >= 3:
                        ys.add(y0)
                elif abs(y1 - y0) >= 3:
                    xs.update((x0, x1))
    return len(xs) >= 3 and len(ys) >= 3


class _TablePage:
    """What pdfplumber's table finder reads of a page, from what pdfium has already read: reading
    the page again with pdfminer took most of the extraction time on pages with tables."""

    def __init__(self, doc: pdftext.Document, pno: int):
        page = doc[pno]
        self.bbox = (0, 0, page.get_width(), page.get_height())
        self.edges = pdftext.path_edges(page, doc.objects(pno))
        self.chars = []
        for b in doc.blocks(pno, keep=True):
            for ln in b.get("lines", ()):
                for sp in ln["spans"]:
                    # pdfminer's character box: from the font's descent below the baseline, one size high
                    bottom = sp["origin"][1] - sp["descender"] * sp["size"]
                    for ch in sp["chars"]:
                        if not ch["synthetic"]:
                            self.chars.append({"text": ch["c"], "x0": ch["bbox"][0], "x1": ch["bbox"][2],
                                               "top": bottom - sp["size"], "bottom": bottom, "doctop": bottom - sp["size"],
                                               "height": sp["size"], "size": sp["size"],
                                               "upright": tuple(ln["dir"]) == (1, 0)})


def find_tables(doc: pdftext.Document, pno: int, grids: dict) -> list[tuple[tuple, list]]:
    """pdfplumber's tables of 2 rows and 2 columns or more: (bbox, cell texts)."""
    page = _TablePage(doc, pno)
    found = TableFinder(page, TableSettings.resolve(grids)).tables
    return [(t.bbox, t.extract()) for t in found if len(t.rows) >= 2 and len(t.columns) >= 2]


def drawn_bullets(drawings: list[dict]) -> list[tuple[pdftext.Rect, str]]:
    """List markers drawn as shapes rather than set as characters (Chrome draws disc, circle and
    square markers so): small round or square paths, as the bullet character each stands for."""
    out = []
    for d in drawings:
        r, kinds = d["rect"], {it[0] for it in d["items"]}
        if r is None or not (1.5 <= r.width <= 6 and abs(r.width - r.height) < 0.5):
            continue
        if kinds == {"c"}:
            out.append((r, "•" if d["fill"] else "◦"))
        elif kinds == {"re"} and d["fill"]:
            out.append((r, "▪"))
    return out


def clusters(rects: list[pdftext.Rect], pad: float = 6) -> list[tuple[pdftext.Rect, int, bool]]:
    """Group nearby drawing boxes: (bbox, number of items, any curves)."""
    groups: list[list] = []
    for r, curvy in rects:
        g = [pdftext.Rect(r), 1, curvy]
        merged = True
        while merged:
            merged = False
            for other in groups:
                if (g[0] + (-pad, -pad, pad, pad)).intersects(other[0]):
                    groups.remove(other)
                    g = [g[0] | other[0], g[1] + other[1], g[2] or other[2]]
                    merged = True
                    break
        groups.append(g)
    return [tuple(g) for g in groups]


def read_page(doc: pdftext.Document, pno: int, st: Survey, img_dir: Path) -> list[Blk]:
    page = doc[pno]
    W, H = page.get_width(), page.get_height()
    page_rect = pdftext.Rect(0, 0, W, H)

    links = []
    for ln in pdftext.links(doc, page):
        if ln["kind"] == "uri":
            links.append((ln["from"], ("uri", ln["uri"])))
        elif ln["kind"] == "goto" and ln["page"] >= 0:
            links.append((ln["from"], ("goto", ln["page"], ln["y"])))
    link_at = pdftext.link_index(links)

    blocks: list[Blk] = []
    figures: list[pdftext.Rect] = []

    def figure(rect: pdftext.Rect):
        rect = rect & page_rect
        if rect.is_empty or any((rect & f).get_area() > 0.5 * rect.get_area() for f in figures):
            return
        figures.append(rect)
        name = f"p{pno:04d}_{len(figures)}.png"
        pdftext.render_clip(page, rect, 150, img_dir / name)
        blocks.append(Blk(pno, rect.x0, rect.y0, rect.x1, rect.y1, kind="image",
                          data={"src": f"img/{name}", "w": rect.width}))

    # tables (only pages with enough ruling lines to be worth the search)
    drawings = pdftext.drawings(page, doc.objects(pno))
    tables = []
    grids = rule_grids(drawings)
    if sum(1 for d in drawings for it in d["items"] if it[0] in ("l", "re")) >= 6 \
            and (grids["explicit_vertical_lines"] or has_edges(drawings)):
        try:
            tables = find_tables(doc, pno, grids)
        except Exception:  # the table finder can choke on odd vector content; the text still flows
            tables = []
    table_rects = [pdftext.Rect(bbox) for bbox, _ in tables]

    text = {"blocks": doc.blocks(pno)}
    if st.scan:
        img, paper = ocr.page_image(page)
        found = ocr.restyle(text["blocks"], img, paper, st.scan)
        cover = pno == 0 and sum(len(s["text"]) for b in found for l in b["lines"] for s in l["spans"]) < 200
        for r in [page_rect] if cover else ocr.figures(img, paper, found, st.scan):
            figure(r)
        text["blocks"] = ocr.drop_inside(found, figures)
    # raster images (a scan's are all in the page picture)
    for b in text["blocks"]:
        if b["type"] == 1:
            r = pdftext.Rect(b["bbox"])
            if r.width >= 30 and r.height >= 30:
                figure(r)
    # vector figures: clusters of drawings that are not table rules, text backgrounds or page decoration
    shapes = []
    for d in drawings:
        r = d["rect"]
        if r.width < 3 and r.height < 3 or any(r.intersects(t) for t in table_rects):
            continue
        shapes.append((r, any(it[0] == "c" for it in d["items"])))
    for r, n, curvy in clusters(shapes):
        if r.width < 40 or r.height < 30 or r.width > W * 0.95 and r.height > H * 0.9:
            continue
        inside = [b for b in text["blocks"] if b["type"] == 0 and (pdftext.Rect(b["bbox"]) & r).get_area() > 0]
        # running text (several long lines) means a box or rule around text, not a diagram
        long_lines = sum(1 for b in inside for l in b["lines"] if l["bbox"][2] - l["bbox"][0] > max(r.width * 0.6, 150))
        covered = sum((pdftext.Rect(b["bbox"]) & r).get_area() for b in inside) / r.get_area()
        spans = [sp for b in inside for l in b["lines"] for sp in l["spans"] if sp["text"].strip()]
        chars = sum(len(sp["text"]) for sp in spans)
        mono = sum(len(sp["text"]) for sp in spans if sp["flags"] & 8 or MONO.search(sp["font"]))
        backdrop = any(d["fill"] and d["rect"].get_area() >= 0.8 * r.get_area() for d in drawings) and chars > 40
        if n >= 2 and (n >= 4 or curvy) and long_lines < 3 and covered < 0.35 \
                and not (chars > 40 and mono > 0.6 * chars) and not backdrop:
            figure(r)

    bullets = drawn_bullets(drawings)
    for b in text["blocks"]:
        if b["type"] != 0:
            continue
        bb = pdftext.Rect(b["bbox"])
        c = ((bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2)
        if any(c in f for f in figures) or any(c in t for t in table_rects):
            continue
        blk = Blk(pno, *bb)
        spans = []
        for ln in merge_raised(b["lines"]):
            ltext = "".join(s["text"] for s in ln["spans"]).strip()
            if not ltext or abs(ln["dir"][1]) > 0.1:
                continue  # empty, or rotated text (margin stamps, watermarks)
            y0, y1 = ln["bbox"][1], ln["bbox"][3]
            in_zone = y1 < H * 0.12 or y0 > H * 0.88
            if in_zone and (zone_key(ltext) in st.repeated or re.fullmatch(r"[\divxlc]+", ltext, re.I)
                            or {int(y0 // 2) - 1, int(y0 // 2), int(y0 // 2) + 1} & st.bands):
                continue  # running head/foot or folio
            runs, xs = span_runs(ln["spans"], link_at)
            x0, y0, x1, y1 = ln["bbox"]
            mark = next(((r, c) for r, c in bullets if 0 < x0 - r.x1 < 15 and y0 < (r.y0 + r.y1) / 2 < y1), None)
            if mark:
                runs.insert(0, Run(mark[1] + " "))
                x0 = mark[0].x0
            blk.lines.append(Line(x0, y0, x1, y1, runs, xs))
            spans += ln["spans"]
        if not blk.lines:
            continue
        blk.x0, blk.y0 = min(l.x0 for l in blk.lines), min(l.y0 for l in blk.lines)
        blk.x1, blk.y1 = max(l.x1 for l in blk.lines), max(l.y1 for l in blk.lines)
        block_attrs(blk, spans)
        blocks.append(blk)

    for bbox, cells in tables:
        rows = [[[Run(re.sub(r"\s+", " ", cell or "").strip())] for cell in row] for row in cells]
        rows = [r for r in rows if any(plain(c) for c in r)]
        if rows:
            blocks.append(Blk(pno, *bbox, kind="table", data={"rows": rows}))
    return reading_order(blocks, W)


def merge_raised(lines: list[dict]) -> list[dict]:
    """A superscript ends up on its own 'line'; fold it back into the line it belongs to."""
    out: list[dict] = []
    for ln in lines:
        if not "".join(s["text"] for s in ln["spans"]).strip():
            continue  # Chrome draws a code line's indent as one wide space, a 'line' of its own
        x0, y0, x1, y1 = ln["bbox"]
        host = next((o for o in out if min(y1, o["bbox"][3]) - max(y0, o["bbox"][1]) > 0.3 * min(y1 - y0, o["bbox"][3] - o["bbox"][1])
                     and abs(ln["dir"][1]) < 0.1 and (x0 >= o["bbox"][2] - 2 or x1 <= o["bbox"][0] + 2)), None)
        if host is None:
            out.append({**ln, "spans": list(ln["spans"])})
            continue
        host["spans"] = sorted(host["spans"] + ln["spans"], key=lambda s: s["bbox"][0])
        hb = host["bbox"]
        host["bbox"] = (min(hb[0], x0), min(hb[1], y0), max(hb[2], x1), max(hb[3], y1))
    return out


def reading_order(blocks: list[Blk], W: float) -> list[Blk]:
    """Top-to-bottom, but on two-column pages left column before right within each band."""
    mid = W / 2
    narrow_l = sum(1 for b in blocks if b.kind == "text" and b.x1 < mid + 10 and len(b.lines) > 1)
    narrow_r = sum(1 for b in blocks if b.kind == "text" and b.x0 > mid - 10 and len(b.lines) > 1)
    blocks.sort(key=lambda b: (round(b.y0), b.x0))
    if narrow_l < 2 or narrow_r < 2:
        return blocks
    out, band = [], []
    for b in blocks:
        if b.x0 < mid - 20 and b.x1 > mid + 20:  # spans both columns: ends a band
            out += sorted(band, key=lambda x: (x.x0 >= mid - 10, x.y0)) + [b]
            band = []
        else:
            band.append(b)
    return out + sorted(band, key=lambda x: (x.x0 >= mid - 10, x.y0))


# ---------------------------------------------------------------- styles and parts

def glue(lines: list[Line], words: set | None = None) -> list[Run]:
    """Join lines into one run list, undoing end-of-line hyphenation and Korean breaks inside a word
    (when the joined word occurs elsewhere)."""
    out: list[Run] = []
    for ln in lines:
        runs = [Run(**r.__dict__) for r in ln.runs]
        nxt = plain(runs).lstrip()
        if out and runs:
            prev = out[-1].text.rstrip()
            out[-1].text = prev
            head = re.search(r"([A-Za-z]+)-$", prev)
            tail = re.match(r"[a-z]+", nxt)
            if prev.endswith("\u00ad") or (head and tail and (words is None or (head.group(1) + tail.group(0)).lower() in words)):
                out[-1].text = prev[:-1]
            elif words and (k := re.search(r"[가-힣]+$", prev)) and (m := re.match(r"[가-힣]+", nxt)) \
                    and k.group(0) + m.group(0) in words:
                pass
            elif not prev.endswith(("-", "—", "/")):
                push(out, Run(" ", i=out[-1].i and runs[0].i, link=out[-1].link if runs[0].link == out[-1].link else None))
        for r in runs:
            r.text = r.text.replace("\u00ad", "")
            push(out, r)
    return trim(out)


def heading_styles(pages: dict[int, list[Blk]], body: float) -> list[tuple]:
    """Styles used by short standalone blocks that stand out from the body, largest first."""
    cnt = Counter()
    for blocks in pages.values():
        for b in blocks:
            if b.kind != "text" or b.code or len(b.lines) > 3 or not (2 <= len(b.text) <= 160):
                continue
            if b.size >= body * 1.15 or (b.bold and b.size >= body * 0.85 and not b.text.endswith((".", ":", ","))):
                cnt[style_key(b.size, b.bold)] += 1
    return sorted(cnt, key=lambda s: (-s[0], not s[1]))


def kind_for(title: str) -> str:
    t = title.strip().rstrip(".:")
    for rx, kind in KIND_BY_TITLE:
        if rx.search(t):
            return kind
    return "chapter"


def clean_title(title: str) -> str:
    """Chapter title without "Chapter 3" / "3." prefixes (the opener shows the number)."""
    t = re.sub(r"\s+", " ", title).strip()
    return re.sub(r"^\d+(\.\d+)*\.?\s+", "", CHAPTER_PREFIX.sub("", t)) or t


def openers(pages: dict[int, list[Blk]], body: float) -> list[dict]:
    """Chapter starts in a scanned book (which has no outline): pages with next to no running text
    whose largest line is a large heading. Returns parts like plan_parts, with the title's size."""
    out, used = [], Counter()
    for pno in sorted(pages):
        text = [b for b in pages[pno] if b.kind == "text"]
        used.update(style_key(b.size, b.bold) for b in text)
        big = [b for b in text if b.size >= body * 1.8 and WORDY.search(b.text) and len(b.text) <= 80]
        if big and sum(len(b.text) for b in text if b.size <= body * 1.1) < 300:
            b = max(big, key=lambda b: (b.bold, b.size))
            out.append({"title": b.text, "start": (pno, 0), "size": b.size, "style": style_key(b.size, b.bold)})
    # a section heading on a page of code or pictures looks the same; its style is common elsewhere
    mine = Counter(p["style"] for p in out)
    return [p for p in out if used[p["style"]] <= 3 * mine[p["style"]]]


def plan_parts(doc: pdftext.Document, pages: dict[int, list[Blk]], styles: list[tuple], body: float,
               starts: list[dict] | None = None):
    """Returns (parts, level map). Parts: dicts with key/kind/title and a start (page, y).
    starts: part starts found some other way (see openers)."""
    toc = [e for e in pdftext.toc(doc) if e[0] == 1 and e[2] >= 1]
    parts: list[dict] = []
    if starts and len(starts) >= 2:
        parts = starts
        top = min(p["size"] for p in starts)
    elif toc and doc.page_count >= 30 and len(toc) >= 2:
        for lvl, title, pg, y in toc:
            parts.append({"title": title.strip(), "start": (pg - 1, y - 4)})
        # the part titles' style marks the "title" level; smaller styles become h2..h4
        title_sizes = []
        for p in parts:
            for b in pages.get(p["start"][0], []):
                if b.kind == "text" and (b.size > body or b.bold and b.size >= body * 0.95) and norm(b.text) \
                        and norm(b.text) in norm(p["title"]) + norm(clean_title(p["title"])):
                    title_sizes.append(b.size)
        top = min(title_sizes) if title_sizes else (styles[0][0] if styles else body * 2)
    else:
        top = None
        if styles and doc.page_count > 12:
            n_top = sum(1 for bl in pages.values() for b in bl if b.kind == "text" and style_key(b.size, b.bold) == styles[0])
            if n_top >= 2:
                top = styles[0][0]
                for pno in sorted(pages):
                    for b in pages[pno]:
                        if b.kind == "text" and style_key(b.size, b.bold) == styles[0] and len(b.text) <= 160:
                            parts.append({"title": b.text, "start": (pno, b.y0 - 1)})
    # styles used for "Chapter 3" / "Part II" labels belong with the titles
    label = re.compile(r"^(chapter|chap\.|part|appendix|lecture|section)\s+[\dA-Z]+$|^제\s*\d+\s*[장부]$", re.I)
    by_style = defaultdict(list)
    for bl in pages.values():
        for b in bl:
            if b.kind == "text":
                by_style[style_key(b.size, b.bold)].append(bool(label.match(b.text.strip())))
    labels = {s for s in styles if by_style[s] and sum(by_style[s]) >= len(by_style[s]) * 0.6}
    levels: dict[tuple, object] = {}
    rank = 2
    for s in styles:
        if s in labels or top is not None and s[0] >= top - 0.25:
            levels[s] = "title"
        elif len(by_style[s]) < 3:
            levels[s] = 2 if rank == 2 else 4  # one-off display text (title pages): not a level of its own
        elif rank <= 4:
            levels[s] = rank
            rank += 1
        else:
            levels[s] = 4
    if top is None and styles and styles[0][0] >= body * 1.6:
        # a single huge style used once on the first pages is the document title
        n0 = sum(1 for bl in pages.values() for b in bl if b.kind == "text" and style_key(b.size, b.bold) == styles[0])
        if n0 <= 2:
            levels[styles[0]] = "title"
            rank = 2
            for s in styles[1:]:
                levels[s] = min(rank, 4)
                rank += 1
    return parts, levels


# ---------------------------------------------------------------- flow

def segments(b: Blk) -> list[list[Line]]:
    """Split a block into paragraphs / list items."""
    out: list[list[Line]] = []
    width = b.x1 - b.x0
    for ln in b.lines:
        t = ln.text
        new = not out
        if out and (BULLET.match(t) or ORDERED.match(t)) and not b.code:
            new = True
        elif out:
            prev = out[-1][-1]
            head = out[-1][0].text
            # a list item's lines hang at its text, right of the marker
            indent = ln.x0 - min(l.x0 for l in out[-1]) > 8 and prev.x1 < b.x1 - 4 \
                and not (BULLET.match(head) or ORDERED.match(head))
            short = prev.x1 < b.x1 - width * 0.2 and TERMINAL.search(prev.text.strip()) and t[:1].isupper()
            new = (indent or short) and not b.code and len(b.lines) > 2
        if new:
            out.append([ln])
        else:
            out[-1].append(ln)
    return out


class Flow:
    def __init__(self, part: dict, levels: dict, st: Survey, numbered: bool, registry: list):
        self.part, self.levels, self.st, self.registry = part, levels, st, registry
        self.numbered = numbered and part["kind"] == "chapter"
        self.counters = [0, 0, 0]
        self.out: list[dict] = []
        self.notes: list[dict] = []
        self.last: dict | None = None  # last paragraph-like node (for continuations)
        self.last_blk: Blk | None = None
        self.code_left = 0.0  # left edge of the last code block's lines
        self.lst: dict | None = None  # open list: {"node", "x"}
        self.pending_caption: list[Run] | None = None
        self.seen_body = False
        self.prev_page = None
        self.glue = lambda lines: glue(lines, st.words)

    def add(self, n: dict, b: Blk, y: float | None = None) -> dict:
        n["_page"] = b.page
        self.registry.append((b.page, b.y0 if y is None else y, n, self.part["key"]))
        self.out.append(n)
        return n

    def num(self, level: int) -> str | None:
        if not self.numbered:
            return None
        i = level - 2
        self.counters[i] += 1
        for j in range(i + 1, 3):
            self.counters[j] = 0
        return ".".join(str(c) for c in [self.part["num"]] + self.counters[: i + 1])

    def run(self, blocks: list[Blk]) -> list[dict]:
        for b in blocks:
            if self.part["kind"] == "front" and self.prev_page is not None and b.page != self.prev_page and self.out:
                self.out.append({"t": "pagebreak"})
                self.last = self.lst = None
            self.prev_page = b.page
            self.block(b)
            self.last_blk = b
        if self.pending_caption:
            self.para(self.pending_caption, self.last_blk)
        if self.notes:
            self.out.append({"t": "h", "level": 2, "cls": "refs-head", "runs": [Run("Notes")]})
            self.out.append({"t": "refs", "items": self.notes})
        return self.out

    def block(self, b: Blk):
        st = self.st
        if b.kind == "image":
            pct_w = b.data["w"] / (st.page_w * 0.72) * 458
            n = self.add({"t": "figure", "src": b.data["src"], "w": pct_w, "caption": self.pending_caption}, b)
            self.pending_caption = None
            self.last = self.lst = None
            self.seen_body = True
            return
        if b.kind == "table":
            n = self.add({"t": "table", "rows": b.data["rows"], "header": True, "caption": self.pending_caption}, b)
            self.pending_caption = None
            self.last = self.lst = None
            return
        text = b.text
        # the source's own table of contents (dot leaders, page numbers) is replaced by a generated one
        if sum(bool(TOC_LINE.search(l.text)) for l in b.lines) >= max(1, len(b.lines) * 0.5) or \
                re.fullmatch(r"(table of )?contents|목차|차례", text.strip(), re.I):
            return
        # footnotes: small text at the bottom of the page starting with a marker
        if b.size < st.body * 0.9 and b.y0 > st.page_h * 0.72 and not b.code:
            m = FOOTNOTE_MARK.match(text)
            if m:
                runs = self.glue(b.lines)
                strip_prefix(runs, len(m.group(0)))
                node = {"t": "ref", "n": len(self.notes) + 1, "runs": runs, "_page": b.page, "_mark": m.group(1)}
                self.notes.append(node)
                self.registry.append((b.page, b.y0, node, self.part["key"]))
                return
            if self.notes and self.notes[-1]["_page"] == b.page:
                push(self.notes[-1]["runs"], Run(" "))
                for r in self.glue(b.lines):
                    push(self.notes[-1]["runs"], r)
                return
        if b.code:
            self.code(b)
            return
        if CAPTION.match(text):
            runs = self.glue(b.lines)
            prev = self.out[-1] if self.out else None
            if prev and prev["t"] in ("figure", "table") and not prev.get("caption") and prev["_page"] == b.page:
                prev["caption"] = runs
            else:
                self.pending_caption = runs
            return
        level = self.levels.get(style_key(b.size, b.bold)) if len(b.lines) <= 3 and len(text) <= 160 else None
        if level and b.size <= st.body * 1.05 and (text.endswith((".", ":", ",")) or len(text) > 100):
            level = None  # a bold sentence at body size is emphasis, not a heading
        if level == "title":
            if not self.seen_body or norm(text) in norm(self.part["title"]) + norm(self.part.get("src_title", "")):
                return  # the part title (and "Chapter N" labels) become the opener
            level = 2
        if level and self.part["kind"] == "index" and len(text) <= 2:
            self.add({"t": "h", "level": 3, "cls": "letter", "runs": [Run(text)]}, b)
            return
        if level:
            runs = restyle(self.glue(b.lines), b=False)
            num = None if NUMBERED_HEAD.match(text) else self.num(level)
            self.add({"t": "h", "level": level, "num": num, "runs": runs}, b)
            self.seen_body = True
            self.last = self.lst = None
            return
        self.seen_body = True
        if self.part["kind"] == "index":
            for ln in b.lines:
                runs = self.glue([ln])
                if m := BULLET.match(ln.text):  # a subentry's marker
                    strip_prefix(runs, len(m.group(0)))
                self.para(runs, b)
            return
        for seg in segments(b):
            self.segment(seg, b)

    def segment(self, lines: list[Line], b: Blk):
        text = " ".join(l.text for l in lines).strip()
        x0 = min(l.x0 for l in lines)
        m = BULLET.match(text) or ORDERED.match(text)
        if m:
            runs = self.glue(lines)
            strip_prefix(runs, len(m.group(0)))
            ordered = not BULLET.match(text)
            item = [self.node_p(runs, b)]
            lst = self.lst
            if lst and lst["ordered"] == ordered and x0 >= lst["x"] - 4:
                if x0 > lst["x"] + 10:  # nested list inside the previous item
                    inner = {"t": "list", "ordered": ordered, "items": [item]}
                    lst["node"]["items"][-1].append(inner)
                else:
                    lst["node"]["items"].append(item)
            else:
                node = self.add({"t": "list", "ordered": ordered, "items": [item],
                                 "start": int(re.sub(r"\D", "", m.group(1)) or 1) if ordered and re.search(r"\d", m.group(1)) else 1}, b)
                self.lst = {"node": node, "x": x0, "ordered": ordered}
            self.last = item[0]
            return
        runs = self.glue(lines)
        # continuation of the previous paragraph (next page, next column, or a split block)
        if self.last is not None and self.continues(runs, b):
            push(self.last["runs"], Run(" "))
            for r in runs:
                push(self.last["runs"], r)
            return
        # hanging text under an open list item
        if self.lst and x0 > self.lst["x"] + 6 and b.page == self.last_blk.page:
            p = self.node_p(runs, b)
            self.lst["node"]["items"][-1].append(p)
            self.last = p
            return
        self.lst = None
        self.para(runs, b, x0=x0, x1=max(l.x1 for l in lines))

    def continues(self, runs: list[Run], b: Blk) -> bool:
        prev = plain(self.last["runs"]).rstrip()
        first = plain(runs).lstrip()[:1]
        if not prev or TERMINAL.search(prev):
            return False
        return first.islower() or prev.endswith((",", "-", "—", "(")) or (first.isalnum() and not first.isupper())

    def node_p(self, runs: list[Run], b: Blk) -> dict:
        n = {"t": "p", "runs": runs, "_page": b.page}
        self.registry.append((b.page, b.y0, n, self.part["key"]))
        return n

    def para(self, runs: list[Run], b: Blk, x0: float | None = None, x1: float | None = None):
        if not runs:
            return
        cls = None
        W = self.st.page_w
        if x0 is not None and x1 is not None:
            width = x1 - x0
            if abs((x0 + x1) / 2 - W / 2) < 12 and width < W * 0.5:
                cls = "center"
        self.last = self.add({"t": "p", "runs": runs, "cls": cls}, b)

    def code(self, b: Blk):
        cw = statistics_cw(b)
        left = min(l.x0 for l in b.lines)
        prev = self.out[-1] if self.out else None
        cont = prev and prev["t"] == "code" and self.last_blk is not None and self.last_blk.code
        lines = []
        prev_y = None
        if cont and not self.st.scan and b.page == self.last_blk.page and left >= self.code_left - 1:
            # a listing that blank lines cut into blocks: indent from its left edge, keep the blank lines
            # (not in scans, where OCR'd x positions are too rough for indents)
            left, prev_y = self.code_left, self.last_blk.y1
        self.code_left = left
        for ln in b.lines:
            if prev_y is not None and ln.y0 - prev_y > (ln.y1 - ln.y0) * 0.9:
                lines.append([])
            pad = " " * max(0, round((ln.x0 - left) / cw))
            runs = [Run(pad)] + [Run(r.text, color=r.color) for r in ln.runs]
            lines.append([r for r in runs if r.text])
            prev_y = ln.y1
        if cont:
            prev["lines"] += lines
        else:
            self.add({"t": "code", "lines": lines, "caption": self.pending_caption}, b)
            self.pending_caption = None
        self.last = self.lst = None


def statistics_cw(b: Blk) -> float:
    widths = [(l.x1 - l.x0) / len(l.text) for l in b.lines if len(l.text) > 4]
    return min(widths) if widths else b.size * 0.6


def strip_prefix(runs: list[Run], n: int):
    while runs and n > 0:
        k = min(n, len(runs[0].text))
        runs[0].text = runs[0].text[k:]
        n -= k
        if not runs[0].text:
            runs.pop(0)
    trim(runs)


# ---------------------------------------------------------------- conversion

def walk_runs(nodes: list[dict], page=None):
    """Yield (runs, page) for every run list in a node tree."""
    for n in nodes:
        pg = n.get("_page", page)
        for k in ("runs", "caption"):
            if n.get(k):
                yield n[k], pg
        if n["t"] == "list":
            for it in n["items"]:
                yield from walk_runs(it, pg)
        if n["t"] == "refs":
            yield from walk_runs(n["items"], pg)
        if n["t"] == "table":
            for row in n["rows"]:
                for c in row:
                    yield c, pg


def book_title(doc: pdftext.Document, pages: dict[int, list[Blk]], path: Path, scan: bool = False) -> str:
    t = (doc.metadata or {}).get("title") or ""
    if t.strip() and not re.search(r"\.(docx?|pdf|tex|indd)$|^microsoft word|^untitled", t.strip(), re.I):
        return t.strip()
    nos = sorted(pages)
    if scan:  # past the cover picture and blank leaves
        nos = [pno for pno in nos if any(b.kind == "text" and WORDY.search(b.text) for b in pages[pno])]
    first = [b for pno in nos[:2] for b in pages[pno] if b.kind == "text" and len(b.text) <= 160]
    if first:
        return max(first, key=lambda b: b.size).text
    return path.stem


def convert(pdf_path: str | Path, out_dir: str | Path, progress=lambda pct, msg, vars=None: None) -> dict:
    pdf_path, out_dir = Path(pdf_path), Path(out_dir)
    img_dir = out_dir / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "parts").mkdir(exist_ok=True)
    doc = pdftext.Document(pdf_path)
    scanned = ensure_text(doc)
    st = survey(doc)
    if scanned:
        st.scan = ocr.study(doc, range(0, doc.page_count, max(1, doc.page_count // 40)))
        st.body = st.scan.body

    pages: dict[int, list[Blk]] = {}
    for pno in range(doc.page_count):
        pages[pno] = read_page(doc, pno, st, img_dir)
        if pno % 10 == 0:
            progress(pno / doc.page_count * 0.8, "페이지 분석 중 {page}/{total}", {"page": pno + 1, "total": doc.page_count})

    st.words = {w.lower() for bl in pages.values() for b in bl if b.kind == "text" for w in re.findall(r"[A-Za-z]{4,}|[가-힣]{3,}", b.text)}
    title = book_title(doc, pages, pdf_path, st.scan is not None)
    styles = heading_styles(pages, st.body)
    if st.scan:  # OCR noise makes one-off and regular-weight styles; printed headings are bold
        used = defaultdict(set)
        for pno, bl in pages.items():
            for b in bl:
                if b.kind == "text":
                    used[style_key(b.size, b.bold)].add(pno)
        styles = [s for s in styles if s[1] and len(used[s]) >= max(3, doc.page_count / 100)]
    starts = None
    if st.scan:
        starts = openers(pages, st.body)
        for p in starts:
            pno = p["start"][0]  # an opener's other text is its own contents list and decoration
            pages[pno] = [b for b in pages[pno] if b.kind != "text" or b.text == p["title"]]
            # the chapter's title again, in a band atop its first page
            pages[pno + 1] = [b for b in pages.get(pno + 1, []) if b.kind != "text" or b.y0 > st.page_h * 0.25
                              or norm(p["title"]) not in norm(b.text)]
        prev = False
        for pno in sorted(pages):  # the book's own contents pages: entries ending in page numbers on the right
            n = sum(1 for b in pages[pno] if b.kind == "text" for l in b.lines
                    if l.x1 > st.page_w * 0.6 and re.fullmatch(r"(.*\D\s)?\d{1,3}", l.text.strip()))
            prev = n >= 5 or prev and n >= 2
            if prev:
                pages[pno] = []
    found, levels = plan_parts(doc, pages, styles, st.body, starts)
    heads = [b.text for bl in pages.values() for b in bl
             if b.kind == "text" and isinstance(levels.get(style_key(b.size, b.bold)), int) and len(b.text) <= 160]
    numbered = not st.scan and (not heads or sum(bool(NUMBERED_HEAD.match(h)) for h in heads) < len(heads) * 0.5)

    # cover: a first page that is essentially one picture
    parts: list[dict] = []
    p0 = pages.get(0, [])
    pics = [b for b in p0 if b.kind == "image"]
    if pics and sum(len(b.text) for b in p0 if b.kind == "text") < 200 and \
            max((b.x1 - b.x0) * (b.y1 - b.y0) for b in pics) > st.page_w * st.page_h * 0.5:
        parts.append({"key": "cover", "kind": "cover", "title": "Cover", "cover": max(pics, key=lambda b: (b.x1 - b.x0) * (b.y1 - b.y0)).data["src"], "blocks": []})
        pages[0] = []

    all_blocks = [b for pno in sorted(pages) for b in pages[pno]]
    keys = set()

    def make(title_, kind, blocks, src_title=""):
        key = "front" if kind == "front" else extract.norm(title_)[:20] or f"part{len(parts)}"  # ASCII: it names files
        if kind == "front" and parts and parts[-1]["kind"] == "front":
            parts[-1]["blocks"] += blocks  # one front-matter part
            return
        if kind == "chapter":
            key = f"ch{sum(p['kind'] == 'chapter' for p in parts) + 1:02d}"
        while key in keys:
            key += "x"
        keys.add(key)
        num = sum(p["kind"] == "chapter" for p in parts) + 1 if kind == "chapter" else None
        parts.append({"key": key, "kind": kind, "title": title_, "src_title": src_title, "num": num, "blocks": blocks})

    if not found:
        make(title, "chapter", all_blocks)
    else:
        starts = [p["start"] for p in found]
        before = [b for b in all_blocks if (b.page, b.y0) < starts[0]]
        if any(b.kind == "text" for b in before):
            make("Front Matter", "front", before)
        for i, p in enumerate(found):
            end = starts[i + 1] if i + 1 < len(found) else (10**9, 0)
            blocks = [b for b in all_blocks if p["start"] <= (b.page, b.y0) < end]
            kind = kind_for(clean_title(p["title"]))
            if norm(p["title"]) == norm(title):  # the title page's own bookmark, or the back cover
                kind = "back" if any(q["kind"] == "chapter" for q in parts) else "front"
            if kind == "toc" or not blocks:
                continue  # the source's own contents pages are replaced by a generated one
            make(clean_title(p["title"]) if kind == "chapter" else p["title"], kind, blocks, p["title"])

    registry: list = []
    for i, part in enumerate(parts):
        if part["kind"] == "cover":
            part["nodes"] = []
            continue
        part["opener"] = {"t": "opener"}
        part["nodes"] = Flow(part, levels, st, numbered, registry).run(part.pop("blocks"))
        progress(0.8 + 0.1 * i / len(parts), "구조 정리 중: {title}", {"title": part["title"][:30]})

    # links: footnote markers, then internal goto links (resolved by target page and y)
    targets: dict = {}
    by_page: dict[int, list] = defaultdict(list)
    for pg, y, node, key in registry:
        if node["t"] in ("h", "p", "figure", "table", "code", "ref"):
            by_page[pg].append((y, node, key))
    for v in by_page.values():
        v.sort(key=lambda t: t[0])
    for part in parts:
        marks = {}
        for refs in (n for n in part["nodes"] if n["t"] == "refs"):
            for note in refs["items"]:
                marks.setdefault((note["_page"], note["_mark"]), note)
        for runs, pg in walk_runs(part["nodes"]):
            for r in runs:
                note = marks.get((pg, r.text.strip())) if r.va == "sup" and not r.link else None
                if note:
                    r.text = str(note["n"])
                    r.link = ("fn", id(note))
                    targets[(r.link, r.text)] = (note, part["key"])
                elif r.link and r.link[0] == "goto":
                    _, page, y = r.link
                    cands = [c for c in by_page.get(page, []) if c[0] >= y - 8] or \
                            by_page.get(page, []) or by_page.get(page + 1, [])
                    if cands:
                        targets[(r.link, r.text.strip())] = cands[0][1:]
    # links may span several runs; the emitter looks them up by their joined text
    for part in parts:
        for runs, _ in walk_runs(part["nodes"]):
            i = 0
            while i < len(runs):
                j = i
                while j < len(runs) and runs[j].link == runs[i].link:
                    j += 1
                link = runs[i].link
                if link and link[0] == "goto" and (link, plain(runs[i:j]).strip()) not in targets:
                    hit = next((targets[(link, r.text.strip())] for r in runs[i:j] if (link, r.text.strip()) in targets), None)
                    if hit:
                        targets[(link, plain(runs[i:j]).strip())] = hit
                i = j
    for node, _ in targets.values():
        new_id(node)

    progress(0.92, "HTML 만드는 중")
    em = Emitter(targets)
    meta_parts = []
    for part in parts:
        em.index_mode = part["kind"] == "index"
        heads_ = collect_headings(part["nodes"])
        oid = new_id(part["opener"]) if part.get("opener") else None
        (out_dir / "parts" / f"{part['key']}.html").write_text(em.nodes(part["nodes"]), encoding="utf-8")
        meta_parts.append({"key": part["key"], "kind": part["kind"], "title": part["title"], "num": part.get("num"),
                           "cover": part.get("cover"), "opener_id": oid, "headings": heads_})
    at = max((i + 1 for i, p in enumerate(meta_parts) if p["kind"] in ("cover", "front", "preface")), default=0)
    if len([p for p in meta_parts if p["kind"] == "chapter"]) > 1:
        meta_parts.insert(at, {"key": "toc", "kind": "toc", "title": "Contents", "num": None, "headings": []})

    sample = "".join(doc.text(i) for i in range(min(doc.page_count, 5)))
    hangul = len(re.findall(r"[가-힣]", sample))
    book = {"title": title, "author": (doc.metadata or {}).get("author") or "",
            "lang": "ko" if hangul > len(re.findall(r"[A-Za-z]", sample)) * 0.3 else "en", "parts": meta_parts}
    (out_dir / "book.json").write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")
    progress(1.0, "추출 완료")
    return book


if __name__ == "__main__":
    import sys
    convert(sys.argv[1], sys.argv[2], lambda p, m: print(f"{p:5.0%} {m}", file=sys.stderr))
