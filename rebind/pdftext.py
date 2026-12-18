"""Reading PDF pages with pypdfium2, in the shapes the extractors were written for.

`text_blocks` rebuilds the blocks > lines > spans > chars structure of PyMuPDF's
page.get_text("rawdict") from pdfium's characters. Characters are put back in
content-stream order and grouped into lines and blocks with MuPDF's rules
(source/fitz/stext-device.c), so the extractors see the same blocks as before.
That per-character work is done by the rebind_native extension (native/src/lib.rs).
"""
from __future__ import annotations

import ctypes
import io
import math
import unicodedata

import pypdfium2 as pdfium
import pypdfium2.raw as raw
import rebind_native

# span flags, as PyMuPDF reports them
SUPERSCRIPT, ITALIC, SERIFED, MONOSPACED, BOLD = 1, 2, 4, 8, 16

_vp = ctypes.c_void_p


def _addr(handle) -> int:
    return ctypes.cast(handle, _vp).value or 0


class Fonts:
    """Name, flags and ascender/descender of every font, as MuPDF reports them."""

    def __init__(self):
        self.cache: dict[int, tuple] = {}
        self.native = rebind_native.TextLayer(NATIVE, unicodedata.category)  # text object styles seen
        self.buf = ctypes.create_string_buffer(256)
        self.f = ctypes.c_float()

    def __call__(self, key: int) -> tuple:
        info = self.cache.get(key)
        if info is None:
            font = ctypes.cast(key, raw.FPDF_FONT)
            n = raw.FPDFFont_GetBaseFontName(font, self.buf, 256)
            name = self.buf.raw[:max(0, n - 1)].decode("latin-1") if n else ""
            asc = desc = None  # Type3: MuPDF uses the FontBBox, which the native layer reads off a character
            if not name:
                name = f"Type3 ({len(self.cache)})"  # Type3 fonts have no name; MuPDF numbers them too
            else:
                raw.FPDFFont_GetAscent(font, 1000, self.f)
                asc = self.f.value / 1000
                raw.FPDFFont_GetDescent(font, 1000, self.f)
                desc = -abs(self.f.value / 1000)
                if asc <= 0 or asc > 8 or desc < -3:
                    asc, desc = 0.8, -0.2
            flags = self.style(font, name)
            # MuPDF keeps 31 bytes of the name; PyMuPDF drops a subset prefix ("ABCDEF+")
            name = name[:31]
            if len(name) > 7 and name[6] == "+":
                name = name[7:]
            info = self.cache[key] = (name, flags, asc, desc)
        return info

    def style(self, font, name: str) -> int:
        """Italic/serif/monospace/bold the way FreeType sees the embedded font file, as MuPDF does."""
        fd = raw.FPDFFont_GetFlags(font)
        n = ctypes.c_ulong()
        raw.FPDFFont_GetFontData(font, None, 0, n)
        buf = (ctypes.c_ubyte * n.value)()
        raw.FPDFFont_GetFontData(font, buf, n.value, n)
        data = bytes(buf)
        italic, serif, mono, bold = fd & 64, fd & 2, fd & 1, fd & (1 << 18)
        if data[:4] in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
            tables = {data[12 + 16 * i:16 + 16 * i]: int.from_bytes(data[20 + 16 * i:24 + 16 * i], "big")
                      for i in range(int.from_bytes(data[4:6], "big"))}
            os2, head, post = tables.get(b"OS/2"), tables.get(b"head"), tables.get(b"post")
            if os2 is not None:
                sel = int.from_bytes(data[os2 + 62:os2 + 64], "big")
                italic, bold = sel & 0x201, sel & 32
                serif = not int.from_bytes(data[os2 + 30:os2 + 32], "big") & 2048
            elif head is not None:
                mac = int.from_bytes(data[head + 44:head + 46], "big")
                italic, bold, serif = mac & 2, mac & 1, True
            mono = post is not None and int.from_bytes(data[post + 12:post + 16], "big") != 0
        elif data:
            serif = True
        italic = italic or "Italic" in name or "Oblique" in name
        bold = bold or "Bold" in name or "Semibold" in name
        return (ITALIC if italic else 0) | (SERIFED if serif else 0) | (MONOSPACED if mono else 0) | (BOLD if bold else 0)


def page_box(page: pdfium.PdfPage) -> tuple[float, float, float, float]:
    """(left, top, width, height) of the visible page, in PDF units."""
    l, b, r, t = page.get_cropbox()
    return l, t, r - l, t - b


def _proto(fn, restype, *argtypes):
    """The same pdfium function, taking and returning plain addresses (much cheaper per call)."""
    return ctypes.CFUNCTYPE(restype, *argtypes)(ctypes.cast(fn, _vp).value)


_P, _I = ctypes.c_void_p, ctypes.c_int
_obj_mode = _proto(raw.FPDFTextObj_GetTextRenderMode, _I, _P)

# the pdfium functions the native layer calls (the same library pypdfium2 loaded)
NATIVE = rebind_native.Api({name: ctypes.cast(getattr(raw, name), _vp).value for name in (
    "FPDFText_CountChars", "FPDFText_GetUnicode", "FPDFText_GetTextObject", "FPDFText_GetCharOrigin",
    "FPDFText_GetLooseCharBox", "FPDFText_GetMatrix", "FPDFText_GetCharBox", "FPDFTextObj_GetFont",
    "FPDFTextObj_GetFontSize", "FPDFTextObj_GetTextRenderMode", "FPDFPageObj_GetFillColor",
    "FPDFPageObj_GetStrokeColor", "FPDFPageObj_GetBounds", "FPDFPageObj_GetMatrix")})


def _obj(h: int):
    return ctypes.cast(h, raw.FPDF_PAGEOBJECT)


def _matrix_of(o: int) -> tuple:
    m = raw.FS_MATRIX()
    raw.FPDFPageObj_GetMatrix(_obj(o), m)
    return m.a, m.b, m.c, m.d, m.e, m.f


def _bounds(o, form=None) -> tuple[float, float, float, float]:
    """An object's bounds in PDF page space (objects inside a form XObject report form space)."""
    l, b, r, t = (ctypes.c_float() for _ in range(4))
    raw.FPDFPageObj_GetBounds(_obj(o), l, b, r, t)
    x0, y0, x1, y1 = l.value, b.value, r.value, t.value
    if form:
        a, b_, c, d, e, f = form
        pts = [(a * x + c * y + e, b_ * x + d * y + f) for x in (x0, x1) for y in (y0, y1)]
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    return x0, y0, x1, y1


def scanned(page: pdfium.PdfPage, objs: list) -> bool:
    """Whether the page is a scan: a raster image covering most of it, and any text on it drawn
    invisibly over it (render modes 3 and 7: an OCR layer)."""
    L, T, W, H = page_box(page)
    cover, hidden = 0.0, False
    for o, t, form in objs:
        if t == raw.FPDF_PAGEOBJ_TEXT:
            if _obj_mode(o) not in (3, 7):
                return False
            hidden = True
        if t == raw.FPDF_PAGEOBJ_IMAGE:
            x0, y0, x1, y1 = _bounds(o, form)
            w, h = min(x1 - L, W) - max(x0 - L, 0), min(T - y0, H) - max(T - y1, 0)
            if w > 0 and h > 0:
                cover = max(cover, w * h / (W * H))
    return hidden and cover >= 0.85


def _compose(m, n):
    """m then n (PDF row-vector convention)."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F


_page_object = _proto(raw.FPDFPage_GetObject, _P, _P, _I)
_form_object = _proto(raw.FPDFFormObj_GetObject, _P, _P, ctypes.c_ulong)
_form_count = _proto(raw.FPDFFormObj_CountObjects, _I, _P)
_obj_type = _proto(raw.FPDFPageObj_GetType, _I, _P)


def page_objects(page: pdfium.PdfPage) -> list[tuple]:
    """Every page object in content-stream order, descending into form XObjects:
    (address, type, matrix of the enclosing forms or None)."""
    out = []

    def walk(get, parent, n, form):
        for i in range(n):
            o = get(parent, i)
            t = _obj_type(o)
            out.append((o, t, form))
            if t == raw.FPDF_PAGEOBJ_FORM:
                inner = _matrix_of(o) if form is None else _compose(_matrix_of(o), form)
                walk(_form_object, o, _form_count(o), inner)

    walk(_page_object, _addr(page.raw), raw.FPDFPage_CountObjects(page.raw), None)
    return out


def text_blocks(page: pdfium.PdfPage, fonts: Fonts, objs: list | None = None, textpage=None,
                images: bool = False) -> list[dict]:
    """The page's blocks like PyMuPDF's page.get_text("rawdict")["blocks"] (coordinates from the top
    left of the page). Text blocks carry spans with both "text" and "chars"; with images=True, image
    blocks carry the image file as "image" and its type as "ext"."""
    box = page_box(page)
    L, T, W, H = box
    objs = page_objects(page) if objs is None else objs
    textpage = textpage or page.get_textpage()
    pics = []
    for k, (o, t, form) in enumerate(objs):
        if t == raw.FPDF_PAGEOBJ_IMAGE:
            x0, y0, x1, y1 = _bounds(o, form)
            r = (max(x0 - L, 0), max(T - y1, 0), min(x1 - L, W), min(T - y0, H))
            if r[2] > r[0] and r[3] > r[1]:
                pics.append((k, r, o))
    out = fonts.native.blocks(fonts, _addr(textpage.raw), [(o, t) for o, t, _ in objs], box, pics)
    for blk in out:
        if blk["type"] == 1:
            o = blk.pop("obj")
            if images:
                blk["image"], blk["ext"] = image_data(o)
    return out


def italic_index(textpage: pdfium.PdfTextPage, height: float):
    """A test for synthetic italics at a point (cx, cy): they are drawn with a skewed text matrix,
    which pdfium exposes per char."""
    return rebind_native.ItalicIndex(NATIVE, _addr(textpage.raw), height)


def link_index(links: list[tuple]):
    """A function of (x, y) giving the target of the first (Rect, target) link whose rect, grown by 1, holds it."""
    return rebind_native.LinkIndex([(r.x0, r.y0, r.x1, r.y1, target) for r, target in links])


# ---------------------------------------------------------------- geometry, links, outline, vectors, images

class Rect:
    """The few PyMuPDF Rect operations the extractors use (top-down page coordinates)."""

    __slots__ = ("x0", "y0", "x1", "y1")

    def __init__(self, x0, y0=None, x1=None, y1=None):
        if y0 is None:
            x0, y0, x1, y1 = x0
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    def __getitem__(self, i):
        return (self.x0, self.y0, self.x1, self.y1)[i]

    @property
    def width(self):
        return max(0, self.x1 - self.x0)

    @property
    def height(self):
        return max(0, self.y1 - self.y0)

    @property
    def is_empty(self):
        return self.x0 >= self.x1 or self.y0 >= self.y1

    def get_area(self):
        return self.width * self.height

    def __and__(self, r):
        return Rect(max(self.x0, r[0]), max(self.y0, r[1]), min(self.x1, r[2]), min(self.y1, r[3]))

    def __or__(self, r):
        if not (r[0] <= r[2] and r[1] <= r[3]):
            return Rect(self)
        if not (self.x0 <= self.x1 and self.y0 <= self.y1):
            return Rect(r)
        return Rect(min(self.x0, r[0]), min(self.y0, r[1]), max(self.x1, r[2]), max(self.y1, r[3]))

    def __add__(self, d):
        return Rect(self.x0 + d[0], self.y0 + d[1], self.x1 + d[2], self.y1 + d[3])

    def intersects(self, r):
        r = Rect(r)
        return not self.is_empty and not r.is_empty and self.x0 < r.x1 and r.x0 < self.x1 and self.y0 < r.y1 and r.y0 < self.y1

    def __contains__(self, p):
        return self.x0 <= p[0] < self.x1 and self.y0 <= p[1] < self.y1


class Document:
    """An open PDF for the extractors: pages, fonts, and text blocks kept for a second look."""

    def __init__(self, path):
        self.pdf = pdfium.PdfDocument(str(path))
        self.page_count = len(self.pdf)
        self.metadata = {k.lower(): v for k, v in self.pdf.get_metadata_dict().items()}  # PyMuPDF's keys
        self.fonts = Fonts()
        self.kept: dict[int, list] = {}
        self.tops: dict[int, float] = {}  # page top (y in PDF space) by page index, for link targets
        self._page = (-1, None, None)  # the last page asked for: index, page, its objects

    def __getitem__(self, pno: int) -> pdfium.PdfPage:
        if self._page[0] != pno:  # loading a page is not cheap; callers ask for the same one in turn
            self._page = (pno, self.pdf[pno], None)
        return self._page[1]

    def objects(self, pno: int) -> list:
        """page_objects() of a page."""
        page = self[pno]
        if self._page[2] is None:
            self._page = (pno, page, page_objects(page))
        return self._page[2]

    def blocks(self, pno: int, keep: bool = False) -> list[dict]:
        """Text blocks of a page (dict/rawdict style); keep=True holds them for the next call."""
        blocks = self.kept.pop(pno, None) or text_blocks(self[pno], self.fonts, self.objects(pno))
        if keep:
            self.kept[pno] = blocks
        return blocks

    def text(self, pno: int) -> str:
        """Plain text of a page (like PyMuPDF's page.get_text())."""
        return self[pno].get_textpage().get_text_range()


def _dest(doc: Document, dest) -> tuple[int, float]:
    """(page index or -1, y of the target from the top of its page, 0 if it has none)."""
    pno = raw.FPDFDest_GetDestPageIndex(doc.pdf.raw, dest)
    if pno < 0:
        return -1, 0
    hx, hy, hz = (ctypes.c_int() for _ in range(3))
    x, y, z = (ctypes.c_float() for _ in range(3))
    raw.FPDFDest_GetLocationInPage(dest, hx, hy, hz, x, y, z)
    if not hy.value:
        return pno, 0
    if pno not in doc.tops:
        doc.tops[pno] = page_box(doc.pdf[pno])[1]
    return pno, doc.tops[pno] - y.value


def links(doc: Document, page: pdfium.PdfPage) -> list[dict]:
    """Link annotations: {"from": Rect, "kind": "uri", "uri"} or {"from", "kind": "goto", "page", "y"}."""
    pdf = doc.pdf
    L, T, _, _ = page_box(page)
    out = []
    pos = ctypes.c_int(0)
    link = raw.FPDF_LINK()
    rf = raw.FS_RECTF()
    while raw.FPDFLink_Enumerate(page.raw, pos, link):
        if not raw.FPDFLink_GetAnnotRect(link, rf):
            continue
        r = Rect(min(rf.left, rf.right) - L, T - max(rf.top, rf.bottom), max(rf.left, rf.right) - L, T - min(rf.top, rf.bottom))
        dest = raw.FPDFLink_GetDest(pdf.raw, link)
        if not dest:
            action = raw.FPDFLink_GetAction(link)
            kind = raw.FPDFAction_GetType(action) if action else 0
            if kind == raw.PDFACTION_URI:
                n = raw.FPDFAction_GetURIPath(pdf.raw, action, None, 0)
                buf = ctypes.create_string_buffer(n)
                raw.FPDFAction_GetURIPath(pdf.raw, action, buf, n)
                out.append({"from": r, "kind": "uri", "uri": buf.value.decode("utf-8", "replace")})
                continue
            if kind != raw.PDFACTION_GOTO:
                continue
            dest = raw.FPDFAction_GetDest(pdf.raw, action)
            if not dest:
                continue
        pno, y = _dest(doc, dest)
        out.append({"from": r, "kind": "goto", "page": pno, "y": y})
    return out


def toc(doc: Document) -> list[list]:
    """Outline entries [level (from 1), title, page number (from 1, -1 if none), y from the page top]."""
    pdf = doc.pdf
    out = []
    for bm in pdf.get_toc():
        dest = raw.FPDFBookmark_GetDest(pdf.raw, bm.raw)
        if not dest:
            action = raw.FPDFBookmark_GetAction(bm.raw)
            if action and raw.FPDFAction_GetType(action) == raw.PDFACTION_GOTO:
                dest = raw.FPDFAction_GetDest(pdf.raw, action)
        pno, y = _dest(doc, dest) if dest else (-1, 0)
        out.append([bm.level + 1, bm.get_title(), pno + 1 if pno >= 0 else -1, y])
    return out


def drawings(page: pdfium.PdfPage, objs: list | None = None) -> list[dict]:
    """Filled or stroked paths like PyMuPDF's page.get_drawings(): {"rect", "fill", "color", "items"},
    with items ("l", p, q), ("c", p, c1, c2, q), ("re", Rect, orientation) or ("qu", corners)."""
    L, T, _, _ = page_box(page)
    objs = page_objects(page) if objs is None else objs
    fm, st = ctypes.c_int(), ctypes.c_int()
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    out = []
    for o, t, form in objs:
        if t != raw.FPDF_PAGEOBJ_PATH:
            continue
        po = _obj(o)
        raw.FPDFPath_GetDrawMode(po, fm, st)
        if not fm.value and not st.value:
            continue
        segs = _segments(o, form, L, T)
        fill = stroke = None
        if fm.value:
            raw.FPDFPageObj_GetFillColor(po, r, g, b, a)
            fill = (r.value / 255, g.value / 255, b.value / 255)
        if st.value:
            raw.FPDFPageObj_GetStrokeColor(po, r, g, b, a)
            stroke = (r.value / 255, g.value / 255, b.value / 255)
        # PyMuPDF traces the fill and the stroke separately and merges them when their items agree
        traced = [(_path_items(segs, quads=False), fill, None)] if fill else []
        if stroke:
            items = _path_items(segs, quads=True)
            if traced and traced[0][0][0] == items[0]:
                traced[0] = (traced[0][0], fill, stroke)
            else:
                traced.append((items, None, stroke))
        for (items, rect), f, s in traced:
            if items:
                out.append({"items": items, "rect": rect, "fill": f, "color": s})
    return out


def _segments(o: int, form, L: float, T: float) -> list[tuple]:
    """A path object's segments in page space from the top left: (type, x, y, closes)."""
    po = _obj(o)
    m = _matrix_of(o)
    if form:
        m = _compose(m, form)
    ma, mb, mc, md, me, mf = m
    x, y = ctypes.c_float(), ctypes.c_float()
    segs = []
    for i in range(raw.FPDFPath_CountSegments(po)):
        s = raw.FPDFPath_GetPathSegment(po, i)
        raw.FPDFPathSegment_GetPoint(s, x, y)
        px, py = x.value, y.value
        segs.append((raw.FPDFPathSegment_GetType(s), ma * px + mc * py + me - L,
                     T - (mb * px + md * py + mf), raw.FPDFPathSegment_GetClose(s)))
    return segs


def path_edges(page: pdfium.PdfPage, objs: list | None = None) -> list[dict]:
    """The page's painted paths as pdfplumber's page.edges, for its table finder: pdfminer's
    lines, rectangles and curves (pdfminer.converter.PDFLayoutAnalyzer.paint_path) cut into edges
    (pdfplumber.utils.obj_to_edges), coordinates from the top left of the page."""
    L, T, _, _ = page_box(page)
    objs = page_objects(page) if objs is None else objs
    fm, st = ctypes.c_int(), ctypes.c_int()
    edges = []

    def edge(kind, x0, top, x1, bottom, orientation):
        edges.append({"object_type": kind, "x0": x0, "x1": x1, "top": top, "bottom": bottom, "doctop": top,
                      "width": x1 - x0, "height": bottom - top, "orientation": orientation})

    def paint(shape: str, pts: list):
        if len(shape) > 3 and shape[-2:] == "lh" and pts[-2] == pts[0]:
            shape, pts = shape[:-2] + "h", pts[:-1]
        if shape in ("mlh", "ml"):
            (ax, ay), (bx, by) = pts[0], pts[1]
            top, bottom = min(ay, by), max(ay, by)
            edge("line", min(ax, bx), top, max(ax, bx), bottom, "h" if top == bottom else "v")
            return
        if shape in ("mlllh", "mllll"):
            (x0, y0), (x1, y1), (x2, y2), (x3, y3), _ = pts
            if pts[0] == pts[4] and ((x0 == x1 and y1 == y2 and x2 == x3 and y3 == y0)
                                     or (y0 == y1 and x1 == x2 and y2 == y3 and x3 == x0)):
                l, r, t, b = min(x0, x2), max(x0, x2), min(y0, y2), max(y0, y2)
                edge("rect_edge", l, t, r, t, "h")
                edge("rect_edge", l, b, r, b, "h")
                edge("rect_edge", l, t, l, b, "v")
                edge("rect_edge", r, t, r, b, "v")
                return
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            edge("curve_edge", min(ax, bx), min(ay, by), max(ax, bx), max(ay, by),
                 "v" if ax == bx else "h" if ay == by else None)

    for o, t, form in objs:
        if t != raw.FPDF_PAGEOBJ_PATH:
            continue
        raw.FPDFPath_GetDrawMode(_obj(o), fm, st)
        if not fm.value and not st.value:
            continue
        # pdfminer paints each subpath on its own; a Bezier ends at its third point, "h" at the start
        shape, pts, start, skip = "", [], None, 0
        for kind, px, py, closes in _segments(o, form, L, T):
            if skip:
                skip -= 1
                if skip:
                    continue
            elif kind == raw.FPDF_SEGMENT_MOVETO:
                if shape:
                    paint(shape, pts)
                shape, pts, start = "m", [(px, py)], (px, py)
                continue
            elif kind == raw.FPDF_SEGMENT_BEZIERTO:
                skip = 2
                continue
            if not shape:
                continue
            shape += "c" if kind == raw.FPDF_SEGMENT_BEZIERTO else "l"
            pts.append((px, py))
            if closes:
                shape += "h"
                pts.append(start)
        if shape:
            paint(shape, pts)
    return edges


def _path_items(segs: list, quads: bool) -> tuple[list, Rect]:
    """PyMuPDF's path walker (jm_lineart_path): lines, curves, and rectangles/quads made of 3-4 lines."""
    items: list = []
    rect = None
    first = last = (0.0, 0.0)
    linecount = 0
    havemove = False

    def include(p):
        nonlocal rect
        rect = [min(rect[0], p[0]), min(rect[1], p[1]), max(rect[2], p[0]), max(rect[3], p[1])]

    def close():
        nonlocal linecount, havemove, last
        if linecount == 3:
            linecount = 0
            (ll, lr), (ur, ul) = items[-3][1:], items[-1][1:]
            if ll[1] == lr[1] and ll[0] == ul[0] and ur[1] == ul[1] and ur[0] == lr[0]:
                last = ll
                items[-3:] = [("re", Rect(ul[0], ul[1], lr[0], lr[1]), 1) if ul[1] < lr[1]
                              else ("re", Rect(ll[0], ll[1], ur[0], ur[1]), -1)]
                return
        linecount = 0
        if havemove and last != first:
            items.append(("l", last, first))
            last = first
        havemove = False

    i = 0
    while i < len(segs):
        kind, px, py, closes = segs[i]
        p = (px, py)
        if kind == raw.FPDF_SEGMENT_MOVETO:
            last = first = p
            if rect is None:
                rect = [px, py, px, py]
            havemove, linecount = True, 0
        elif kind == raw.FPDF_SEGMENT_LINETO:
            if closes and p == first:
                close()  # pdfium spells "h" as a line back to the start
                i += 1
                continue
            include(p)
            items.append(("l", last, p))
            last = p
            linecount += 1
            if linecount == 4 and quads:
                pts = [it[1] for it in items[-4:]]
                if last == pts[0]:
                    items[-4:] = [("qu", (pts[0], pts[3], pts[1], pts[2]))]
                    linecount = 0
        elif kind == raw.FPDF_SEGMENT_BEZIERTO and i + 2 < len(segs):
            c1, c2, end = p, segs[i + 1][1:3], segs[i + 2][1:3]
            closes = segs[i + 2][3]
            for q in (c1, c2, end):
                include(q)
            items.append(("c", last, c1, c2, end))
            last, linecount = end, 0
            i += 2
        if closes:
            close()
        i += 1
    return items, Rect(rect) if rect else None


def image_data(obj: int) -> tuple[bytes, str]:
    """An image object's file: the JPEG stream as is, anything else as PNG (like PyMuPDF's extract)."""
    o = _obj(obj)
    filters = []
    for i in range(raw.FPDFImageObj_GetImageFilterCount(o)):
        n = raw.FPDFImageObj_GetImageFilter(o, i, None, 0)
        buf = ctypes.create_string_buffer(n)
        raw.FPDFImageObj_GetImageFilter(o, i, buf, n)
        filters.append(buf.value.decode())
    if filters == ["DCTDecode"]:
        n = raw.FPDFImageObj_GetImageDataRaw(o, None, 0)
        buf = ctypes.create_string_buffer(n)
        raw.FPDFImageObj_GetImageDataRaw(o, buf, n)
        return buf.raw, "jpeg"
    bio = io.BytesIO()
    pdfium.PdfBitmap.from_raw(raw.FPDFImageObj_GetBitmap(o)).to_pil().save(bio, "png")
    return bio.getvalue(), "png"


def render_clip(page: pdfium.PdfPage, rect, dpi: float, path):
    """Save the part of the page inside rect (top-down page coordinates) as an image file."""
    s = dpi / 72
    # MuPDF's pixel bounds of the clip (fz_round_rect); pypdfium2 rounds each crop margin up
    x0, y0 = math.floor(rect[0] * s + 0.001), math.floor(rect[1] * s + 0.001)
    x1, y1 = math.ceil(rect[2] * s - 0.001), math.ceil(rect[3] * s - 0.001)
    w, h = math.ceil(page.get_width() * s), math.ceil(page.get_height() * s)
    crop = [max(0, px - 1e-4) / s for px in (x0, h - y1, w - x1, y0)]
    page.render(scale=s, crop=crop).to_pil().save(path)
