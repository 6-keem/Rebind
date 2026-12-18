"""Turn a `Source` (HTML trees + metadata) into the book format of docs/book-format.md.

Steps: clean the trees, pull footnotes out of the text, flatten every document into a stream
of block elements, cut the stream into parts (EPUB table of contents, else `h1`s, else one
chapter), classify the parts, rebuild each part's blocks in the spec's markup, then give
every link target a book-wide id and point each internal link at it.

Link targets travel with the output: a source element's id becomes a key
"<doc>#<id>" attached (via a `data-k` index) to the output block that holds it.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from lxml import etree
from PIL import Image

from .sources import Source, is_external, resolve

H = ("h1", "h2", "h3", "h4", "h5", "h6")
BLOCK = {"p", "div", "section", "article", "main", "header", "footer", "aside", "blockquote", "pre",
         "table", "figure", "ul", "ol", "dl", "hr", "center", "hgroup", "address", "details", "summary",
         "figcaption", "nav", "body", "x-pagebreak", *H}
CONTAINERS = {"div", "section", "article", "main", "header", "footer", "center", "hgroup", "details", "body"}
DROP = {"script", "style", "noscript", "iframe", "form", "button", "input", "select", "textarea", "nav",
        "template", "object", "embed", "link", "meta", "head", "title", "canvas", "audio", "video", "map"}
INLINE = {"em": "em", "i": "em", "cite": "em", "var": "em", "dfn": "em", "strong": "strong", "b": "strong",
          "code": "code", "tt": "code", "kbd": "code", "samp": "code", "sup": "sup", "sub": "sub"}

NOTE_LABEL = re.compile(r"^[\[(]?(\d{1,3}[a-z]?(:\d+)?|[a-z]|[ivxlc]{1,6}|[*†‡§¶]+)[\])]?$", re.I)
NOTEISH = re.compile(r"note|foot|fn", re.I)
BACKLINK = {"↩", "↩︎", "↑", "^", "back", "return", "[return]", "⏎"}
BOX = re.compile(r"\b(note|tip|hint|warning|caution|important|danger|admonition|callout|sidebar)\b")
ALERT = re.compile(r"^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*", re.I)
LABEL = re.compile(r"^((?:Figure|Fig\.|Table|Example|Listing)\s+[\w.-]*\d[\w.-]*[.:])\s*")
CHAPTER_PREFIX = re.compile(r"^(?:(?:chapter|chap\.|ch\.)\s+(?:\d+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine"
                            r"|ten|eleven|twelve|[a-z]+teen|twenty|thirty|forty|fifty)\b\s*[.:—–-]?|\d+[.:])\s*", re.I)
CALLOUT = re.compile(r"([\u2776-\u277f\u2780-\u2793])")
NUMBERED = re.compile(r"^\d+(\.\d+)*\.?\s")
TEXT_WIDTH_MM = 143  # 183mm page minus the 22mm + 18mm side margins of web/book.css

KIND_BY_TITLE = [
    ("drop", r"^(table of )?contents$|^toc$|^목차$|^차례$"),
    ("index", r"^index\b|^찾아보기"),
    ("front", r"title ?page|half ?title|^copyright|dedication|epigraph|^also by|^praise for|^about this e-?book"
              r"|project gutenberg e-?book of|^imprint|frontispiece|^cover$"),
    ("preface", r"^(preface|foreword|prologue|introduction|acknowledge?ments?|how to use this book|머리말|서문|들어가며)"),
    ("back", r"^(appendix|glossary|bibliography|references|notes|endnotes|afterword|epilogue|colophon"
             r"|about the (authors?|translators?)|further reading|credits|부록|용어)|licen[cs]e"),
]
KIND_BY_EPUB_TYPE = {"toc": "drop", "cover": "front", "titlepage": "front", "halftitlepage": "front",
                     "copyright-page": "front", "dedication": "front", "epigraph": "front", "frontmatter": "front",
                     "preface": "preface", "foreword": "preface", "prologue": "preface", "introduction": "preface",
                     "appendix": "back", "glossary": "back", "bibliography": "back", "colophon": "back",
                     "afterword": "back", "epilogue": "back", "backmatter": "back", "index": "index",
                     "chapter": "chapter", "bodymatter": "chapter"}


# ------------------------------------------------------------------ helpers

def text_of(el) -> str:
    return " ".join("".join(el.itertext()).split())


def norm(s: str) -> str:
    return re.sub(r"\W+", "", s.lower())


def classes(el) -> str:
    return " ".join(el.get(a, "") for a in ("class", "epub-type", "epub:type", "role")).lower()


def has_content(el) -> bool:
    return bool(text_of(el)) or any(True for _ in el.iter("img", "image", "x-note", "hr", "x-pagebreak"))


def has_block_child(el) -> bool:
    return any(isinstance(c.tag, str) and c.tag in BLOCK for c in el)


def remove(el):
    """Remove an element but keep its tail text in place."""
    parent = el.getparent()
    if el.tail:
        prev = el.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or "") + el.tail
        else:
            parent.text = (parent.text or "") + el.tail
    parent.remove(el)


def add_text(dst, s: str):
    if not s:
        return
    s = re.sub(r"[ \t\r\n\f]+", " ", s)
    if len(dst):
        dst[-1].tail = (dst[-1].tail or "") + s
    else:
        dst.text = (dst.text or "") + s


def sub(parent, tag, **attrs):
    el = etree.SubElement(parent, tag)
    for k, v in attrs.items():
        el.set(k.rstrip("_").replace("_", "-"), v)
    return el


def trim(el):
    el.text = (el.text or "").lstrip() or None
    if len(el):
        el[-1].tail = (el[-1].tail or "").rstrip() or None
    else:
        el.text = (el.text or "").rstrip() or None


def css_color(el) -> str | None:
    m = re.search(r"(?:^|;)\s*color\s*:\s*(#[0-9a-fA-F]{3,8}|rgb\([\d\s,.%]+\))", el.get("style") or "")
    return m.group(1) if m else None


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:24].strip("-")


def epub_type(el) -> str:
    for e in [el, *el.iterancestors()]:
        t = e.get("epub-type") or e.get("epub:type")
        if t:
            return t
    return ""


# ------------------------------------------------------------- clean + notes

def clean(body):
    for el in list(body.iter()):
        if el.getparent() is None:
            continue
        if not isinstance(el.tag, str) or el.tag in DROP:
            remove(el)
        elif "pagenum" in classes(el) or "pagebreak" in classes(el):
            # printed page numbers: drop the text, keep the element as an anchor
            tail, attrs = el.tail, {"id": el.get("id")} if el.get("id") else {}
            el.clear()
            el.tag, el.tail = "span", tail
            el.attrib.update(attrs)


@dataclass
class Note:
    doc: str
    el: etree._Element
    part: "Part | None" = None
    num: int = 0
    id: str = ""


def extract_notes(src: Source) -> list[Note]:
    """Find footnote references (short labels like [1] linking to a note), cut the note bodies out
    of the text and leave an <x-note data-i> marker where each reference was."""
    index = {}
    for d in src.docs:
        for el in d.body.iter():
            if isinstance(el.tag, str):
                for v in (el.get("id"), el.get("name") if el.tag == "a" else None):
                    if v:
                        index.setdefault(f"{d.name}#{v}", el)
    cands = []
    for d in src.docs:
        for a in d.body.iter("a"):
            href = a.get("href")
            if not href or is_external(href):
                continue
            key = resolve(d.name, href)
            t = index.get(key)
            label = text_of(a)
            if t is None or t.tag in H or t.tag == "body" or not NOTE_LABEL.match(label):
                continue
            sup = None   # outermost <sup> wrapping just the label
            for par in a.iterancestors():
                if par.tag != "sup" or text_of(par) != label:
                    break
                sup = par
            hint = f"{classes(a)} {a.get('id', '')} {key.partition('#')[2]}"
            if sup is not None or a.find("sup") is not None or NOTEISH.search(hint):
                cands.append((a, sup, key, t, label))

    targets = {t for _, _, _, t, _ in cands}
    notes: list[Note] = []
    by_target: dict = {}
    taken: set = set()
    for a, sup, key, t, label in cands:
        if any(x in taken for x in a.iterancestors()):
            continue  # a back-link inside a note we already took out
        if t not in by_target:
            body = note_body(t, targets)
            if body is None or body.getparent() is None or a in set(body.iter()):
                continue
            ref_ids = {f"#{x.get('id')}" for x in (a, sup) if x is not None and x.get("id")}
            for b in list(body.iter("a")):
                h = b.get("href") or ""
                if b.getparent() is not None and (text_of(b) in BACKLINK or any(h.endswith(r) for r in ref_ids)):
                    remove(b)
            strip_label(body, label.strip("[]()").partition(":")[0])
            remove(body)
            taken.add(body)
            by_target[t] = len(notes)
            notes.append(Note(key.partition("#")[0], body))
        ref = sup if sup is not None else a
        mark = etree.Element("x-note", {"data-i": str(by_target[t])})
        mark.tail, ref.tail = ref.tail, None
        ref.getparent().replace(ref, mark)
    return notes


def note_body(t, targets):
    el = t
    while el is not None and el.tag not in ("li", "dd") and (el.tag not in BLOCK or el.tag in ("figcaption", "summary")):
        el = el.getparent()
    if el is None or el.tag == "body":
        return None
    while True:  # climb into a wrapper that holds just this note (e.g. div.footnote > p)
        par = el.getparent()
        if par is None or par.tag not in ("div", "aside", "section") or not NOTEISH.search(classes(par) + par.get("id", "")):
            return el
        mine = set(el.iter())
        if any(x in targets and x not in mine for x in par.iter()):
            return el
        el = par


def strip_label(body, label: str):
    for el in body.iter():
        if not isinstance(el.tag, str):
            continue
        if (el.text or "").strip():
            el.text = re.sub(rf"^\s*[\[(]?{re.escape(label)}[\])]?[.:]?\s+", "", el.text, count=1)
            return
        if el.tag == "img":
            return


# ------------------------------------------------------------------- flatten

def special(el) -> str | None:
    """What a div-like element really is: a note/sidebar box, a figure, or a code example."""
    c = classes(el)
    if el.tag == "aside" or BOX.search(c):
        return "box"
    if el.tag not in ("div", "figure", "section", "center"):
        return None
    if el.find(".//table") is not None or el.find(".//ul") is not None or el.find(".//ol") is not None:
        return None
    pres = el.findall(".//pre")
    if len(pres) == 1 and (el.tag == "figure" or re.search(r"example|listing|code|highlight", c)) \
            and len(text_of(el)) - len(text_of(pres[0])) <= 300:
        return "example"
    if not pres and len(list(el.iter("img", "image"))) == 1 and len(text_of(el)) <= 300 \
            and not any(True for _ in el.iter(*H)):
        return "figure"
    return None


def block_list(parent, carried=None) -> list[tuple]:
    """Block content of `parent` as (element, carried ids): plain containers are unwrapped (their
    ids carried to the next block) and loose inline content is wrapped in a new <p>."""
    out = []
    carried = list(carried or [])
    loose = None

    def put(el):
        nonlocal carried
        out.append((el, carried))
        carried = []

    def add_loose(x):
        nonlocal loose
        if loose is None:
            loose = etree.Element("p")
        if isinstance(x, str):
            add_text(loose, x)
        else:
            loose.append(x)

    def flush():
        nonlocal loose
        if loose is not None:
            if has_content(loose):
                put(loose)
            else:
                carried.extend(x.get("id") for x in loose.iter() if x.get("id"))
        loose = None

    if (parent.text or "").strip():
        add_loose(parent.text)
    for ch in list(parent):
        if not isinstance(ch.tag, str):
            continue
        if ch.tag not in BLOCK:
            add_loose(ch)
            continue
        tail = ch.tail
        flush()
        if ch.tag in CONTAINERS and not special(ch) and has_block_child(ch):
            inner = block_list(ch, carried + [ch.get("id")] if ch.get("id") else carried)
            carried = [] if inner else carried + ([ch.get("id")] if ch.get("id") else [])
            out.extend(inner)
        else:
            put(ch)
        if (tail or "").strip():
            add_loose(tail)
    flush()
    if carried and out:
        out[-1] = (out[-1][0], out[-1][1] + carried)
    return out


@dataclass
class SBlock:
    doc: str
    el: etree._Element
    carried: list


@dataclass
class Part:
    blocks: list[SBlock]
    title: str | None = None
    opener_keys: list = field(default_factory=list)
    kind: str = ""
    num: int | None = None
    key: str = ""
    notes: list[Note] = field(default_factory=list)


# --------------------------------------------------------------------- book

class Book:
    def __init__(self, src: Source, out_dir: Path, notes: list[Note]):
        self.src, self.out, self.notes = src, out_dir, notes
        self.n = 0
        self.keylists: list[list[str]] = []
        self.where: dict[str, tuple[str, str]] = {}   # key -> (id, part key)
        self.images: dict[str, str | None] = {}

    def new_id(self) -> str:
        self.n += 1
        return f"n{self.n}"

    def add_keys(self, el, keys):
        keys = [k for k in keys if k]
        if not keys or el is None:
            return
        i = el.get("data-k")
        if i is None:
            el.set("data-k", str(len(self.keylists)))
            self.keylists.append(keys)
        else:
            self.keylists[int(i)].extend(keys)

    def unwrap(self, el):
        """Replace el by its content; its anchors go to the parent."""
        parent, prev = el.getparent(), el.getprevious()
        if el.get("data-k"):
            self.add_keys(parent, self.keylists[int(el.get("data-k"))])
        if prev is not None:
            prev.tail = (prev.tail or "") + (el.text or "")
        else:
            parent.text = (parent.text or "") + (el.text or "")
        kids, i = list(el), parent.index(el)
        for k, ch in enumerate(kids):
            parent.insert(i + k, ch)
        last = kids[-1] if kids else prev
        if last is not None:
            last.tail = (last.tail or "") + (el.tail or "")
        else:
            parent.text = (parent.text or "") + (el.tail or "")
        parent.remove(el)

    def image(self, ref: str) -> str | None:
        """Copy an image (resource path or data: URI) into img/ and return its book path."""
        if ref in self.images:
            return self.images[ref]
        if ref.startswith("data:"):
            head, _, data = ref.partition(",")
            raw = base64.b64decode(data) if ";base64" in head else unquote(data).encode()
        else:
            raw = self.src.read(ref)
        name = None
        if raw:
            ext = image_ext(raw)
            if ext is None:
                try:  # TIFF, BMP, ... → PNG
                    out = io.BytesIO()
                    Image.open(io.BytesIO(raw)).save(out, "png")
                    raw, ext = out.getvalue(), ".png"
                except Exception:
                    raw = None
            if raw:
                stem = "cover" if ref == self.src.cover else "i" + hashlib.sha1(raw).hexdigest()[:10]
                name = f"img/{stem}{ext}"
                (self.out / name).write_bytes(raw)
        self.images[ref] = name
        return name


def image_ext(raw: bytes) -> str | None:
    if raw.startswith(b"\x89PNG"):
        return ".png"
    if raw.startswith(b"\xff\xd8"):
        return ".jpg"
    if raw.startswith(b"GIF8"):
        return ".gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    if b"<svg" in raw[:2048]:
        return ".svg"
    return None


class PartConv:
    """Rebuilds one part's source blocks in the spec's markup."""

    def __init__(self, book: Book, part: Part):
        self.book, self.part = book, part
        self.doc = ""
        self.cur = None          # output block that receives anchors met in inline content
        self.pending: list[str] = []   # keys waiting for the next output block

    # -- anchors
    def keys(self, el) -> list[str]:
        ids = [el.get("id"), el.get("name") if el.tag == "a" else None]
        return [f"{self.doc}#{i}" for i in ids if i]

    def new(self, dst, tag, src=None, **attrs):
        el = sub(dst, tag, **attrs)
        self.book.add_keys(el, self.pending + (self.keys(src) if src is not None else []))
        self.pending = []
        return el

    def drop(self, el):
        for x in el.iter():
            if x.get("data-k"):
                self.pending += self.book.keylists[int(x.get("data-k"))]
        el.getparent().remove(el)

    # -- blocks
    def blocks(self, src, dst, carried=None):
        for el, c in block_list(src, carried):
            self.block(el, dst, c)

    def block(self, el, dst, carried=()):
        self.pending += [f"{self.doc}#{i}" for i in carried]
        tag, kind = el.tag, special(el)
        if tag == "x-pagebreak":
            self.new(dst, "div", class_="pagebreak")
        elif tag in H:
            h = self.new(dst, tag, el)
            self.inline_into(el, h)
            if not text_of(h):
                self.drop(h)
        elif tag == "pre":
            self.code(el, dst)
        elif tag == "table":
            self.table(el, dst)
        elif tag in ("ul", "ol"):
            self.list(el, dst)
        elif tag == "dl":
            self.pending += self.keys(el)
            for ch in el:
                if ch.tag == "dt":
                    self.para(ch, dst, "term")
                elif ch.tag == "dd":
                    if has_block_child(ch):
                        self.blocks(ch, dst)
                    else:
                        self.para(ch, dst, "indent1")
        elif tag == "blockquote":
            self.quote(el, dst)
        elif tag == "hr":
            if "footnote" not in classes(el):
                self.new(dst, "p", el, class_="center").text = "* * *"
        elif kind == "box":
            self.box(el, dst)
        elif kind == "example":
            pre = el.find(".//pre")
            cap = next((c for c in el if isinstance(c.tag, str) and text_of(c) and pre not in set(c.iter())), None)
            self.pending += self.keys(el)
            self.code(pre, dst, cap)
        elif tag == "figure" or kind == "figure":
            self.figure(el, dst)
        elif tag == "svg":
            self.figure(el, dst)
        elif tag in CONTAINERS and has_block_child(el):
            self.pending += self.keys(el)
            self.blocks(el, dst)
        else:
            self.para(el, dst)

    def para(self, el, dst, cls=None):
        c = classes(el)
        cls = cls or next((k for k in ("center", "subtitle", "attrib", "term") if re.search(rf"\b{k}\b", c)), None)
        if not cls and re.search(r"text-align\s*:\s*center", el.get("style") or ""):
            cls = "center"
        p = self.new(dst, "p", el, **({"class": cls} if cls else {}))
        self.inline_into(el, p)
        trim(p)
        if not text_of(p) and p.find("img") is not None:   # an image on its own line is a figure
            imgs = list(p.iter("img"))
            fig = etree.Element("figure", {"class": "fig"})
            p.addprevious(fig)
            for im in imgs:
                fig.append(im)
                im.tail = None
            if p.get("data-k"):
                self.book.add_keys(fig, self.book.keylists[int(p.get("data-k"))])
            dst.remove(p)
        elif not has_content(p):
            self.drop(p)
        elif LABEL.match(p.text or "") and p.getprevious() is not None and p.getprevious().get("class") == "fig" \
                and p.getprevious().find("figcaption") is None:   # "Figure 1. ..." under an image
            p.tag = "figcaption"
            p.attrib.pop("class", None)
            p.getprevious().append(p)
            self.label(p)

    def list(self, el, dst):
        o = self.new(dst, el.tag, el)
        if el.tag == "ol" and (el.get("start") or "").isdigit() and el.get("start") != "1":
            o.set("start", el.get("start"))
        for li in el:
            if not isinstance(li.tag, str):
                continue
            item = self.new(o, "li", li)
            self.cur = item
            self.blocks(li, item) if li.tag == "li" else self.block(li, item)
            if not len(item):
                self.drop(item)
        if not len(o):
            self.drop(o)

    def quote(self, el, dst):
        bq = self.new(dst, "blockquote", el)
        self.blocks(el, bq)
        self.flatten_headings(bq)
        first = bq[0] if len(bq) else None
        m = ALERT.match(first.text or "") if first is not None and first.tag == "p" else None
        if m:   # GitHub-style "> [!NOTE]" alert
            first.text = first.text[m.end():] or None
            if not has_content(first):
                bq.remove(first)
            t = {"tip": "tip", "warning": "warning", "caution": "warning"}.get(m.group(1).lower(), "note")
            bq.tag = "aside"
            bq.set("class", f"note note-{t}")
            body = etree.Element("div", {"class": "note-body"})
            body.extend(list(bq))
            bq.append(body)
        elif len(bq) > 1 and bq[-1].tag == "p" and re.match(r"\s*(—|–|--|―)", text_of(bq[-1])):
            bq[-1].set("class", "attrib")
        if not len(bq):
            self.drop(bq)

    def box(self, el, dst):
        c = classes(el)
        heading = next((x for x in el if isinstance(x.tag, str) and x.tag in H), None)
        if "sidebar" in c or (heading is not None and not re.search(r"note|tip|hint|warning|caution|important|danger", c)):
            a = self.new(dst, "aside", el, class_="sidebar")
            self.blocks(el, a)
            first = next((x for x in a if x.tag in H), None)
            if first is not None and a.index(first) == 0:
                first.tag = "h5"
            self.flatten_headings(a, keep=("h5",))
        else:
            t = "warning" if re.search(r"warning|caution|danger", c) else "tip" if re.search(r"tip|hint", c) else "note"
            a = self.new(dst, "aside", el, class_=f"note note-{t}")
            body = sub(a, "div", class_="note-body")
            self.blocks(el, body)
            self.flatten_headings(body)
            first = body[0] if len(body) else None
            if first is not None and norm(text_of(first)) in ("note", "tip", "warning", "caution", "important", "hint"):
                self.drop(first)
        if not text_of(a) and a.find(".//img") is None:
            self.drop(a)

    def flatten_headings(self, el, keep=()):
        for h in [x for x in el.iter(*H) if x.tag not in keep]:
            h.tag = "p"
            strong = etree.Element("strong")
            strong.text, h.text = h.text, None
            strong.extend(list(h))
            h.append(strong)

    def figure(self, el, dst):
        fig = self.new(dst, "figure", el, class_="fig")
        self.cur = fig
        cap_src = el.find(".//figcaption")
        for im in [x for x in el.iter("img", "image")]:
            o = self.img(im)
            if o is not None:
                fig.append(o)
            if cap_src is None:
                remove(im)
        if not len(fig):
            return self.drop(fig)
        if cap_src is None and el.tag != "svg":
            cap_src = el
        if cap_src is not None and text_of(cap_src):
            cap = sub(fig, "figcaption")
            self.inline_into(cap_src, cap)
            for x in cap.iter("img"):
                remove(x)
            trim(cap)
            self.label(cap)

    def label(self, cap):
        m = LABEL.match(cap.text or "")
        if m:
            b = etree.Element("b", {"class": "label"})
            b.text, b.tail = m.group(1), " " + cap.text[m.end():]
            cap.text = None
            cap.insert(0, b)
        elif not (cap.text or "").strip() and len(cap) and cap[0].tag == "strong" and LABEL.match((cap[0].text or "") + " "):
            cap[0].tag = "b"
            cap[0].set("class", "label")

    def img(self, im):
        ref = im.get("src") or im.get("href")
        if not ref or (is_external(ref) and not ref.startswith("data:")):
            return None
        path = self.book.image(ref if ref.startswith("data:") else resolve(self.doc, ref).partition("#")[0])
        if path is None:
            return None
        o = etree.Element("img", {"src": path})
        w = (im.get("width") or "").removesuffix("px")
        if w.isdigit() and int(w) * 25.4 / 96 < TEXT_WIDTH_MM:
            o.set("style", f"width:{round(int(w) * 25.4 / 96 / TEXT_WIDTH_MM * 100)}%")
        o.set("alt", im.get("alt") or "")
        self.book.add_keys(self.cur, self.keys(im))
        return o

    def code(self, pre, dst, cap_src=None):
        div = self.new(dst, "div", pre, class_="example")
        if cap_src is not None:
            cap = sub(div, "div", class_="caption")
            self.cur = div
            self.inline_into(cap_src, cap)
            trim(cap)
            self.label(cap)
        lines: list[list] = [[]]

        def add(s, color):
            for i, piece in enumerate(s.replace("\t", "    ").split("\n")):
                if i:
                    lines.append([])
                if piece:
                    lines[-1].append((piece, color))

        def walk(el, color):
            self.book.add_keys(div, self.keys(el))
            add(el.text or "", color)
            for ch in el:
                if isinstance(ch.tag, str):
                    if ch.tag == "br":
                        lines.append([])
                    elif ch.tag != "x-note":
                        walk(ch, css_color(ch) or color)
                add(ch.tail or "", color)
        walk(pre, None)
        while lines and not lines[-1]:
            lines.pop()
        while lines and not lines[0]:
            lines.pop(0)
        code = sub(sub(div, "pre"), "code")
        for line in lines:
            ln = sub(code, "span", class_="ln")
            for text, color in line:
                for k, s in enumerate(CALLOUT.split(text)):
                    if k % 2:
                        sub(ln, "span", class_="callout").text = s
                    elif s and color:
                        sub(ln, "span", style=f"color:{color}").text = s
                    elif s:
                        if len(ln):
                            ln[-1].tail = (ln[-1].tail or "") + s
                        else:
                            ln.text = (ln.text or "") + s

    def table(self, t, dst):
        prev = dst[-1] if len(dst) else None
        fig = self.new(dst, "figure", t, class_="table")
        cap_src = t.find("caption")
        if cap_src is None and prev is not None and prev.tag == "p" and (prev.text or "").startswith("Table"):
            if LABEL.match(prev.text):   # "Table 1. ..." paragraph above the table
                prev.tag = "figcaption"
                prev.attrib.pop("class", None)
                fig.insert(0, prev)
                self.label(prev)
        if cap_src is not None and text_of(cap_src):
            cap = sub(fig, "figcaption")
            self.cur = fig
            self.inline_into(cap_src, cap)
            trim(cap)
            self.label(cap)
        rows = [tr for tr in t.iter("tr") if next(tr.iterancestors("table")) is t]
        head = [tr for tr in rows if tr.getparent().tag == "thead"]
        if not head:
            for tr in rows:
                if all(c.tag == "th" for c in tr if isinstance(c.tag, str)):
                    head.append(tr)
                else:
                    break
        table = sub(fig, "table")
        thead = sub(table, "thead") if head else None
        tbody = sub(table, "tbody")
        for tr in rows:
            o = sub(thead if tr in head else tbody, "tr")
            for cell in tr:
                if not isinstance(cell.tag, str) or cell.tag not in ("td", "th"):
                    continue
                oc = self.new(o, "th" if tr in head else cell.tag, cell)
                for a in ("colspan", "rowspan"):
                    if (cell.get(a) or "1") != "1":
                        oc.set(a, cell.get(a))
                self.cur = oc
                if has_block_child(cell):
                    self.blocks(cell, oc)
                    if len(oc) == 1 and oc[0].tag == "p" and not oc[0].get("class"):
                        self.book.unwrap(oc[0])
                else:
                    self.inline_into(cell, oc)
                    trim(oc)
        if not len(tbody):
            table.remove(tbody)
        if not len(table):
            self.drop(fig)

    # -- inline
    def inline_into(self, src, dst):
        saved = self.cur
        if dst.tag in BLOCK or dst.tag in ("li", "td", "th", "figcaption"):
            self.cur = dst
        add_text(dst, src.text)
        for ch in src:
            if isinstance(ch.tag, str):
                self.inline(ch, dst)
            add_text(dst, ch.tail)
        self.cur = saved

    def inline(self, el, dst):
        tag = el.tag
        if tag in DROP:
            return
        if tag in ("img", "image"):
            o = self.img(el)
            if o is not None:
                dst.append(o)
            return
        self.book.add_keys(self.cur, self.keys(el))
        if tag == "x-note":
            return self.cite(int(el.get("data-i")), dst)
        if tag == "br":
            sub(dst, "br")
        elif tag == "a" and el.get("href") and el.find(".//img") is None:
            href = el.get("href").strip()
            if is_external(href):
                o = sub(dst, "a", class_="ext", href=href)
            else:
                o = sub(dst, "a", data_href=resolve(self.doc, href))
            self.inline_into(el, o)
            if not text_of(o):
                self.book.unwrap(o)
        elif tag in INLINE:
            o = sub(dst, INLINE[tag])
            self.inline_into(el, o)
            if not len(o) and not (o.text or "").strip():
                self.book.unwrap(o)
        elif tag in BLOCK or tag in ("li", "dt", "dd", "tr", "td", "th"):
            add_text(dst, " ")
            self.inline_into(el, dst)
            add_text(dst, " ")
        else:
            self.inline_into(el, dst)

    def cite(self, i: int, dst):
        note = self.book.notes[i]
        if note.part is None:
            note.part = self.part
            self.part.notes.append(note)
            note.num, note.id = len(self.part.notes), self.book.new_id()
        s = sub(dst, "sup", class_="cite")
        s.text = "["
        a = sub(s, "a", class_="cite", href=f"#{note.id}", data_part=note.part.key)
        a.text, a.tail = str(note.num), "]"


# ------------------------------------------------------------------ parts

def similar(a: str | None, b: str | None) -> bool:
    na, nb = norm(a or ""), norm(b or "")
    return min(len(na), len(nb)) >= 4 and (na in nb or nb in na) or bool(na) and na == nb


def lead_heading(blocks: list[SBlock]) -> str | None:
    """Text of the part's opening heading when it is its only top-level heading (i.e. the title)."""
    content = [b.el for b in blocks if has_content(b.el)]
    if not content or content[0].tag not in H:
        return None
    level = content[0].tag
    if any(el.tag in H and el.tag <= level for el in content[1:]):
        return None
    return text_of(content[0])


def cut(src: Source, docs, blocks: list[SBlock]) -> tuple[list[Part], bool]:
    index: dict[str, int] = {}
    for i, b in enumerate(blocks):
        for c in b.carried:
            index.setdefault(f"{b.doc}#{c}", i)
        for x in b.el.iter():
            if isinstance(x.tag, str) and x.get("id"):
                index.setdefault(f"{b.doc}#{x.get('id')}", i)
    cuts: dict[int, tuple] = {}
    h1s = [i for i, b in enumerate(blocks) if b.el.tag == "h1"]
    chars = sum(len(text_of(b.el)) for b in blocks)
    if src.toc:
        entries = []
        for e in src.toc:   # top level, plus nested entries that start a document of their own
            entries.append(e)
            entries += [c for c in e.children if c.key in index and index[c.key] == index.get(c.key.partition("#")[0] + "#")]
        for e in entries:
            i = index.get(e.key)
            if i is not None and i not in cuts:
                cuts[i] = (e.title, [e.key])
    elif len(h1s) >= 2 and chars / len(h1s) >= 3000:
        cuts = {i: (None, []) for i in h1s}
    elif len(docs) > 1:
        cuts = {index[f"{d.name}#"]: (None, []) for d in docs if f"{d.name}#" in index}
    if not cuts:
        return [Part(blocks, lead_heading(blocks) or src.title or None)], True
    starts = sorted(cuts)
    if starts[0] != 0:
        starts.insert(0, 0)
    parts = []
    for j, s in enumerate(starts):
        title, keys = cuts.get(s, (None, []))
        bl = blocks[s:starts[j + 1] if j + 1 < len(starts) else None]
        if s in cuts and title is None:
            title = lead_heading(bl) or next((text_of(b.el) for b in bl if b.el.tag in H), None)
        parts.append(Part(bl, title, list(keys)))
    return parts, False


def classify(parts: list[Part], single: bool, book_title: str):
    seen = False
    for p in parts:
        if single:
            p.kind = "chapter"
            continue
        t = (p.title or "").strip().lower()
        el = next((b.el for b in p.blocks if b.el.getparent() is not None), None)
        types = [KIND_BY_EPUB_TYPE.get(x) for x in (epub_type(el) if el is not None else "").split()]
        k = next((x for x in types if x and x != "chapter"), None)
        k = k or next((kind for kind, pat in KIND_BY_TITLE if t and re.search(pat, t)), None)
        if k == "preface" and seen:
            k = "back" if t.startswith("ack") else "chapter"
        if k == "back" and not seen and not re.search("licen[cs]e", t):
            k = "preface"
        if k is None:
            if not seen and (p.title is None or similar(p.title, book_title)
                             or sum(len(text_of(b.el)) for b in p.blocks) < 1500):
                k = "front"   # title page, edition notice, epigraphs ...
            elif re.match(r"^(part|book|volume)\s+\w+\b", t) and sum(has_content(b.el) for b in p.blocks) <= 3:
                k = "back"   # a part divider page: a plain opener, no chapter number
            else:
                k = "chapter"
        seen = seen or k == "chapter"
        p.kind = k


def part_keys(p: Part) -> list[str]:
    keys = list(p.opener_keys)
    for b in p.blocks:
        keys += [f"{b.doc}#{c}" for c in b.carried]
        keys += [f"{b.doc}#{x.get('id')}" for x in b.el.iter() if isinstance(x.tag, str) and x.get("id")]
    return keys


def arrange(parts: list[Part]) -> list[Part]:
    """Drop empty and TOC parts (their anchors go to the next part), merge adjacent front matter."""
    out: list[Part] = []
    carry: list[str] = []
    for p in parts:
        content = [b.el for b in p.blocks if has_content(b.el)]
        if p.kind == "drop" or not content or (p.kind != "front" and len(content) == 1 and content[0].tag in H):
            carry += part_keys(p)
            continue
        p.opener_keys = carry + p.opener_keys
        carry = []
        if out and p.kind == out[-1].kind == "front":
            out[-1].blocks += [SBlock(p.blocks[0].doc, etree.Element("x-pagebreak"), [])] + p.blocks
            out[-1].opener_keys += p.opener_keys
            continue
        out.append(p)
    if carry and out:
        out[-1].opener_keys += carry
    used = {"toc", "cover"}
    num = 0
    for p in out:
        if p.kind == "chapter":
            num += 1
            p.num, base = num, f"ch{num:02d}"
            if p.title:
                p.title = CHAPTER_PREFIX.sub("", p.title) or p.title
        else:
            base = p.kind if p.kind in ("front", "preface", "index") else slug(p.title or "") or p.kind
        key, i = base, 2
        while key in used:
            key, i = f"{base}-{i}", i + 1
        used.add(key)
        p.key = key
        p.title = p.title or ("Front Matter" if p.kind == "front" else "Untitled")
    return out


def finish(pc: PartConv, root) -> tuple[str, list[dict]]:
    """Title headings, heading levels and numbers, notes section, ids. Returns (opener id, headings)."""
    part, book = pc.part, pc.book
    opener_keys = list(part.opener_keys)
    hs = [el for el in root if el.tag in H]
    lead = [el for el in root if text_of(el)][:1]
    if lead and lead[0].tag in H and part.kind != "front":   # front matter has no opener: keep its titles
        top = lead[0].tag
        unique = not any(h.tag <= top for h in hs if h is not lead[0])
        removing = similar(text_of(lead[0]), part.title) or unique
        for el in list(root):
            if el.tag not in H:
                if text_of(el):
                    break
                continue
            if not removing:
                break
            if el.get("data-k"):
                opener_keys += book.keylists[int(el.get("data-k"))]
            root.remove(el)
            removing = False
            # a subtitle heading right after the title stays only if the title doesn't contain it
            following = next((x for x in root if text_of(x)), None)
            if following is not None and following.tag in H and similar(text_of(following), part.title) \
                    and len(norm(text_of(following))) < len(norm(part.title or "")):
                removing = True
    while len(root) and root[-1].get("class") == "center" and root[-1].text == "* * *":
        root.remove(root[-1])   # a separator left over from a footnote section
    hs = [el for el in root if el.tag in H]
    if part.kind == "index":   # letter headings, and one entry per paragraph
        for h in hs:
            h.tag = "h3"
            h.set("class", "letter")
        hs = []
        for p in [x for x in root if x.tag == "p" and x.find("br") is not None]:
            split_lines(p)
    if hs:
        top = min(int(h.tag[1]) for h in hs)
        for h in hs:
            h.tag = f"h{min(4, int(h.tag[1]) - top + 2)}"
    numbered = part.kind == "chapter" and not any(NUMBERED.match(text_of(h)) for h in hs)
    counters = [0, 0, 0]
    heads = []
    for h in hs:
        text, num = text_of(h), None
        if numbered:
            i = int(h.tag[1]) - 2
            counters[i] += 1
            counters[i + 1:] = [0] * (2 - i)
            num = ".".join(str(x) for x in [part.num, *counters[:i + 1]])
            span = etree.Element("span", {"class": "num"})
            span.text, span.tail, h.text = num, " " + (h.text or "").lstrip(), None
            h.insert(0, span)
        if h.tag in ("h2", "h3") and part.kind != "front":
            heads.append((h, text, num))

    if part.notes:
        sub(root, "h2", class_="refs-head").text = "Notes"
        ol = sub(root, "ol", class_="refs")
        i = 0
        while i < len(part.notes):   # converting a note may cite further notes
            note = part.notes[i]
            li = sub(ol, "li", id=note.id, value=str(note.num))
            pc.doc, pc.cur = note.doc, li
            book.add_keys(li, pc.keys(note.el))
            if has_block_child(note.el) or note.el.tag in ("li", "aside", "div", "section"):
                pc.blocks(note.el, li)
            else:
                pc.inline_into(note.el, li)
                trim(li)
            if len(li) == 1 and li[0].tag == "p" and not li[0].get("class") and not (li.text or "").strip():
                book.unwrap(li[0])
            i += 1
    if pc.pending:
        opener_keys += pc.pending

    for el in root.iter():
        k = el.get("data-k")
        need = el.tag in ("h2", "h3", "h4") or el.get("class") in ("fig", "table", "example", "sidebar")
        if k is None and not need:
            continue
        if not el.get("id"):
            el.set("id", book.new_id())
        if k is not None:
            for key in book.keylists[int(k)]:
                book.where.setdefault(key, (el.get("id"), part.key))
            del el.attrib["data-k"]
    oid = book.new_id()
    for key in opener_keys:
        book.where.setdefault(key, (oid, part.key))
    return oid, [{"id": h.get("id"), "level": int(h.tag[1]), "num": num, "text": text} for h, text, num in heads]


def split_lines(p):
    """Turn a paragraph of <br>-separated lines into one paragraph per line."""
    out = [etree.Element("p", dict(p.attrib))]
    out[0].text = p.text
    for ch in list(p):
        if ch.tag == "br":
            out.append(etree.Element("p"))
            out[-1].text = ch.tail
        else:
            out[-1].append(ch)
    for q in out:
        trim(q)
        if has_content(q) or q.get("data-k"):
            p.addprevious(q)
    p.getparent().remove(p)


def guess_lang(text: str) -> str:
    hangul = len(re.findall(r"[가-힣]", text))
    return "ko" if hangul > len(text) * 0.2 else "en"


def build(src: Source, out_dir: Path, stem: str, progress) -> dict:
    (out_dir / "img").mkdir(parents=True, exist_ok=True)
    (out_dir / "parts").mkdir(exist_ok=True)
    progress(0.1, "문서 정리 중")
    for d in src.docs:
        clean(d.body)
    notes = extract_notes(src)
    book = Book(src, out_dir, notes)

    docs = list(src.docs)
    for d in docs[:2] if len(docs) > 1 else []:   # an image-only first page is the cover
        imgs = list(d.body.iter("img", "image"))
        ref = (imgs[0].get("src") or imgs[0].get("href") or "") if len(imgs) == 1 else ""
        if ref and not text_of(d.body):
            path = ref if ref.startswith("data:") else resolve(d.name, ref).partition("#")[0]
            if d is docs[0] or path == src.cover:
                src.cover = src.cover or path
                docs.remove(d)
                break

    blocks = [SBlock(d.name, el, c) for d in docs for el, c in block_list(d.body, [""])]
    parts, single = cut(src, docs, blocks)
    classify(parts, single, src.title)
    parts = arrange(parts)
    progress(0.3, "본문 변환 중")

    done = []
    for k, part in enumerate(parts):
        pc = PartConv(book, part)
        root = etree.Element("div")
        for b in part.blocks:
            if part.kind == "front" and len(root) and b.doc != pc.doc and root[-1].get("class") != "pagebreak":
                sub(root, "div", class_="pagebreak")   # each front-matter document on its own page
            pc.doc = b.doc
            pc.block(b.el, root, b.carried)
        done.append((part, root, *finish(pc, root)))
        progress(0.3 + 0.6 * (k + 1) / len(parts), "본문 변환 중: {title}", {"title": part.title})

    for part, root, *_ in done:   # internal links → book-wide ids
        for a in list(root.iter("a")):
            key = a.attrib.pop("data-href", None)
            if key is None:
                continue
            hit = book.where.get(key) or book.where.get(key.partition("#")[0] + "#")
            if hit:
                a.set("class", "ixref" if part.kind == "index" else "xref")
                a.set("href", f"#{hit[0]}")
                a.set("data-part", hit[1])
            else:
                book.unwrap(a)

    meta = []
    cover = book.image(src.cover) if src.cover else None
    if cover:
        meta.append({"key": "cover", "kind": "cover", "title": "Cover", "num": None, "cover": cover,
                     "opener_id": None, "headings": []})
        (out_dir / "parts" / "cover.html").write_text("", encoding="utf-8")
    for part, root, oid, heads in done:
        html = "\n".join(etree.tostring(ch, encoding="unicode", method="html").strip() for ch in root)
        (out_dir / "parts" / f"{part.key}.html").write_text(html + "\n", encoding="utf-8")
        meta.append({"key": part.key, "kind": part.kind, "title": part.title, "num": part.num, "cover": None,
                     "opener_id": oid, "headings": heads})
    at = len(meta) - len(done)
    for i, m in enumerate(meta):
        if m["kind"] == "chapter":
            break
        if m["kind"] in ("front", "preface"):
            at = i + 1
    meta.insert(at, {"key": "toc", "kind": "toc", "title": "Contents", "num": None, "headings": []})
    title = src.title or (parts[0].title if single and parts else "") or stem
    body_text = " ".join(text_of(b.el) for b in blocks[:200])
    out = {"title": title, "author": src.author, "lang": src.lang or guess_lang(body_text), "parts": meta}
    (out_dir / "book.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    progress(1.0, "변환 완료")
    return out
