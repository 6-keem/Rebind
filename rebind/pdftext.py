"""Reading PDF pages with pypdfium2, in the shapes the extractors were written for.

`text_blocks` rebuilds the blocks > lines > spans > chars structure of PyMuPDF's
page.get_text("rawdict") from pdfium's characters. Characters are put back in
content-stream order and grouped into lines and blocks with MuPDF's rules
(source/fitz/stext-device.c), so the extractors see the same blocks as before.
"""
from __future__ import annotations

import ctypes
import io
import math
import unicodedata

import pypdfium2 as pdfium
import pypdfium2.raw as raw

# MuPDF's grouping thresholds, in units of the font size
PARAGRAPH_DIST, SPACE_DIST, SPACE_MAX_DIST, BASE_MAX_DIST, FAKE_BOLD_MAX_DIST = 1.5, 0.15, 0.8, 0.8, 0.1

# span flags, as PyMuPDF reports them
SUPERSCRIPT, ITALIC, SERIFED, MONOSPACED, BOLD = 1, 2, 4, 8, 16

_vp = ctypes.c_void_p


def _addr(handle) -> int:
    return ctypes.cast(handle, _vp).value or 0


def _bullet(c: str) -> bool:
    """MuPDF's plausible_bullet(): a line starting with one of these is not a text-indent paragraph."""
    return c in "*\u00b7\u2022\u2023\u2043\u204c\u204d\u2219\u25c9\u25cb\u25cf\u25d8\u25e6\u2619\u261a\u261b\u261c" \
                "\u261d\u261e\u261f\u2765\u2767\u29be\u29bf\u2660\u2661\u2662\u2663\u2664\u2665\u2666\u2667\ufffd" \
        or "0" <= c <= "9" or 0x1F446 <= ord(c) <= 0x1F449 or 0x1F597 <= ord(c) <= 0x1F5A3 or 0x1FBC1 <= ord(c) <= 0x1FBC3


class Fonts:
    """Name, flags and ascender/descender of every font, as MuPDF reports them."""

    def __init__(self):
        self.cache: dict[int, tuple] = {}
        self.styles: dict[tuple, tuple] = {}  # text object attributes -> what _chars needs
        self.buf = ctypes.create_string_buffer(256)
        self.f = ctypes.c_float()

    def __call__(self, key: int) -> tuple:
        info = self.cache.get(key)
        if info is None:
            font = ctypes.cast(key, raw.FPDF_FONT)
            n = raw.FPDFFont_GetBaseFontName(font, self.buf, 256)
            name = self.buf.raw[:max(0, n - 1)].decode("latin-1") if n else ""
            asc = desc = None  # Type3: MuPDF uses the FontBBox, which _chars reads off a character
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


_P, _I, _F, _D = ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_double)
_text_object = _proto(raw.FPDFText_GetTextObject, _P, _P, _I)
_unicode = _proto(raw.FPDFText_GetUnicode, ctypes.c_uint, _P, _I)
_origin = _proto(raw.FPDFText_GetCharOrigin, _I, _P, _I, _D, _D)
_loose = _proto(raw.FPDFText_GetLooseCharBox, _I, _P, _I, ctypes.POINTER(raw.FS_RECTF))
_char_matrix = _proto(raw.FPDFText_GetMatrix, _I, _P, _I, ctypes.POINTER(raw.FS_MATRIX))
_obj_font = _proto(raw.FPDFTextObj_GetFont, _P, _P)
_obj_size = _proto(raw.FPDFTextObj_GetFontSize, _I, _P, _F)
_obj_mode = _proto(raw.FPDFTextObj_GetTextRenderMode, _I, _P)
_U = ctypes.POINTER(ctypes.c_uint)
_obj_fill = _proto(raw.FPDFPageObj_GetFillColor, _I, _P, _U, _U, _U, _U)
_obj_stroke = _proto(raw.FPDFPageObj_GetStrokeColor, _I, _P, _U, _U, _U, _U)


def _chars(page: pdfium.PdfPage, textpage, fonts: Fonts, objs: list, box) -> list[list]:
    """The page's characters in content-stream order.

    Each is [c, px, py, qx, qy, size, ndx, ndy, (ax, ay), (dx, dy), font, argb, mode, object index,
    object, pdfium's box, piece]: p is the origin and q where the advance ends, in top-down page
    coordinates; a and d the ascender and descender vectors of the font at this size.
    """
    L, T, W, H = box
    tp = _addr(textpage.raw)
    index = {o: k for k, (o, t) in enumerate(objs) if t == raw.FPDF_PAGEOBJ_TEXT}
    per_obj: dict[int, tuple] = {}
    styles = fonts.styles
    m = raw.FS_MATRIX()
    rf = raw.FS_RECTF()
    x, y = ctypes.c_double(), ctypes.c_double()
    fs = ctypes.c_float()
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    pm, prf, px_, py_, pfs = ctypes.byref(m), ctypes.byref(rf), ctypes.byref(x), ctypes.byref(y), ctypes.byref(fs)
    prgba = [ctypes.byref(v) for v in (r, g, b, a)]

    def obj_info(o, mat, i=None):
        """Per text object: font, size, direction and the a/d vectors (none of which change inside it)."""
        f = _obj_font(o)
        _obj_size(o, pfs)
        mode = _obj_mode(o)
        (_obj_stroke if mode in (1, 5) else _obj_fill)(o, *prgba)  # 1, 5: stroked text
        argb = 0 if mode in (3, 7) else (a.value << 24) | (r.value << 16) | (g.value << 8) | b.value  # 3, 7: invisible
        key = (f, fs.value, mat, mode, argb)
        info = styles.get(key)
        if info is None:
            font = fonts(f)
            s = fs.value
            ma, mb, mc, md = mat
            if font[2] is None:
                # a Type3 font: pdfium's loose box spans the FontBBox vertically (unrotated text only)
                asc, desc = 0.8, -0.2
                if i is not None and mb == 0 and md and s:
                    _origin(tp, i, px_, py_)
                    asc, desc = (rf.top - y.value) / (s * md), (rf.bottom - y.value) / (s * md)
                font = fonts.cache[f] = font[:2] + (asc, desc)
            size = ctypes.c_float(s * math.sqrt(abs(ma * md - mb * mc))).value  # MuPDF works in floats
            dl = math.hypot(ma, mb) or 1.0
            ndx, ndy = ma / dl, -mb / dl
            _, _, asc, desc = font
            if asc - desc < 1:  # PyMuPDF stretches too-small boxes to the font size (JM_char_quad)
                asc, desc = asc / (asc - desc), desc / (asc - desc)
            av = (mc * asc * s, -md * asc * s)
            dv = (mc * desc * s, -md * desc * s)
            info = styles[key] = (font, size, ndx, ndy, av, dv, argb, mode, abs(mc / md) if md else 0.0)
        return info

    out = []
    prev = None
    for i in range(raw.FPDFText_CountChars(textpage.raw)):
        _loose(tp, i, prf)
        if rf.left == rf.right and rf.top == rf.bottom:
            continue  # generated by pdfium (a space or line break it inferred)
        u = _unicode(tp, i)
        if u == 2:
            u = 0x2D  # pdfium marks a hyphen at the end of a line with 0x02
        elif not u or u == 0xFFFE:
            continue
        k = _text_object(tp, i)
        info = per_obj.get(k)
        if info is None:
            _char_matrix(tp, i, pm)
            info = per_obj[k] = obj_info(k, (m.a, m.b, m.c, m.d), i)
        font, size, ndx, ndy, av, dv, argb, mode, skew = info
        _origin(tp, i, px_, py_)
        px, py = x.value - L, T - y.value
        loose = (rf.left, rf.top, rf.right, rf.bottom)
        if ndy == 0:
            adv = loose[2] - loose[0] - skew * (loose[1] - loose[3])
        else:
            adv = abs((loose[2] - loose[0]) * ndx) + abs((loose[1] - loose[3]) * ndy)
        # one glyph that maps to several characters (a ligature): pdfium repeats the glyph's position,
        # MuPDF adds the extra characters with no width
        piece = prev is not None and prev[15] == loose and prev[1] == px and prev[2] == py
        prev = [chr(u), px, py, px + adv * ndx, py + adv * ndy, size, ndx, ndy, av, dv, font, argb, mode,
                index.get(k, -1), k, loose, piece]
        out.append(prev)
    # pdfium leaves out text objects whose glyphs have no extent (a lone space or no-break space):
    # put a space at their origin, MuPDF keeps them
    bl, bb, br, bt = (ctypes.c_float() for _ in range(4))
    for k, (o, t) in enumerate(objs):
        if t != raw.FPDF_PAGEOBJ_TEXT or o in per_obj:
            continue
        raw.FPDFPageObj_GetBounds(_obj(o), bl, bb, br, bt)
        if br.value - bl.value > 0.01:
            continue  # dropped for another reason (drawn twice for a bold effect)
        raw.FPDFPageObj_GetMatrix(_obj(o), m)
        font, size, ndx, ndy, av, dv, argb, mode, skew = obj_info(o, (m.a, m.b, m.c, m.d))
        out.append([" ", m.e - L, T - m.f, None, None, size, ndx, ndy, av, dv, font, argb, mode, k, None, None, False])
    out.sort(key=lambda ch: ch[13])  # stable: keeps pdfium's order inside each object
    _fix_spaces(out)
    return out


def _fix_spaces(chars: list[list]):
    """Give the spaces put in for dropped objects an advance."""
    i = 0
    while i < len(chars):
        ch = chars[i]
        nxt = chars[i + 1] if i + 1 < len(chars) else None
        same_line = nxt is not None and abs(nxt[2] - ch[2]) < ch[5] * 0.1 and ch[7] == 0 and nxt[7] == 0
        if ch[3] is None:
            # the next character on the line shows the advance; a character drawn at (or before) the
            # same spot means the dropped one had none. At a line end there is nothing to measure:
            # after a dash or slash it is a break opportunity (U+200B), elsewhere a space.
            if same_line:
                gap = nxt[1] - ch[1]
            else:
                gap = 0 if i and chars[i - 1][0] in "—–/" else ch[5] * 0.25
            adv = min(gap, ch[5]) if gap > 0 else 0
            ch[3], ch[4] = ch[1] + adv * ch[6], ch[2]
            if adv < ch[5] * 0.05:
                del chars[i]  # a zero-width character (U+200B, U+2060)
                continue
        i += 1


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
    chars = _chars(page, textpage, fonts, [(o, t) for o, t, _ in objs], box)
    pics = []
    for k, (o, t, form) in enumerate(objs):
        if t == raw.FPDF_PAGEOBJ_IMAGE:
            x0, y0, x1, y1 = _bounds(o, form)
            r = (max(x0 - L, 0), max(T - y1, 0), min(x1 - L, W), min(T - y0, H))
            if r[2] > r[0] and r[3] > r[1]:
                pics.append((k, r, o))

    blocks: list[dict] = []
    cur_block = cur_line = None  # cur_block: list of lines; a line: [ndx, ndy, chars]
    pen = lag = (0.0, 0.0)
    start = (0.0, 0.0)
    lastchar = " "
    maybe_bullet = False
    nimg = 0

    for ch in chars:
        c, px, py, qx, qy, size, ndx, ndy = ch[:8]
        while nimg < len(pics) and pics[nimg][0] < ch[13]:
            blocks.append({"type": 1, "bbox": pics[nimg][1], "obj": pics[nimg][2]})
            cur_block = cur_line = None
            nimg += 1
        # MuPDF's glyph clipping: drop characters entirely outside the page
        if max(px, qx) < 0 or min(px, qx) > W or py - size > H or py + size < 0:
            continue
        if cur_line is not None and (ch[16] or unicodedata.category(c) == "Mn"):
            cur_line[2].append([c, pen[0], pen[1], pen[0], pen[1], False] + ch[5:])
            lastchar = c
            continue
        new_para = new_line = True
        add_space = False
        if cur_line is not None and cur_line[0] * ndx + cur_line[1] * ndy >= 0.999 and size > 0:
            if math.hypot(px - lag[0], py - lag[1]) / size < FAKE_BOLD_MAX_DIST and c == lastchar:
                continue  # the same glyph drawn again on top (fake bold)
            ddx, ddy = px - pen[0], py - pen[1]
            spacing = (ndx * ddx + ndy * ddy) / size
            base = (-ndy * ddx + ndx * ddy) / size
            new_para = False
            if abs(base) < BASE_MAX_DIST:
                if abs(spacing) < SPACE_DIST or -SPACE_MAX_DIST < spacing < 0:
                    new_line = False
                elif 0 < spacing < SPACE_MAX_DIST:
                    add_space = lastchar != " " and (ord(lastchar) < 0x700 or 0x2000 <= ord(lastchar) <= 0x20CF)
                    new_line = False
            elif abs(base) <= PARAGRAPH_DIST:
                if px - start[0] > 0.5 and not maybe_bullet:
                    new_para = True
            else:
                new_para = True
        if new_para or cur_block is None:
            cur_block = []
            blocks.append({"type": 0, "lines": cur_block})
            cur_line = None
        if new_line or cur_line is None:
            cur_line = [ndx, ndy, []]
            cur_block.append(cur_line)
            start = (px, py)
            maybe_bullet = _bullet(c)
        if add_space and c != " ":
            cur_line[2].append([" ", pen[0], pen[1], px, py, True] + ch[5:])
        cur_line[2].append([c, px, py, qx, qy, False] + ch[5:])
        lastchar = c
        lag, pen = (px, py), (qx, qy)
    for k, r, o in pics[nimg:]:
        blocks.append({"type": 1, "bbox": r, "obj": o})

    out = []
    for blk in blocks:
        if blk["type"] == 1:
            o = blk.pop("obj")
            if images:
                blk["image"], blk["ext"] = image_data(o)
            out.append(blk)
            continue
        lines = []
        for ndx, ndy, lchars in blk["lines"]:
            spans = _spans(lchars, ndx, ndy, W, H)
            if spans:
                lines.append({"bbox": _union(s["bbox"] for s in spans), "wmode": 0, "dir": (ndx, ndy), "spans": spans})
        if lines:
            out.append({"type": 0, "bbox": _union(l["bbox"] for l in lines), "lines": lines})
    return out


def _union(rects) -> tuple:
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for r in rects:
        x0, y0, x1, y1 = min(x0, r[0]), min(y0, r[1]), max(x1, r[2]), max(y1, r[3])
    return x0, y0, x1, y1


def _spans(chars: list, ndx: float, ndy: float, W: float, H: float) -> list[dict]:
    """Split a line into spans of one style (PyMuPDF's JM_make_spanlist)."""
    spans: list[dict] = []
    style = None
    first_y = chars[0][2]
    horizontal = ndx == 1 and ndy == 0
    for c, px, py, qx, qy, synth, size, _, _, av, dv, font, argb, mode, *_ in chars:
        # the char's quad: origin and advance end, raised by the ascender and lowered by the descender
        if av[0] == 0 and py == qy and px <= qx:
            bbox = (px, py + av[1], qx, py + dv[1])
        else:
            xs = (px + dv[0], px + av[0], qx + dv[0], qx + av[0])
            ys = (py + dv[1], py + av[1], qy + dv[1], qy + av[1])
            bbox = (min(xs), min(ys), max(xs), max(ys))
        if bbox[2] < 0 or bbox[0] > W or bbox[3] < 0 or bbox[1] > H:
            continue
        flags = font[1] | (SUPERSCRIPT if horizontal and py < first_y - size * 0.1 else 0)
        st = (size, flags, font[0], argb, mode)
        if st != style:
            style = st
            span = {"size": size, "flags": flags, "font": font[0], "color": argb & 0xFFFFFF,
                    "ascender": font[2], "descender": font[3], "origin": (px, py), "bbox": bbox, "chars": []}
            spans.append(span)
        else:
            b = span["bbox"]
            span["bbox"] = (min(b[0], bbox[0]), min(b[1], bbox[1]), max(b[2], bbox[2]), max(b[3], bbox[3]))
        span["chars"].append({"c": c, "origin": (px, py), "bbox": bbox, "synthetic": synth})
    for s in spans:
        s["text"] = "".join(ch["c"] for ch in s["chars"])
    return spans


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
    x, y = ctypes.c_float(), ctypes.c_float()
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    out = []
    for o, t, form in objs:
        if t != raw.FPDF_PAGEOBJ_PATH:
            continue
        po = _obj(o)
        raw.FPDFPath_GetDrawMode(po, fm, st)
        if not fm.value and not st.value:
            continue
        m = _matrix_of(o)
        if form:
            m = _compose(m, form)
        ma, mb, mc, md, me, mf = m
        segs = []
        for i in range(raw.FPDFPath_CountSegments(po)):
            s = raw.FPDFPath_GetPathSegment(po, i)
            raw.FPDFPathSegment_GetPoint(s, x, y)
            px, py = x.value, y.value
            segs.append((raw.FPDFPathSegment_GetType(s), ma * px + mc * py + me - L, T - (mb * px + md * py + mf),
                         raw.FPDFPathSegment_GetClose(s)))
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
