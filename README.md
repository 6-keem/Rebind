<h1><img src="docs/images/icon.png" width="64" height="64" align="absmiddle" alt=""> Rebind</h1>

Re-typeset hard-to-read PDF and EPUB books into a clean book layout.

Rebind extracts the text, figures and structure of a book into a common format
([`docs/book-format.md`](docs/book-format.md)) and lays it out again with
[Paged.js](https://pagedjs.org) in the Chromium browser already installed on your machine,
producing a readable PDF in the theme of your choice.

![A PDF printed from a web page (left) and the same text re-typeset by Rebind in the classic theme (right)](docs/images/before-after.png)

<sub>Left: a sample article printed to PDF from Chrome. Right: the first two pages Rebind makes from it.</sub>

## Features

- **Inputs:** PDF, EPUB, HTML, Markdown and DOCX.
  - PDFs made by calibre (O'Reilly-style books) take a dedicated extractor; other PDFs take a
    generic one that infers headings, lists, code, tables and figures from the page.
  - Scanned PDFs with an OCR text layer are re-typeset from that layer: figures are cropped from
    the scan, and headings and chapters are inferred from line size and chapter title pages.
    Scans without a text layer are rejected.
- **Themes:** classic, modern, minimal, academic, B5 textbook, pocket, large print, A4 print and
  sepia, plus per-book style settings (any font installed on the machine).
- **Reader:** read the re-typeset book in the app and export the whole book or a chapter as PDF.
- **Translation:** export a book for translation by Claude Code (or any other tool), check the
  result, and re-typeset the translated book in the same layout. See [Translation](#translation).
- **UI languages:** Korean, English, Japanese and Simplified Chinese.

## Layout

| Path        | What                                                                                  |
| ----------- | ------------------------------------------------------------------------------------- |
| `rebind/`   | Python backend: FastAPI server, extractors, layout and PDF output, translation checks |
| `native/`   | `rebind_native`, the PDF character layer in Rust (PyO3 + maturin)                     |
| `web/`      | Static files for typesetting and the viewer (themes, Paged.js glue)                   |
| `frontend/` | React UI, built into `web/app/`                                                       |
| `desktop/`  | Tauri v2 desktop shell and the script that bundles the server                         |

## Development

Requirements: [uv](https://docs.astral.sh/uv/) (Python 3.13+), a Rust toolchain,
Node.js with [pnpm](https://pnpm.io), and Google Chrome, Microsoft Edge or another
Chromium-based browser.

```sh
uv sync                                    # Python deps; also builds native/ (needs Rust)
cd frontend && pnpm install && pnpm build  # UI into web/app, third-party assets into web/vendor
cd .. && uv run rebind                     # http://127.0.0.1:8765
```

`uv sync` rebuilds `rebind_native` whenever its Rust source changes.

For UI work, run `pnpm dev` in `frontend/` alongside the server; Vite proxies `/api`,
`/books` and `/static` to it (override with `REBIND_URL`). `pnpm lint` and `pnpm typecheck`
check the frontend.

Environment variables:

| Variable             | Default                    | Meaning                                       |
| -------------------- | -------------------------- | --------------------------------------------- |
| `REBIND_DATA`        | `./data`                   | Library folder (books are kept in `books/`)   |
| `REBIND_PORT`        | `8765`                     | Server port                                   |
| `REBIND_BROWSER`     | first Chrome/Edge found    | Path to the Chromium-based browser to use     |
| `REBIND_UPDATE_FEED` | none                       | URL of the update feed JSON (see `server.py`) |

## Desktop build

```sh
uv run python desktop/build_server.py   # builds the UI, then the server with PyInstaller
cd desktop && pnpm install && pnpm tauri build
```

`build_server.py` writes the frozen server to `desktop/build/server/`, which the Tauri app
bundles; run it on each target OS. The app uses the Chromium-based browser installed on the
machine, so none is bundled. Only macOS builds have been tested.

## Translation

The app calls no AI model itself. Translation is a round trip through a folder:

1. In the reader, choose a target language and export. Rebind writes
   `Documents/Rebind Translations/<title> (<language>)/` with each chapter's HTML in `source/`,
   a `CLAUDE.md` with the rules, a glossary file and `check.py`.
2. Run Claude Code in that folder (or translate by any other means). Translations go into
   `translated/` under the same file names; `python3 check.py <file>` checks one file and
   `python3 check.py` checks them all. The check rejects a file whose markup (ids, links,
   images, block structure, code) changed, and warns about lost numbers or untranslated text.
3. `python3 check.py --deliver` hands the result to Rebind, which checks it again, imports the
   chapters that pass, and re-typesets the translated book. If the app is closed, it imports the
   delivery the next time it starts.

Exporting again in the same language reuses the folder and keeps `translated/`, so work can be
resumed. A book keeps one translation; importing another language replaces it.

## License

Rebind is released under the [MIT License](LICENSE).

### Third-party software

Python packages: FastAPI (MIT), Uvicorn (BSD-3-Clause), lxml (BSD-3-Clause),
pypdfium2 and PDFium (Apache-2.0 / BSD-3-Clause), pdfplumber and pdfminer.six (MIT),
pypdf (BSD-3-Clause), Pillow (MIT-CMU), mammoth (BSD-2-Clause), markdown-it-py and
mdit-py-plugins (MIT), python-multipart (Apache-2.0), websockets (BSD-3-Clause).
The native extension uses PyO3 (Apache-2.0 / MIT); the desktop app uses Tauri (Apache-2.0 / MIT).

Web assets, copied into `web/vendor/` with their license files at build time:
Paged.js (MIT), PDF.js (Apache-2.0), and the fonts Source Serif 4, Source Sans 3,
JetBrains Mono, Noto Serif KR and Pretendard JP (SIL Open Font License 1.1).
