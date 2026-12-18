"""PDF → structured book.

Reads a text-based PDF (tuned for calibre-generated O'Reilly-style PDFs),
classifies every block (headings, paragraphs, lists, code, tables, figures,
sidebars, notes, references), stitches content that was split across page
breaks, resolves internal links, and writes one HTML fragment per part.
"""
from __future__ import annotations

import ctypes
import html
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from . import pdftext

ZW = "​"
NOTE_LABELS = {"NOTE": "note", "TIP": "tip", "WARNING": "warning", "IMPORTANT": "note", "CAUTION": "warning"}
TERMINAL = re.compile(r"[.!?:][\"”’)\]]*$")
CAPTION = re.compile(r"^(Figure|Table|Example)\s[\dA-Z]+-\d+\.")


# ---------------------------------------------------------------- primitives

@dataclass
class Run:
    text: str
    i: bool = False
    b: bool = False
    code: bool = False
    va: str | None = None
    link: tuple | None = None
    color: int = 0
    img: str | None = None  # inline image (e.g. a code callout marker); text is U+FFFC

    def style(self):
        return (self.i, self.b, self.code, self.va, self.link, self.color if self.code else 0, self.img)


@dataclass
class Line:
    x0: float
    y0: float
    x1: float
    y1: float
    runs: list[Run]
    xs: list[float] = field(default_factory=list)  # x of every char in text

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)


@dataclass
class Blk:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    lines: list[Line] = field(default_factory=list)
    size: float = 0.0
    bold: bool = False
    code: bool = False
    color: int = 0
    container: tuple | None = None
    bullet: float | None = None
    first_word_w: float = 0.0
    kind: str = "text"  # text | image | table
    data: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return " ".join(l.text for l in self.lines).replace(ZW, "").strip()


def push(runs: list[Run], run: Run):
    if not run.text:
        return
    if runs and runs[-1].style() == run.style() and not run.img:
        runs[-1].text += run.text
    else:
        runs.append(run)


def join_lines(lines: list[Line]) -> list[Run]:
    out: list[Run] = []
    for k, line in enumerate(lines):
        if k and out:
            prev = out[-1].text
            if not (prev.endswith(("-", "—", "/")) and not prev.endswith(" -")) and not prev.endswith(" "):
                last = out[-1]
                push(out, Run(" ", i=last.i, link=last.link if line.runs and line.runs[0].link == last.link else None))
        for r in line.runs:
            push(out, Run(**r.__dict__))
    # punctuation squeezed between two italic runs belongs to the italic phrase
    for k in range(1, len(out) - 1):
        if out[k - 1].i and out[k + 1].i and not out[k].i and re.fullmatch(r"[\s,.;:’'”)]+", out[k].text):
            out[k].i = True
    merged: list[Run] = []
    for r in out:
        push(merged, r)
    return trim(merged)


def append_runs(dst: list[Run], src: list[Run]):
    """Append a continuation (next block/page) to a paragraph's runs."""
    if dst and not dst[-1].text.endswith(("-", "—", "/", " ")) and not (src and src[0].text.startswith("—")):
        push(dst, Run(" ", i=dst[-1].i and bool(src) and src[0].i))
    for r in src:
        push(dst, r)


def restyle(runs: list[Run], **kw) -> list[Run]:
    out: list[Run] = []
    for r in runs:
        push(out, Run(**(r.__dict__ | kw)))
    return out


def trim(runs: list[Run]) -> list[Run]:
    while runs and not runs[0].text.strip():
        runs.pop(0)
    while runs and not runs[-1].text.strip():
        runs.pop()
    if runs:
        runs[0].text = runs[0].text.lstrip()
        runs[-1].text = runs[-1].text.rstrip()
    return runs


def plain(runs: list[Run]) -> str:
    return "".join(r.text for r in runs)


def label_key(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip().rstrip(".").lower()


_ids = iter(range(1, 10**9))


def new_id(node: dict) -> str:
    return node.setdefault("id", f"n{next(_ids)}")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


# ------------------------------------------------------------ page reading

class ItalicIndex:
    """Synthetic italics are drawn with a skewed text matrix; pdfium exposes it per char."""

    def __init__(self, tp: pdfium.PdfTextPage, height: float):
        m = raw.FS_MATRIX()
        l, r, b, t = (ctypes.c_double() for _ in range(4))
        self.grid: dict[int, list[tuple[float, float, float]]] = defaultdict(list)
        for i in range(raw.FPDFText_CountChars(tp)):
            raw.FPDFText_GetMatrix(tp, i, m)
            if abs(m.c) > 0.05:
                raw.FPDFText_GetCharBox(tp, i, ctypes.byref(l), ctypes.byref(r), ctypes.byref(b), ctypes.byref(t))
                cy = height - (b.value + t.value) / 2
                self.grid[int(cy // 8)].append(((l.value + r.value) / 2, cy, max(1.5, (r.value - l.value) / 2)))

    def __call__(self, cx: float, cy: float) -> bool:
        for k in (int(cy // 8) - 1, int(cy // 8), int(cy // 8) + 1):
            for x, y, hw in self.grid.get(k, ()):
                if abs(y - cy) < 6 and abs(x - cx) <= hw + 0.6:
                    return True
        return False


def is_gray(c, lo, hi):
    return c and abs(c[0] - c[1]) < 0.02 and abs(c[1] - c[2]) < 0.02 and lo <= c[0] <= hi


def read_page(doc: pdftext.Document, pno: int, img_dir: Path) -> list[Blk]:
    page = doc[pno]
    W, H = page.get_width(), page.get_height()
    textpage = page.get_textpage()
    italic = ItalicIndex(textpage, H)

    links = []
    for ln in pdftext.links(doc, page):
        if ln["kind"] == "uri":
            links.append((ln["from"], ("uri", ln["uri"])))
        elif ln["kind"] == "goto":
            links.append((ln["from"], ("goto", ln["page"], ln["y"])))

    def link_at(x, y):
        for r, target in links:
            if r.x0 - 1 <= x <= r.x1 + 1 and r.y0 - 1 <= y <= r.y1 + 1:
                return target
        return None

    sidebars, boxes, rules, bullets = [], [], [], []
    objs = doc.objects(pno)
    for d in pdftext.drawings(page, objs):
        r, fill, stroke = d["rect"], d.get("fill"), d.get("color")
        if fill and r.height > 20 and r.width > 100 and is_gray(fill, 0.96, 0.975):
            sidebars.append(r)
        elif not fill and stroke and r.height > 20 and r.width > 100:
            boxes.append(r)
        elif fill and r.height <= 2.2 and r.width > 15 and is_gray(fill, 0.5, 0.85):
            rules.append(r)
        elif fill and 3 <= r.width <= 8 and 3 <= r.height <= 8 and max(fill) < 0.25:
            bullets.append(((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
    notes = [b for b in boxes if not any(abs(b.y0 - s.y0) < 3 and abs(b.y1 - s.y1) < 3 for s in sidebars)]

    blocks: list[Blk] = []
    small: list[tuple] = []
    img_n = 0
    for b in pdftext.text_blocks(page, doc.fonts, objs, textpage, images=True):
        x0, y0, x1, y1 = b["bbox"]
        if b["type"] == 1:
            if (x1 - x0) < 6 or (y1 - y0) < 6:
                continue
            name = f"p{pno:04d}_{img_n}.{b['ext']}"
            img_n += 1
            (img_dir / name).write_bytes(b["image"])
            if (x1 - x0) < 24 and (y1 - y0) < 24:
                small.append((x0, y0, x1, y1, f"img/{name}"))
                continue
            blocks.append(Blk(pno, x0, y0, x1, y1, kind="image", data={"src": f"img/{name}", "w": x1 - x0, "h": y1 - y0}))
            continue
        blk = Blk(pno, x0, y0, x1, y1)
        sizes, colors, nb, nc, nall = Counter(), Counter(), 0, 0, 0
        for ln in b["lines"]:
            chars = []
            for s in ln["spans"]:
                font = s["font"]
                for ch in s["chars"]:
                    chars.append((ch["c"], ch["bbox"], ch["origin"], s["size"], font, s["color"]))
            if not chars:
                continue
            main = Counter(round(c[3], 1) for c in chars if c[0].strip()).most_common(1)
            main = main[0][0] if main else chars[0][3]
            base = statistics.median(c[2][1] for c in chars if c[3] >= main * 0.9)
            runs: list[Run] = []
            xs: list[float] = []
            for c, bb, org, size, font, color in chars:
                if c == ZW or not c:
                    continue
                xs.append(bb[0])
                cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
                code = font.startswith("Type3") or "Mono" in font or "Courier" in font
                bold = "Bold" in font
                va = None
                if size < main * 0.85:
                    va = "sup" if org[1] < base - 1 else "sub"
                if c.strip() and va is None:
                    sizes[round(size, 1)] += 1
                    colors[color] += 1
                    nall += 1
                    nb += bold
                    nc += code
                push(runs, Run(c, i=italic(cx, cy), b=bold, code=code, va=va, link=link_at(cx, cy), color=color))
            lx0, ly0, lx1, ly1 = ln["bbox"]
            blk.lines.append(Line(lx0, ly0, lx1, ly1, runs, xs))
        if not blk.lines or not blk.text:
            continue
        blk.size = sizes.most_common(1)[0][0] if sizes else 0
        blk.color = colors.most_common(1)[0][0] if colors else 0
        blk.bold = nall > 0 and nb == nall
        blk.code = nall > 0 and nc / nall > 0.9
        first = blk.lines[0]
        sp = first.text.find(" ")
        blk.first_word_w = (first.x1 - first.x0) * (sp / max(1, len(first.text)) if sp > 0 else 1)
        ly = (first.y0 + first.y1) / 2
        for bx, by in bullets:
            if bx < blk.x0 and abs(by - ly) < 9 and blk.x0 - bx < 30:
                blk.bullet = bx
        blocks.append(blk)

    for x0, y0, x1, y1, src in small:
        place_inline_image(blocks, x0, y0, x1, y1, src)

    # containers
    for blk in blocks:
        cx, cy = (blk.x0 + blk.x1) / 2, (blk.y0 + blk.y1) / 2
        for k, r in enumerate(sidebars):
            if r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1:
                blk.container = ("sidebar", pno, k, r.x0, r.x1)
        for k, r in enumerate(notes):
            if r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1:
                blk.container = ("note", pno, k, r.x0, r.x1)

    blocks = extract_tables(pno, blocks, rules)
    blocks.sort(key=lambda b: (round(b.y0), b.x0))
    return blocks


def place_inline_image(blocks: list[Blk], x0, y0, x1, y1, src):
    """Put a small image (callout marker, icon) into the text line it sits on."""
    best = None
    for blk in blocks:
        if blk.kind != "text":
            continue
        for ln in blk.lines:
            if min(y1, ln.y1) - max(y0, ln.y0) > 2 and ln.x0 - 30 <= x0 and x1 <= ln.x1 + 40:
                d = 0 if ln.x0 - 2 <= x0 <= ln.x1 + 2 else min(abs(x0 - ln.x1), abs(x1 - ln.x0))
                if best is None or d < best[0]:
                    best = (d, blk, ln)
    if best is None:
        # a marker wrapped onto its own line: attach it to the end of the line just above
        above = [(y0 - ln.y1, ln) for blk in blocks if blk.kind == "text" for ln in blk.lines if -2 <= y0 - ln.y1 <= 20]
        if above:
            ln = min(above, key=lambda t: t[0])[1]
            ln.runs.append(Run("\ufffc", img=src))
            ln.xs.append(x0)
        return
    _, blk, ln = best
    idx = sum(1 for x in ln.xs if x < x0)
    marker = Run("\ufffc", img=src)
    out: list[Run] = []
    pos = 0
    placed = False
    for r in ln.runs:
        if not placed and pos + len(r.text) >= idx:
            cut = idx - pos
            head, tail = r.text[:cut], r.text[cut:]
            if head:
                out.append(Run(**(r.__dict__ | {"text": head})))
            out.append(marker)
            if tail:
                out.append(Run(**(r.__dict__ | {"text": tail})))
            placed = True
        else:
            out.append(r)
        pos += len(r.text)
    if not placed:
        out.append(marker)
    ln.runs = out
    ln.xs = ln.xs[:idx] + [x0] + ln.xs[idx:]


def extract_tables(pno: int, blocks: list[Blk], rules) -> list[Blk]:
    if not rules:
        return blocks
    rows: dict[int, list] = defaultdict(list)
    for r in rules:
        rows[round((r.y0 + r.y1) / 2)].append(r)
    ys = sorted(rows)
    # merge near-identical y values
    merged: list[int] = []
    for y in ys:
        if merged and y - merged[-1] <= 2:
            rows[merged[-1]].extend(rows.pop(y))
        else:
            merged.append(y)
    ys = merged
    left = min(r.x0 for r in rules)

    def between(a, b):
        return [k for k in blocks if k.kind == "text" and a < (k.y0 + k.y1) / 2 < b]

    groups: list[list[int]] = []
    for y in ys:
        if groups and not any(k.x0 < left + 3 for k in between(groups[-1][-1], y)):
            groups[-1].append(y)
        else:
            groups.append([y])
    out = blocks
    for g in groups:
        if len(g) < 2:
            continue
        bounds = sorted({round(r.x0) for y in g for r in rows[y] if r.width > 10})
        dedup: list[int] = []
        for x in bounds:
            if not dedup or x - dedup[-1] > 4:
                dedup.append(x)
        bounds = dedup
        right = max(r.x1 for y in g for r in rows[y])
        cells = between(g[0], g[-1])
        if not cells:
            continue
        grid: dict[tuple[int, int], list[Line]] = defaultdict(list)
        bold: dict[int, list[bool]] = defaultdict(list)
        for c in cells:
            for ln in c.lines:
                cy = (ln.y0 + ln.y1) / 2
                ri = next((i for i, (a, b) in enumerate(zip(g, g[1:])) if a < cy < b), None)
                if ri is None:
                    continue
                for ci, sub in split_columns(ln, bounds).items():
                    grid[(ri, ci)].append(sub)
                bold[ri].append(c.bold)
        if not grid:
            continue
        nrows = max(r for r, _ in grid) + 1
        table_rows = [[join_lines(grid.get((r, c), [])) for c in range(len(bounds))] for r in range(nrows)
                      if any((r, c) in grid for c in range(len(bounds)))]
        first = min(r for r, _ in grid)
        header = bool(bold[first]) and all(bold[first])
        t = Blk(pno, bounds[0], g[0], right, g[-1], kind="table", data={"rows": table_rows, "header": header}, size=15)
        t.container = cells[0].container
        out = [k for k in out if k not in cells] + [t]
    return out


def split_columns(line: Line, bounds: list[int]) -> dict[int, Line]:
    parts: dict[int, list[Run]] = {}
    idx = 0
    for r in line.runs:
        for ch in r.text:
            x = line.xs[idx] if idx < len(line.xs) else line.x0
            idx += 1
            col = 0
            for i, b in enumerate(bounds):
                if x >= b - 2:
                    col = i
            push(parts.setdefault(col, []), Run(ch, i=r.i, b=r.b, code=r.code, va=r.va, link=r.link, color=r.color))
    return {c: Line(line.x0, line.y0, line.x1, line.y1, runs) for c, runs in parts.items()}


# ------------------------------------------------------------------- nodes

class Ctx:
    def __init__(self, part: dict, registry: list):
        self.part = part
        self.num = part.get("num")
        self.counters = [0, 0, 0]
        self.registry = registry

    def node(self, n: dict, blk: Blk | None, y: float | None = None) -> dict:
        if blk is not None:
            self.registry.append((blk.page, blk.y0 if y is None else y, n, self.part["key"]))
        return n

    def heading_num(self, level: int) -> str | None:
        if self.num is None:
            return None
        i = level - 2
        self.counters[i] += 1
        for j in range(i + 1, 3):
            self.counters[j] = 0
        return ".".join(str(x) for x in [self.num, *self.counters[: i + 1]])


def kind_of(b: Blk, base_x: float) -> str:
    if b.kind != "text":
        return b.kind
    t = b.text
    if b.size >= 21 and b.bold:
        return "title"
    if b.size >= 18 and b.bold:
        return "h2"
    if b.size >= 16 and b.bold:
        return "h4" if b.color == 0x555555 else "h3"
    if b.size >= 18:
        return "subtitle"
    if b.bold and t in ("References", "Footnotes"):
        return "refhead"
    if b.bold and t in NOTE_LABELS:
        return "label"
    if b.code and b.size < 14:
        return "code"
    if b.bullet is not None:
        return "li"
    if re.match(r"^\d+\.\s", t) and ((len(b.lines) > 1 and b.lines[1].x0 - b.lines[0].x0 > 8)
                                       or (len(b.lines) == 1 and 15 < b.x0 - base_x < 35)):
        return "oli"
    if t.startswith("—") and b.x0 - base_x > 12:
        return "attrib"
    if CAPTION.match(t):
        return "caption"
    if 2.5 <= b.x0 - base_x <= 7.5 and b.size > 14:
        return "quote"
    return "p"


def centered(b: Blk, page_w: float = 612) -> bool:
    return b.x0 > 90 and abs((b.x0 + b.x1) / 2 - page_w / 2) < 18


def is_continuation(prev: Blk, b: Blk, right: float) -> bool:
    if b.page != prev.page + 1:
        return False
    last = prev.lines[-1]
    if abs(b.x0 - last.x0) > 4 and abs(b.x0 - prev.x0) > 4:
        return False
    t = last.text.replace(ZW, "").rstrip()
    if not t:
        return False
    if b.text[:1].islower():
        return True
    if not TERMINAL.search(t):
        return True
    return b.first_word_w + 4 > right - last.x1


def code_lines(blocks: list[Blk]) -> list[list[Run]]:
    out: list[list[Run]] = []
    prev = None  # (page, y0)
    for b in blocks:
        for ln in b.lines:
            if prev and prev[0] == b.page:
                out.extend([] for _ in range(max(0, int((ln.y0 - prev[1] - 12) // 16))))
            out.append([Run(r.text.replace("\xa0", " "), i=r.i, color=r.color, img=r.img) for r in ln.runs])
            prev = (b.page, ln.y0)
    return out


class Flow:
    """Turns a sequence of blocks (one container) into nested nodes."""

    def __init__(self, ctx: Ctx, base_x: float, right: float):
        self.ctx, self.base_x, self.right = ctx, base_x, right
        self.out: list[dict] = []
        self.lists: list[dict] = []
        self.last_blk: Blk | None = None
        self.last_para: dict | None = None  # node whose runs can absorb a continuation
        self.last_code: dict | None = None
        self.refs: dict | None = None
        self.pending_caption: list[Run] | None = None
        self.figure: dict | None = None
        self.inside = False
        self.last_kind: str | None = None

    # where new nodes go
    def target(self, x: float) -> list:
        while self.lists and x < self.lists[-1]["text_x"] - 5:
            self.lists.pop()
        return self.lists[-1]["node"]["items"][-1] if self.lists else self.out

    def add(self, x: float, n: dict) -> dict:
        self.target(x).append(n)
        return n

    def run(self, blocks: list[Blk]):
        for g in ([blocks] if self.inside else group_containers(blocks)):
            if g[0].container and not self.inside:
                self.container(g, self.last_blk is None or self.last_blk.page != g[0].page)
                self.last_blk = g[-1]
                self.last_para = self.last_code = self.figure = None
                continue
            for b in g:
                self.block(b, self.last_blk is None or self.last_blk.page != b.page)
        return self.out

    def container(self, blocks: list[Blk], first_on_page: bool):
        c = blocks[0].container
        typ, x0, x1 = c[0], c[3], c[4]
        prev = self.target(x0)
        if (first_on_page and prev and prev[-1]["t"] == typ and self.last_blk is not None
                and self.last_blk.container and self.last_blk.page == blocks[0].page - 1
                and kind_of(blocks[0], x0) not in ("title", "label")):
            node = prev[-1]
            flow = node["_flow"]
        else:
            node = self.ctx.node({"t": typ, "title": None, "kind": "note", "body": []}, blocks[0])
            prev.append(node)
            inner_x = min(b.x0 for b in blocks if b.kind == "text") if any(b.kind == "text" for b in blocks) else x0
            flow = Flow(self.ctx, inner_x, x1 - (inner_x - x0))
            flow.inside = True
            node["_flow"] = flow
        titles = []
        rest = []
        for b in blocks:
            k = kind_of(b, flow.base_x)
            if k == "title" and not rest:
                titles.append(b.text)
            elif k == "label" and not rest:
                node["kind"] = NOTE_LABELS[b.text]
            else:
                rest.append(b)
        if titles:
            node["title"] = " ".join(titles)
        flow.out = node["body"]
        flow.run(rest)

    def block(self, b: Blk, first_on_page: bool):
        k = kind_of(b, self.base_x)
        if k == "attrib":
            ref = self.lists[-1]["text_x"] if self.lists else self.base_x
            if b.x0 - ref <= 12:
                k = "p"  # flush text that merely starts with a dash (e.g. a list item continued on the next page)
        self._block(b, first_on_page, k)
        self.last_kind = k

    def _block(self, b: Blk, first_on_page: bool, k: str):
        ctx = self.ctx
        # front matter: a source page that ended early was a forced page break
        if (ctx.part["kind"] == "front" and first_on_page and self.last_blk is not None
                and self.last_blk.y1 < 600 and not self.inside):
            self.out.append({"t": "pagebreak"})
            self.last_para = None
        if self.refs is not None and k in ("p", "quote", "oli", "attrib", "li"):
            k = "ref" if re.match(r"^\[\d+\]", b.text) else "refcont"

        # continuation of a paragraph split by a page break
        if (first_on_page and k in ("p", "quote", "refcont") and self.last_para is not None
                and self.last_blk is not None and is_continuation(self.last_blk, b, self.right)
                and (ctx.part["kind"] != "index" or plain(self.last_para["runs"]).rstrip().endswith(","))):
            append_runs(self.last_para["runs"], join_lines(b.lines))
            self.last_blk = b
            return
        if k == "code" and self.last_code is not None and (first_on_page or b.y0 - self.last_blk.y1 < 30):
            self.last_code["_blocks"].append(b)
            self.last_code["lines"] = code_lines(self.last_code["_blocks"])
            self.last_blk = b
            return

        # one paragraph split into several blocks on the same page
        # an attribution ("—Name, …") often wraps into a second, indented block
        if (k == "p" and self.last_kind == "attrib" and self.last_para is not None and self.last_blk is not None
                and b.page == self.last_blk.page and b.y0 - self.last_blk.y1 < 6 and b.x0 >= self.last_blk.x0 - 2):
            k = "attrib"
        if (k in ("p", "subtitle", "attrib", "quote") and k == self.last_kind and self.last_para is not None and self.last_blk is not None
                and self.last_blk.kind == "text" and b.page == self.last_blk.page and -2 < b.y0 - self.last_blk.y1 < 2.5):
            append_runs(self.last_para["runs"], join_lines(b.lines))
            self.last_blk = b
            return

        self.last_para = None
        self.last_code = None
        if self.figure is not None and b.kind == "text" and b.size < 14 and centered(b) and k in ("p", "caption", "quote"):
            fig = self.figure
            cap = restyle(join_lines(b.lines), i=False)
            if fig.get("caption"):
                push(fig["caption"], Run(" "))
                fig["caption"] = restyle(fig["caption"] + cap)
            else:
                fig["caption"] = cap
            self.last_blk = b
            return
        self.figure = None

        if k in ("h2", "h3", "h4") and ctx.part["kind"] == "front":
            k = "subtitle"
        if k in ("h2", "h3", "h4"):
            self.lists.clear()
            level = int(k[1])
            n = ctx.node({"t": "h", "level": level, "runs": restyle(join_lines(b.lines), b=False), "num": ctx.heading_num(level)}, b)
            if ctx.part["kind"] == "index" and level == 3:
                n["cls"] = "letter"
                n["num"] = None
            self.out.append(n)
        elif k == "title":
            if ctx.part["kind"] != "front" and not self.out and b.page == ctx.part["pages"][0]:
                pass  # replaced by the generated chapter opener
            else:
                prev = self.out[-1] if self.out else None
                if prev and prev["t"] == "h" and prev["level"] == 1 and self.last_blk and self.last_blk.page == b.page and b.y0 - self.last_blk.y1 < 10:
                    push(prev["runs"], Run(" "))
                    prev["runs"].extend(restyle(join_lines(b.lines), b=False))
                else:
                    self.out.append(ctx.node({"t": "h", "level": 1, "runs": restyle(join_lines(b.lines), b=False), "num": None}, b))
        elif k == "refhead":
            self.lists.clear()
            if b.text == "References":
                self.out.append(ctx.node({"t": "h", "level": 2, "runs": [Run("References")], "num": None, "cls": "refs-head"}, b))
                self.refs = {"t": "refs", "items": []}
                self.out.append(self.refs)
        elif k == "ref":
            m = re.match(r"^\[(\d+)\]\s*", b.text)
            runs = join_lines(b.lines)
            # drop the leading "[n]" (it links back to the citation)
            s = plain(runs)
            cut = len(m.group(0))
            while runs and cut > 0:
                if len(runs[0].text) <= cut:
                    cut -= len(runs[0].text)
                    runs.pop(0)
                else:
                    runs[0].text = runs[0].text[cut:]
                    cut = 0
            item = ctx.node({"t": "ref", "n": int(m.group(1)), "runs": runs}, b)
            self.refs["items"].append(item)
            self.last_para = item
        elif k == "refcont":
            if self.refs["items"]:
                item = self.refs["items"][-1]
                append_runs(item["runs"], join_lines(b.lines))
                self.last_para = item
        elif k in ("li", "oli"):
            ordered = k == "oli"
            mark_x = b.bullet if not ordered else b.lines[0].x0
            text_x = b.x0 if not ordered else (b.lines[1].x0 if len(b.lines) > 1 else b.x0 + 17)
            while self.lists and mark_x < self.lists[-1]["mark_x"] - 3:
                self.lists.pop()
            runs = join_lines(b.lines)
            start = None
            if ordered:
                m = re.match(r"^(\d+)\.\s*", plain(runs))
                start = int(m.group(1))
                runs[0].text = runs[0].text[len(m.group(0)):] if len(runs[0].text) >= len(m.group(0)) else runs[0].text
            para = ctx.node({"t": "p", "runs": runs}, b)
            if self.lists and abs(mark_x - self.lists[-1]["mark_x"]) <= 3 and self.lists[-1]["node"]["ordered"] == ordered:
                self.lists[-1]["node"]["items"].append([para])
            else:
                lst = {"t": "list", "ordered": ordered, "start": start, "items": [[para]]}
                if self.lists and mark_x > self.lists[-1]["mark_x"] + 3:
                    self.lists[-1]["node"]["items"][-1].append(lst)
                else:
                    self.lists.clear()
                    self.out.append(lst)
                self.lists.append({"node": lst, "mark_x": mark_x, "text_x": text_x})
            self.last_para = para
        elif k == "code":
            n = self.add(b.x0, ctx.node({"t": "code", "lines": code_lines([b]), "_blocks": [b], "caption": self.pending_caption}, b))
            self.pending_caption = None
            self.last_code = n
        elif k == "table":
            tgt = self.target(b.x0)
            prev = tgt[-1] if tgt else None
            rows = b.data["rows"]
            if first_on_page and prev and prev["t"] == "table" and self.pending_caption is None:
                if b.data["header"] and prev["header"] and plain(sum(rows[0], [])) == plain(sum(prev["rows"][0], [])):
                    rows = rows[1:]
                prev["rows"].extend(rows)
            else:
                tgt.append(ctx.node({"t": "table", "rows": rows, "header": b.data["header"], "caption": self.pending_caption}, b))
            self.pending_caption = None
        elif k == "image":
            self.lists.clear()
            fig = ctx.node({"t": "figure", "src": b.data["src"], "w": b.data["w"], "h": b.data["h"], "caption": None}, b)
            self.out.append(fig)
            self.figure = fig
        elif k == "caption":
            runs = restyle(join_lines(b.lines), i=False)
            if b.text.startswith("Figure") and self.out and self.out[-1]["t"] == "figure":
                self.out[-1]["caption"] = runs
                self.figure = self.out[-1]
            else:
                self.pending_caption = runs
        elif k == "quote":
            tgt = self.target(b.x0)
            para = ctx.node({"t": "p", "runs": join_lines(b.lines)}, b)
            if tgt and tgt[-1]["t"] == "quote" and not tgt[-1]["attrib"]:
                tgt[-1]["paras"].append(para)
            else:
                tgt.append({"t": "quote", "paras": [para], "attrib": None})
            self.last_para = para
        elif k == "attrib":
            tgt = self.target(b.x0)
            runs = join_lines(b.lines)
            if tgt and tgt[-1]["t"] == "quote" and not tgt[-1]["attrib"]:
                tgt[-1]["attrib"] = runs
            else:
                tgt.append({"t": "p", "runs": runs, "cls": "attrib"})
            self.last_para = {"runs": runs}
        else:  # paragraph (also subtitle / stray labels)
            tgt = self.target(b.x0)
            ref_x = self.lists[-1]["text_x"] if self.lists else self.base_x
            indent = max(0, round((b.x0 - ref_x) / 21))
            cls = None
            if k == "subtitle":
                cls = "subtitle"
            elif centered(b) and ctx.part["kind"] == "front":
                cls = "center"
            elif indent:
                cls = f"indent{min(indent, 3)}"
                prev = tgt[-1] if tgt else None
                if (prev and prev["t"] == "p" and not prev.get("cls") and len(plain(prev["runs"])) < 70
                        and not TERMINAL.search(plain(prev["runs"]))):
                    prev["cls"] = "term"
            para = ctx.node({"t": "p", "runs": join_lines(b.lines), "cls": cls}, b)
            tgt.append(para)
            self.last_para = para
        self.last_blk = b


def group_containers(blocks: list[Blk]) -> list[list[Blk]]:
    groups: list[list[Blk]] = []
    for b in blocks:
        key = b.container[:3] if b.container else None
        if groups and (groups[-1][0].container[:3] if groups[-1][0].container else None) == key and key is not None:
            groups[-1].append(b)
        elif groups and key is None and groups[-1][0].container is None:
            groups[-1].append(b)
        else:
            groups.append([b])
    return groups


# ------------------------------------------------------------------- parts

def plan_parts(doc: pdftext.Document) -> list[dict]:
    toc = [t[:3] for t in pdftext.toc(doc) if t[0] == 1]
    parts: list[dict] = []
    first = toc[0][2] - 1 if toc else 0
    if any(t == raw.FPDF_PAGEOBJ_IMAGE for _, t, _ in pdftext.page_objects(doc[0])):
        parts.append({"key": "cover", "kind": "cover", "title": "Cover", "pages": [0, 0]})
    if first > 1:
        parts.append({"key": "front", "kind": "front", "title": "Front Matter", "pages": [1, first - 1]})
    seen_chapter = False
    for i, (_, title, p) in enumerate(toc):
        start = p - 1
        end = (toc[i + 1][2] - 2) if i + 1 < len(toc) else doc.page_count - 1
        m = re.match(r"^(\d+)\.\s+(.*)$", title)
        if m:
            seen_chapter = True
            parts.append({"key": f"ch{int(m.group(1)):02d}", "kind": "chapter", "num": int(m.group(1)),
                          "title": m.group(2), "pages": [start, end]})
        else:
            kind = "index" if title.strip().lower() == "index" else ("back" if seen_chapter else "preface")
            parts.append({"key": norm(title)[:20] or f"part{i}", "kind": kind, "title": title, "pages": [start, end]})
    return parts


# ---------------------------------------------------------------- emitting

class Emitter:
    def __init__(self, targets: dict):
        self.targets = targets  # link tuple -> (node, part_key)
        # callout markers (images of ❶❷…) are numbered in order; each code block starts a new series
        # for the markers inside it and for the explanation that follows it
        self.callout = {"code": 0, "text": 0}
        self.in_code = False

    def callout_glyph(self) -> str:
        key = "code" if self.in_code else "text"
        self.callout[key] += 1
        n = self.callout[key]
        ch = chr(0x2775 + n) if n <= 10 else chr(0x24EB + n - 11) if n <= 20 else f"({n})"
        return f'<span class="callout">{ch}</span>'

    def runs(self, runs: list[Run], code_colors: bool = False) -> str:
        out = []
        i = 0
        while i < len(runs):
            link = runs[i].link
            j = i
            while j < len(runs) and runs[j].link == link:
                j += 1
            inner = "".join(self.style(r, code_colors) for r in runs[i:j])
            out.append(self.wrap_link(link, inner, plain(runs[i:j])))
            i = j
        s = "".join(out)
        # citation brackets → superscript
        s = re.sub(r"\s?\[((?:<a class=\"cite\"[^>]*>[^<]*</a>(?:,\s*|–)?)+)\]", r'<sup class="cite">[\1]</sup>', s)
        return s

    def style(self, r: Run, code_colors: bool) -> str:
        if r.img:
            return self.callout_glyph()
        if not r.text:
            return ""
        t = html.escape(r.text, quote=False)
        if code_colors:
            return f'<span style="color:#{r.color:06x}">{t}</span>' if r.color else t
        if r.code:
            t = f"<code>{t}</code>"
        if r.i:
            t = f"<em>{t}</em>"
        if r.b:
            t = f"<strong>{t}</strong>"
        if r.va:
            t = f"<{r.va}>{t}</{r.va}>"
        return t

    def wrap_link(self, link, inner: str, text: str) -> str:
        if not link:
            return inner
        if link[0] == "uri":
            return f'<a class="ext" href="{html.escape(link[1])}">{inner}</a>'
        hit = self.targets.get((link, text.strip()))
        if not hit:
            return inner
        node, part = hit
        nid = new_id(node)
        cls = "cite" if node["t"] == "ref" else "xref"
        if self.index_mode:
            cls = "ixref"
        prefix = ""
        if node["t"] == "h" and node.get("num") and text.strip().startswith("“"):
            prefix = f'<span class="sec">§{node["num"]}</span> '
        return f'<a class="{cls}" href="#{nid}" data-part="{part}">{prefix}{inner}</a>'

    index_mode = False

    def nodes(self, nodes: list[dict]) -> str:
        return "".join(self.node(n) for n in nodes)

    def node(self, n: dict) -> str:
        t = n["t"]
        idattr = f' id="{n["id"]}"' if "id" in n else ""
        if t == "h":
            lvl = n["level"]
            num = f'<span class="num">{n["num"]}</span> ' if n.get("num") else ""
            cls = f' class="{n["cls"]}"' if n.get("cls") else ""
            return f"<h{lvl}{idattr}{cls}>{num}{self.runs(n['runs'])}</h{lvl}>\n"
        if t == "p":
            cls = f' class="{n["cls"]}"' if n.get("cls") else ""
            return f"<p{idattr}{cls}>{self.runs(n['runs'])}</p>\n"
        if t == "pagebreak":
            return '<div class="pagebreak"></div>\n'
        if t == "quote":
            body = self.nodes(n["paras"])
            if n["attrib"]:
                body += f'<p class="attrib">{self.runs(n["attrib"])}</p>'
            return f"<blockquote>{body}</blockquote>\n"
        if t == "list":
            tag = "ol" if n["ordered"] else "ul"
            start = f' start="{n["start"]}"' if n["ordered"] and n.get("start", 1) != 1 else ""
            items = "".join(f"<li>{self.nodes(it)}</li>" for it in n["items"])
            return f"<{tag}{start}>{items}</{tag}>\n"
        if t == "code":
            cap = f'<div class="caption">{self.caption(n["caption"])}</div>' if n.get("caption") else ""
            self.callout = {"code": 0, "text": 0}
            self.in_code = True
            # one block per line so the paginator can break long listings between lines
            body = "".join(f'<span class="ln">{self.runs(l, code_colors=True)}</span>' for l in n["lines"])
            self.in_code = False
            return f'<div class="example"{idattr}>{cap}<pre><code>{body}</code></pre></div>\n'
        if t == "table":
            rows = n["rows"]
            head, body = (rows[:1], rows[1:]) if n["header"] else ([], rows)
            th = "".join(f"<tr>{''.join(f'<th>{self.runs(restyle(c, b=False))}</th>' for c in r)}</tr>" for r in head)
            tb = "".join(f"<tr>{''.join(f'<td>{self.runs(c)}</td>' for c in r)}</tr>" for r in body)
            cap = f"<figcaption>{self.caption(n['caption'])}</figcaption>" if n.get("caption") else ""
            return f'<figure class="table"{idattr}>{cap}<table><thead>{th}</thead><tbody>{tb}</tbody></table></figure>\n'
        if t == "figure":
            pct = min(100, round(n["w"] / 458 * 100))
            cap = f"<figcaption>{self.caption(n['caption'])}</figcaption>" if n.get("caption") else ""
            return f'<figure class="fig"{idattr}><img src="{n["src"]}" style="width:{pct}%" alt=""/>{cap}</figure>\n'
        if t == "sidebar":
            title = f"<h5>{html.escape(n['title'])}</h5>" if n.get("title") else ""
            return f'<aside class="sidebar"{idattr}>{title}{self.nodes(n["body"])}</aside>\n'
        if t == "note":
            return f'<aside class="note note-{n["kind"]}"{idattr}><div class="note-body">{self.nodes(n["body"])}</div></aside>\n'
        if t == "refs":
            items = "".join(f'<li id="{new_id(it)}" value="{it["n"]}">{self.runs(it["runs"])}</li>' for it in n["items"])
            return f'<ol class="refs">{items}</ol>\n'
        return ""

    def caption(self, runs: list[Run]) -> str:
        s = self.runs(runs)
        return re.sub(r"^((?:Figure|Table|Example)\s[\dA-Z]+-\d+\.)", r'<b class="label">\1</b>', s)


# ------------------------------------------------------------- resolution

def resolve_links(parts: list[dict], registry: list) -> dict:
    by_page: dict[int, list] = defaultdict(list)
    headings: dict[str, list] = defaultdict(list)
    labels: dict[str, tuple] = {}
    chapter_start: dict[int, tuple] = {}
    for page, y, node, key in registry:
        by_page[page].append((y, node, key))
        if node["t"] == "h":
            headings[norm(plain(node["runs"]))].append((page, node, key))
        if node["t"] == "sidebar" and node.get("title"):
            headings[norm(node["title"])].append((page, node, key))
        cap = node.get("caption") if node["t"] in ("figure", "table", "code") else None
        if cap:
            m = CAPTION.match(plain(cap).replace("\xa0", " "))
            if m:
                labels[label_key(m.group(0))] = (node, key)
    for p in parts:
        if p.get("opener"):
            chapter_start[p.get("num")] = (p["opener"], p["key"])
    for v in by_page.values():
        v.sort(key=lambda t: t[0])

    targets: dict = {}

    def walk_runs(runs):
        i = 0
        while i < len(runs):
            link = runs[i].link
            j = i
            while j < len(runs) and runs[j].link == link:
                j += 1
            if link and link[0] == "goto":
                text = plain(runs[i:j]).strip()
                hit = resolve_one(link, text)
                if hit:
                    targets[(link, text)] = hit
            i = j

    def resolve_one(link, text):
        page, y = link[1], link[2]
        t = text.strip().strip("“”\"").rstrip(".,")
        if re.fullmatch(r"\d+", t):
            for pg in (page, page - 1, page + 1):
                for _, node, key in by_page.get(pg, []):
                    if node["t"] == "ref" and node["n"] == int(t):
                        return node, key
        m = re.match(r"^(Figure|Table|Example)\s*([\dA-Z]+-\d+)", t.replace("\xa0", " "))
        if m and label_key(m.group(0)) in labels:
            return labels[label_key(m.group(0))]
        m = re.fullmatch(r"Chapter\s*(\d+)", t.replace("\xa0", " "))
        if m and int(m.group(1)) in chapter_start:
            return chapter_start[int(m.group(1))]
        cands = headings.get(norm(t), [])
        if cands:
            near = [c for c in cands if abs(c[0] - page) <= 1]
            page_, node, key = (near or cands)[0]
            return node, key
        # fallback: first anchorable thing on the target page
        for _, node, key in by_page.get(page, []):
            if node["t"] in ("h", "p", "figure", "table", "code", "sidebar", "note", "ref"):
                return node, key
        return None

    def walk(nodes):
        for n in nodes:
            for key in ("runs", "caption", "attrib"):
                if n.get(key):
                    walk_runs(n[key])
            if n["t"] == "quote":
                walk(n["paras"])
            if n["t"] == "list":
                for it in n["items"]:
                    walk(it)
            if n["t"] in ("sidebar", "note"):
                walk(n["body"])
            if n["t"] == "refs":
                walk(n["items"])
            if n["t"] == "table":
                for r in n["rows"]:
                    for c in r:
                        walk_runs(c)

    for p in parts:
        walk(p.get("nodes", []))
    return targets


# --------------------------------------------------------------------- main

def convert(pdf_path: str | Path, out_dir: str | Path, progress=lambda pct, msg, vars=None: None) -> dict:
    pdf_path, out_dir = Path(pdf_path), Path(out_dir)
    img_dir = out_dir / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "parts").mkdir(exist_ok=True)
    doc = pdftext.Document(pdf_path)

    parts = plan_parts(doc)
    pages: dict[int, list[Blk]] = {}
    for pno in range(doc.page_count):
        pages[pno] = read_page(doc, pno, img_dir)
        if pno % 10 == 0:
            progress(pno / doc.page_count * 0.8, "페이지 분석 중 {page}/{total}", {"page": pno + 1, "total": doc.page_count})

    registry: list = []
    for part in parts:
        a, b = part["pages"]
        if part["kind"] == "cover":
            img = next((blk for blk in pages[0] if blk.kind == "image"), None)
            part["cover"] = img.data["src"] if img else None
            part["nodes"] = []
            continue
        blocks = [blk for p in range(a, b + 1) for blk in pages[p]]
        ctx = Ctx(part, registry)
        opener = {"t": "opener"}
        part["opener"] = opener
        registry.append((a, -1, opener, part["key"]))
        part["nodes"] = Flow(ctx, 77, 612 - 77).run(blocks)
    progress(0.85, "링크 연결 중")

    targets = resolve_links(parts, registry)
    for node, _ in targets.values():
        new_id(node)
    em = Emitter(targets)
    meta_parts = []
    for part in parts:
        em.index_mode = part["kind"] == "index"
        heads = collect_headings(part["nodes"])
        oid = new_id(part["opener"]) if part.get("opener") else None
        body = em.nodes(part["nodes"])
        (out_dir / "parts" / f"{part['key']}.html").write_text(body, encoding="utf-8")
        meta_parts.append({k: part[k] for k in ("key", "kind", "title") if k in part}
                          | {"num": part.get("num"), "cover": part.get("cover"), "opener_id": oid,
                             "headings": heads, "src_pages": part["pages"]})
    # generated table of contents goes right after the preface (or front matter)
    at = max((i for i, p in enumerate(meta_parts) if p["kind"] in ("front", "preface")), default=0) + 1
    meta_parts.insert(at, {"key": "toc", "kind": "toc", "title": "Contents", "num": None, "headings": []})
    book = {
        "title": doc.metadata.get("title") or pdf_path.stem,
        "author": doc.metadata.get("author") or "",
        "parts": meta_parts,
    }
    (out_dir / "book.json").write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")
    progress(1.0, "추출 완료")
    return book


def collect_headings(nodes: list[dict]) -> list[dict]:
    out = []
    for n in nodes:
        if n["t"] == "h" and n["level"] in (2, 3) and n.get("cls") != "letter":
            new_id(n)
            out.append({"id": n["id"], "level": n["level"], "num": n.get("num"), "text": plain(n["runs"])})
    return out


if __name__ == "__main__":
    convert(sys.argv[1], sys.argv[2], lambda p, m: print(f"{p:5.0%} {m}", file=sys.stderr))
