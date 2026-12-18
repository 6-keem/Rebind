"""Scanned books with an OCR text layer (ABBYY FineReader, Tesseract and the like).

Such a page is a picture of the printed page with the recognized text drawn invisibly over it.
The layer's font names and sizes are noise, so every line is restyled from the scan itself: its
size from the line's height, bold (or, in a Korean book, code) from how dark its ink is. Figures
are the scan's ink that no OCR line accounts for, together with the labels recognized inside them.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass

from PIL import Image, ImageDraw

from . import pdftext

CELL = 3  # pt per cell of the ink grid
HANGUL = re.compile(r"[가-힣]")
CAPTION = re.compile(r"^(Figure|Fig\.|Table|그림|표)\s*[\dA-Z]+(?:[.\-]\d+)*", re.I)


@dataclass
class Scan:
    sizes: dict  # line height (0.5pt steps) -> the size it stands for
    body: float  # size of body text
    ink: float  # how dark body lines are (share of their box in dark ink)
    width: float  # length of a full body line
    hangul: bool  # a Korean book: dark lines without Hangul are code


def line_text(ln: dict) -> str:
    return re.sub(r"\s+", " ", "".join(s["text"] for s in ln["spans"])).strip()


def height(bbox) -> float:
    return round((bbox[3] - bbox[1]) * 2) / 2


def page_image(page) -> tuple[Image.Image, int]:
    """The page in grey at 72 dpi, and the grey level of its paper."""
    img = page.render(scale=1, grayscale=True).to_pil()
    hist = img.histogram()
    return img, max(range(256), key=hist.__getitem__)


def darkness(img: Image.Image, paper: int, bbox) -> float:
    """Share of a line box in dark ink."""
    x0, y0, x1, y1 = bbox
    h = img.crop((int(x0), int(y0), math.ceil(x1), math.ceil(y1))).histogram()
    n = sum(h)
    return sum(h[:max(0, paper - 100)]) / n if n else 0.0


def peaks(counts: Counter) -> dict:
    """Map each line height to the most used height near it: OCR boxes of one size differ a little."""
    near = lambda h, k: abs(h - k) <= max(0.5, h * 0.06)
    tops = [h for h in counts if all(counts[k] <= counts[h] for k in counts if near(h, k))]
    return {h: min(tops, key=lambda t: (abs(t - h), -counts[t])) for h in counts} if tops else {}


def study(doc: pdftext.Document, sample) -> Scan:
    """Sizes, body ink and line length of a scanned book, from some of its pages."""
    counts, seen, hangul = Counter(), [], 0
    for pno in sample:
        img, paper = page_image(doc[pno])
        for b in doc.blocks(pno):
            for ln in b.get("lines", []):
                t = line_text(ln)
                if t:
                    h = height(ln["bbox"])
                    counts[h] += len(t)
                    hangul += len(HANGUL.findall(t))
                    seen.append((h, darkness(img, paper, ln["bbox"]), ln["bbox"][2] - ln["bbox"][0]))
    sizes = peaks(counts)
    by_size = Counter()
    for h, n in counts.items():
        by_size[sizes[h]] += n
    body = by_size.most_common(1)[0][0] if by_size else 10.0
    body_lines = [(d, w) for h, d, w in seen if sizes[h] == body]
    ink = statistics.median(d for d, _ in body_lines) if body_lines else 0.1
    widths = sorted(w for _, w in body_lines)
    width = widths[int(len(widths) * 0.9)] if widths else 300.0
    return Scan(sizes, body, ink, width, hangul > sum(counts.values()) * 0.3)


def restyle(blocks: list[dict], img: Image.Image, paper: int, scan: Scan) -> list[dict]:
    """The page's text blocks with one span per line, sized and weighted from the scan."""
    out = []
    for b in blocks:
        if b["type"] != 0:
            continue
        lines = []
        for ln in b["lines"]:
            t = line_text(ln)
            if not t:
                continue
            h = height(ln["bbox"])
            flags = 0
            if darkness(img, paper, ln["bbox"]) >= scan.ink * 1.7:
                code = scan.hangul and not HANGUL.search(t) and re.search(r"[A-Za-z]", t)
                flags = pdftext.MONOSPACED if code else pdftext.BOLD
            x0, y0, x1, y1 = ln["bbox"]
            span = {"text": t, "bbox": ln["bbox"], "origin": (x0, y1), "size": scan.sizes.get(h, h),
                    "flags": flags, "font": "", "color": 0}
            lines.append({**ln, "spans": [span]})
        if lines:
            out.append({**b, "lines": lines})
    return out


def figures(img: Image.Image, paper: int, blocks: list[dict], scan: Scan) -> list[pdftext.Rect]:
    """Areas of the page that are pictures: ink outside the OCR lines, with the short lines
    (labels, table cells) that touch it. Areas holding running text or large headings are not."""
    lines = [(pdftext.Rect(ln["bbox"]), ln["spans"][0]) for b in blocks for ln in b["lines"]]
    mask = img.point(lambda v: 255 if v < paper - 6 else 0)
    draw = ImageDraw.Draw(mask)
    for r, _ in lines:
        draw.rectangle((r.x0 - 1, r.y0 - 1, r.x1 + 1, r.y1 + 1), fill=0)
    W, H = img.size
    grid = mask.resize((math.ceil(W / CELL), math.ceil(H / CELL)), Image.BOX)
    gw, gh = grid.size
    px = grid.load()
    on = {(x, y) for y in range(gh) for x in range(gw) if px[x, y] > 20}

    found, seen = [], set()
    for c in on:  # groups of inked cells at most two cells apart
        if c in seen:
            continue
        seen.add(c)
        stack, cells = [c], []
        while stack:
            x, y = stack.pop()
            cells.append((x, y))
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    q = (x + dx, y + dy)
                    if q in on and q not in seen:
                        seen.add(q)
                        stack.append(q)
        r = pdftext.Rect(min(x for x, _ in cells) * CELL, min(y for _, y in cells) * CELL,
                         (max(x for x, _ in cells) + 1) * CELL, (max(y for _, y in cells) + 1) * CELL)
        if r.width >= 24 and r.height >= 18 and len(cells) >= 12:
            found.append(r)

    def heading(s):  # labels in a figure can be bold, but not this large
        return s["size"] >= scan.body * 1.3

    def prose(r, s):
        return r.width >= scan.width * 0.6 and s["size"] <= scan.body * 1.1 and not s["flags"] & pdftext.MONOSPACED

    loose, solid = [], []
    for r, s in lines:
        (solid if heading(s) or prose(r, s) or CAPTION.match(s["text"]) else loose).append(r)

    def clear(u):
        """No running text, heading or caption in the area."""
        return not any(((l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2) in u for l in solid)

    def near(r, q):
        """Parts of one picture: overlapping, or one above the other with only labels between
        (table rows parted by rules too faint to see)."""
        return r.intersects(q) or min(r.x1, q.x1) - max(r.x0, q.x0) >= 0.5 * min(r.width, q.width) and clear(r | q)

    grown = True
    while grown:  # take in the labels next to each area, and areas that then come together
        grown = False
        for i, r in enumerate(found):
            for l in loose:
                if (l + (-6, -6, 6, 6)).intersects(r) and not (l.x0 >= r.x0 and l.y0 >= r.y0 and l.x1 <= r.x1 and l.y1 <= r.y1) \
                        and clear(r | l):
                    r = found[i] = r | l
                    grown = True
            for j in range(len(found) - 1, i, -1):
                if near(r, found[j]):
                    r = found[i] = r | found.pop(j)
                    grown = True
    keep = []
    for r in found:
        r = r & (0, 0, W, H)
        if sum((r.x0 < 6, r.y0 < 6, r.x1 > W - 6, r.y1 > H - 6)) >= 3:
            continue  # the scanner's shadow along an edge, or a tinted page
        if min(r.width, r.height) < scan.body * 3 and max(r.width, r.height) > min(r.width, r.height) * 6:
            continue  # a bar behind a heading or along the page edge, not a picture
        inside = [s for l, s in lines if ((l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2) in r]
        chars = sum(len(s["text"]) for s in inside)
        mono = sum(len(s["text"]) for s in inside if s["flags"] & pdftext.MONOSPACED)
        if any(heading(s) or prose(pdftext.Rect(s["bbox"]), s) for s in inside) or chars and mono >= chars * 0.6:
            continue  # a box around text or code
        keep.append(r)
    return keep


def drop_inside(blocks: list[dict], rects: list[pdftext.Rect]) -> list[dict]:
    """The blocks without the lines that sit in a figure (its labels)."""
    out = []
    for b in blocks:
        lines = [ln for ln in b["lines"]
                 if not any(((ln["bbox"][0] + ln["bbox"][2]) / 2, (ln["bbox"][1] + ln["bbox"][3]) / 2) in r for r in rects)]
        if lines:
            out.append({**b, "lines": lines, "bbox": (min(l["bbox"][0] for l in lines), min(l["bbox"][1] for l in lines),
                                                      max(l["bbox"][2] for l in lines), max(l["bbox"][3] for l in lines))})
    return out
