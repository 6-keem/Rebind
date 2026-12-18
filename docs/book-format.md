# Converted book format (book.json, parts/*.html)

Every converter (calibre/O'Reilly PDF, generic PDF, EPUB/HTML/Markdown/DOCX) produces the same output.
Typesetting (`layout.py`, `render.py`, `web/render.js`) and the theme CSS rely on this format only.

## Output folder

```
<book_dir>/
  book.json          book metadata and the list of parts
  parts/<key>.html   body fragment per part (block elements only, no <html> or <body>)
  img/<name>         figures, referenced from HTML as "img/<name>"
```

## Converter function

```python
def convert(src: Path, out_dir: Path, progress: Callable[[float, str], None]) -> dict
```

- Calls `progress(0.0–1.0, "short status message")` from time to time.
- Writes `book.json` and returns its contents.

## book.json

```json
{
  "title": "Book title",
  "author": "Author",
  "lang": "en",
  "parts": [
    {"key": "cover", "kind": "cover", "title": "Cover", "num": null, "cover": "img/cover.jpg", "opener_id": null, "headings": []},
    {"key": "front", "kind": "front", "title": "Front Matter", "num": null, "opener_id": null, "headings": []},
    {"key": "preface", "kind": "preface", "title": "Preface", "num": null, "opener_id": "n12", "headings": [...]},
    {"key": "toc", "kind": "toc", "title": "Contents", "num": null, "headings": []},
    {"key": "ch01", "kind": "chapter", "title": "Trade-Offs in ...", "num": 1, "opener_id": "n1",
     "headings": [{"id": "n3", "level": 2, "num": "1.1", "text": "Operational Versus ..."},
                  {"id": "n4", "level": 3, "num": "1.1.1", "text": "..."}]},
    {"key": "glossary", "kind": "back", "title": "Glossary", ...},
    {"key": "index", "kind": "index", "title": "Index", ...}
  ]
}
```

- `parts` are in reading order.
- `key`: lowercase ASCII letters, digits, `-` and `_`, usable as a file name. Unique within the book.
- `kind`
  - `cover`: a single cover image. Put its path in `cover` and leave `parts/cover.html` as an empty string.
  - `front`: title page, copyright, dedication and other front pages turned without running heads. Roman page numbers.
  - `preface`: preface. Roman page numbers.
  - `toc`: the converter writes no body. Add the entry and the typesetting step fills in the contents. Place it right after `front`/`preface`, or first (after the cover) if there are none.
  - `chapter`: a chapter. `num` starts at 1. Gets a chapter opener ("01") and running heads.
  - `back`: appendices, glossary, about the author, and so on.
  - `index`: index. Set in two columns.
- A short document with no chapters (a report, a paper) gets a single `chapter` with `num: 1`.
- `opener_id`: id pointing at the start of the part (the chapter opener). Used when a link elsewhere points at "this chapter".
- `headings`: shown in the table of contents and the reader sidebar. Only the body's `h2` and `h3`. `num` is `null` when there is no number.

## Part HTML

The part's title is not in the body. The typesetting step builds the chapter opener from `title`.

### ids and links

- Every `id` must be unique **across the whole book** (e.g. `n1`, `n2`, … from a global counter).
- Link within a part: `<a class="xref" href="#n12" data-part="ch03">…</a>`
- Links to another part look the same, with `data-part` set to the target part's key. Without `data-part`, links between parts do not work in the PDF.
- External link: `<a class="ext" href="https://…">…</a>`

### Block elements

| Element | Markup |
|---|---|
| Section heading | `<h2 id="n3"><span class="num">1.1</span> Title</h2>` (omit `span.num` when unnumbered) |
| Subsection | `<h3 id="…"><span class="num">1.1.1</span> …</h3>`, `<h4>` likewise |
| Paragraph | `<p>…</p>`. Indented `p.indent1`–`p.indent3`, centered `p.center`, subtitle `p.subtitle`, defined term `p.term` |
| Page break | `<div class="pagebreak"></div>` (mostly in `front`) |
| List | `<ul><li><p>…</p></li></ul>`, `<ol start="3"><li><p>…</p></li></ol>`. Wrap item content in `<p>` |
| Quotation | `<blockquote><p><em>…</em></p><p class="attrib">—Source</p></blockquote>` |
| Sidebar | `<aside class="sidebar" id="…"><h5>Title</h5><p>…</p></aside>` |
| Note box | `<aside class="note note-note"><div class="note-body"><p>…</p></div></aside>`. Also `note-tip` and `note-warning` |
| Figure | `<figure class="fig" id="…"><img src="img/a.png" style="width:80%" alt=""/><figcaption><b class="label">Figure 1-1.</b> Caption</figcaption></figure>`. `width` is a percentage of the text width (when the original size is known); otherwise omit it |
| Table | `<figure class="table" id="…"><figcaption><b class="label">Table 1-1.</b> …</figcaption><table><thead><tr><th>…</th></tr></thead><tbody><tr><td>…</td></tr></tbody></table></figure>` |
| Code | `<div class="example" id="…"><div class="caption"><b class="label">Example 3-1.</b> …</div><pre><code><span class="ln">one line</span><span class="ln">next line</span></code></pre></div>`. Omit the caption when there is none. **One `span.ln` per line** (needed for long code to break across pages). An empty line is an empty `span.ln`. Colors use `<span style="color:#…">` |
| Code callout | `<span class="callout">❶</span>` |
| Notes and references | In the text, superscript `<sup class="cite">[<a class="cite" href="#n2" data-part="ch01">1</a>]</sup>`; at the end of the part, `<h2 class="refs-head" id="…">References</h2><ol class="refs"><li id="n2" value="1">…</li></ol>`. Footnotes are collected at the end of the part in the same form (with a `refs-head` title such as "Notes") |
| Index | `<h3 class="letter">A</h3><p>entry, <a class="ixref" href="#…" data-part="ch08">…</a></p>`, subentries `<ul><li><p>…</p></li></ul>` |

### Inline elements

`<em>`, `<strong>`, `<code>`, `<sup>`, `<sub>`, `<a>`. No other tags and no `style` attributes (except code colors and figure widths).

## What user CSS can target

All of the classes and elements above, plus:

- `body.kind-chapter`, `body.kind-front`, `body.kind-index`, etc.: styles per part kind
- `.opener`, `.opener .op-num`, `.opener .op-title`, `.opener .rule`: chapter opener
- `.plain-opener h1`: first heading of a part that is not a chapter
- `.runhead`, `.runhead .folio`, `.rh-left`, `.rh-right`: running heads and page numbers
- `.toc-ch`, `.toc-row.l2`, `.toc-row.l3`: table of contents
- `@page { size: …; margin: … }`, `@page :left`, `@page :right`: page size and margins
- CSS variables `--serif`, `--sans`, `--mono`: fonts
