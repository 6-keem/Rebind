"""Read EPUB, HTML, Markdown and DOCX files into a common `Source`: HTML trees plus metadata.

Every document is an lxml tree with plain (namespace-free) tag names. Links and image
references inside a document are relative to its `name`; `Source.read` returns the bytes
of a resource by its resolved path.
"""
from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from html.entities import name2codepoint
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlsplit

import lxml.html
from lxml import etree


@dataclass
class Doc:
    name: str               # posix path; relative links in the document resolve against it
    body: etree._Element


@dataclass
class TocEntry:
    title: str
    key: str                # "<doc name>#<fragment>" (fragment empty for the document start)
    children: list["TocEntry"] = field(default_factory=list)


@dataclass
class Source:
    docs: list[Doc]
    read: Callable[[str], bytes | None]
    title: str = ""
    author: str = ""
    lang: str = ""
    toc: list[TocEntry] = field(default_factory=list)
    cover: str | None = None   # resource path of the cover image


def is_external(href: str) -> bool:
    return bool(urlsplit(href).scheme) or href.startswith("//")


def resolve(doc_name: str, href: str) -> str:
    """Relative link → "<path>#<fragment>" key (path normalised against the linking document)."""
    path, _, frag = href.strip().partition("#")
    path = posixpath.normpath(posixpath.join(posixpath.dirname(doc_name), unquote(path))) if path else doc_name
    return f"{path}#{unquote(frag)}"


def file_reader(base: Path) -> Callable[[str], bytes | None]:
    base = base.resolve()

    def read(path: str) -> bytes | None:
        p = (base / path).resolve()
        return p.read_bytes() if p.is_file() and p.is_relative_to(base) else None
    return read


# ------------------------------------------------------------------ parsing

XML_ENTITIES = {b"amp", b"lt", b"gt", b"quot", b"apos"}
ENTITY = re.compile(rb"&([A-Za-z][A-Za-z0-9]*);")


def parse_xhtml(data: bytes) -> etree._Element:
    """Parse XHTML as XML (so `<a id="x"/>` stays empty) and drop namespaces from names."""
    def entity(m):
        name = m.group(1)
        if name in XML_ENTITIES:
            return m.group(0)
        cp = name2codepoint.get(name.decode())
        return f"&#{cp};".encode() if cp else b""
    data = ENTITY.sub(entity, data)
    root = etree.fromstring(data, etree.XMLParser(recover=True, resolve_entities=False, huge_tree=True))
    if root is None:
        return lxml.html.document_fromstring(data)
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        el.tag = etree.QName(el).localname
        for k in [k for k in el.attrib if k.startswith("{")]:
            v = el.attrib.pop(k)
            ns, local = k[1:].split("}")
            el.set("epub-type" if local == "type" and "ops" in ns else local, v)
    return root


def parse_html(data: bytes | str) -> etree._Element:
    return lxml.html.document_fromstring(data)


def body_of(root: etree._Element) -> etree._Element:
    body = root.find("body")
    return body if body is not None else root


# ------------------------------------------------------------------- readers

def read_epub(src: Path) -> Source:
    z = zipfile.ZipFile(src)
    names = set(z.namelist())
    container = etree.fromstring(z.read("META-INF/container.xml"))
    opf_path = container.find(".//{*}rootfile").get("full-path")
    opf = etree.fromstring(z.read(opf_path))

    def path(href: str) -> str:
        return posixpath.normpath(posixpath.join(posixpath.dirname(opf_path), unquote(href)))

    meta = opf.find("{*}metadata")
    dc = lambda tag: " & ".join(e.text.strip() for e in meta.iterfind("{*}" + tag) if e.text and e.text.strip())
    items = {it.get("id"): it for it in opf.iterfind("{*}manifest/{*}item")}
    props = lambda it: (it.get("properties") or "").split()

    nav = next((it for it in items.values() if "nav" in props(it)), None)
    spine = opf.find("{*}spine")
    docs = []
    for ref in spine.iterfind("{*}itemref"):
        it = items.get(ref.get("idref"))
        if it is None or it is nav or "html" not in (it.get("media-type") or ""):
            continue
        p = path(it.get("href"))
        if p in names:
            docs.append(Doc(p, body_of(parse_xhtml(z.read(p)))))

    toc: list[TocEntry] = []
    if nav is not None:
        npath = path(nav.get("href"))
        root = parse_xhtml(z.read(npath))
        navs = root.findall(".//nav")
        tnav = next((n for n in navs if "toc" in (n.get("epub-type") or "")), navs[0] if navs else None)
        ol = tnav.find(".//ol") if tnav is not None else None

        def walk_ol(ol) -> list[TocEntry]:
            out = []
            for li in ol.iterfind("li"):
                a = li.find(".//a[@href]")
                sub = li.find("ol")
                kids = walk_ol(sub) if sub is not None else []
                label = next((e for e in li if e.tag in ("a", "span")), a)
                if a is not None and label is not None and label.tag == "a":
                    out.append(TocEntry(" ".join("".join(label.itertext()).split()), resolve(npath, a.get("href")), kids))
                else:
                    out.extend(kids)
            return out
        toc = walk_ol(ol) if ol is not None else []
    elif spine.get("toc") in items:
        npath = path(items[spine.get("toc")].get("href"))
        ncx = etree.fromstring(z.read(npath))

        def walk_np(parent) -> list[TocEntry]:
            return [TocEntry(" ".join("".join(np.find("{*}navLabel").itertext()).split()),
                             resolve(npath, np.find("{*}content").get("src")), walk_np(np))
                    for np in parent.iterfind("{*}navPoint")]
        toc = walk_np(ncx.find("{*}navMap"))

    cover_item = next((it for it in items.values() if "cover-image" in props(it)), None)
    if cover_item is None:
        m = meta.find("{*}meta[@name='cover']")
        cover_item = items.get(m.get("content")) if m is not None else None
    if cover_item is None:
        cover_item = next((it for it in items.values() if (it.get("media-type") or "").startswith("image/")
                           and "cover" in (it.get("id", "") + it.get("href", "")).lower()), None)

    return Source(docs=docs, read=lambda p: z.read(p) if p in names else None,
                  title=dc("title"), author=dc("creator"), lang=dc("language"), toc=toc,
                  cover=path(cover_item.get("href")) if cover_item is not None else None)


def html_meta(root: etree._Element) -> dict:
    title = root.findtext(".//head/title") or ""
    author = root.find(".//head/meta[@name='author']")
    return {"title": " ".join(title.split()), "author": author.get("content", "") if author is not None else "",
            "lang": root.get("lang") or ""}


def read_html(src: Path) -> Source:
    root = parse_html(src.read_bytes())
    body = body_of(root)
    # an article page: keep its main content, not the site chrome around it
    for tag in ("main", "article"):
        found = body.findall(f".//{tag}")
        if len(found) == 1:
            body = found[0]
            break
    return Source(docs=[Doc(src.name, body)], read=file_reader(src.parent), **html_meta(root))


def read_markdown(src: Path) -> Source:
    from markdown_it import MarkdownIt
    from mdit_py_plugins.anchors import anchors_plugin
    from mdit_py_plugins.footnote import footnote_plugin
    from mdit_py_plugins.front_matter import front_matter_plugin

    md = (MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
          .use(footnote_plugin).use(front_matter_plugin).use(anchors_plugin, max_level=6))
    text = src.read_text(encoding="utf-8-sig")
    meta = {}
    for tok in md.parse(text):
        if tok.type == "front_matter":  # simple "key: value" lines; no YAML parser needed
            for line in tok.content.splitlines():
                k, sep, v = line.partition(":")
                if sep:
                    meta[k.strip().lower()] = v.strip().strip("\"'")
    body = body_of(parse_html(f"<html><body>{md.render(text)}</body></html>"))
    return Source(docs=[Doc(src.name, body)], read=file_reader(src.parent),
                  title=meta.get("title", ""), author=meta.get("author", ""), lang=meta.get("lang", ""))


DOCX_STYLES = """
p[style-name='Title'] => h1.doc-title:fresh
p[style-name='Subtitle'] => p.subtitle:fresh
p[style-name='Quote'] => blockquote > p:fresh
p[style-name='Intense Quote'] => blockquote > p:fresh
p[style-name='Code'] => pre:separator('\\n')
p[style-name='Source Code'] => pre:separator('\\n')
"""


def read_docx(src: Path) -> Source:
    import mammoth

    with open(src, "rb") as f:
        html = mammoth.convert_to_html(f, style_map=DOCX_STYLES).value
    body = body_of(parse_html(f"<html><body>{html}</body></html>"))
    meta = {}
    with zipfile.ZipFile(src) as z:
        if "docProps/core.xml" in z.namelist():
            core = etree.fromstring(z.read("docProps/core.xml"))
            meta = {k: (core.findtext(f"{{*}}{t}") or "").strip()
                    for k, t in (("title", "title"), ("author", "creator"), ("lang", "language"))}
    for h in body.findall(".//h1[@class='doc-title']"):
        meta["title"] = meta.get("title") or " ".join(h.text_content().split())
        h.drop_tree()
    return Source(docs=[Doc("document", body)], read=lambda p: None, **meta)


READERS = {".epub": read_epub, ".html": read_html, ".htm": read_html,
           ".md": read_markdown, ".markdown": read_markdown, ".docx": read_docx}
