"""Local web app: upload a document, read it as a typeset book, download the PDF."""
from __future__ import annotations

import json
import os
import queue
import shutil
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import extract, fonts, layout, translation
from .errors import MessageError
from .render import DEFAULT_STYLE, book_style, layout_file, load_json, part_page, style_file, themes, view_page

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = Path(os.environ.get("REBIND_DATA", ROOT / "data")) / "books"
PORT = int(os.environ.get("REBIND_PORT", "8765"))
BASE_URL = f"http://127.0.0.1:{PORT}"

APP = WEB / "app"  # built React UI (frontend/)
FORMATS = {".pdf", ".epub", ".html", ".htm", ".md", ".markdown", ".docx"}

app = FastAPI(title="rebind")
app.mount("/static", StaticFiles(directory=WEB), name="static")
if (APP / "assets").exists():
    app.mount("/assets", StaticFiles(directory=APP / "assets"), name="assets")
# jobs: ("convert", bid) runs conversion then layout; ("layout", bid) only re-typesets (the
# translation too, if there is one); ("translation", bid) typesets only the translation
jobs: "queue.Queue[tuple[str, str]]" = queue.Queue()


def status_path(bid: str) -> Path:
    return DATA / bid / "status.json"


def write_atomic(path: Path, text: str):
    """Write via a temp file + rename so a concurrent reader never sees a half-written file."""
    tmp = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def set_status(bid: str, **kw):
    """message is a Korean UI string (the frontend's i18n key); message_vars fill its {placeholders}."""
    if "message" in kw:
        kw.setdefault("message_vars", None)
    cur = load_json(status_path(bid), {})
    cur.update(kw, updated=time.time())
    write_atomic(status_path(bid), json.dumps(cur, ensure_ascii=False))


def source_of(d: Path) -> Path:
    return next(p for p in d.iterdir() if p.stem == "source")


def convert_source(src: Path, out: Path, progress):
    """Pick the converter for the file: O'Reilly-style PDF, generic PDF, or a structured document."""
    if src.suffix == ".pdf":
        from . import extract_generic
        if extract_generic.detect(src) == "oreilly":
            return extract.convert(src, out, progress)
        return extract_generic.convert(src, out, progress)
    from . import importers
    return importers.convert(src, out, progress)


def worker():
    while True:
        kind, bid = jobs.get()
        d = DATA / bid
        if not d.exists():  # deleted while queued
            continue
        try:
            lo = 0.0
            if kind == "convert":
                set_status(bid, state="extracting", progress=0.0, message="문서 분석 시작")
                convert_source(source_of(d), d,
                               lambda p, m, v=None: set_status(bid, state="extracting", progress=p * 0.25,
                                                                message=m, message_vars=v))
                lo = 0.25
            # "original": only the original was restyled; "translation": only the translation
            has_tr = kind not in ("convert", "original") and bool(translation.stored_parts(d))
            # with a translation, the original takes the first half of the bar and the translation the rest
            mid = lo + (1 - lo) / 2 if has_tr else 1.0
            if kind != "translation":
                set_status(bid, state="layout", progress=lo, message="조판 시작")
                layout.build(d, BASE_URL, lambda p, m, v=None: set_status(bid, state="layout", progress=lo + p * (mid - lo),
                                                                       message=m, message_vars=v))
            else:
                mid = 0.0
            if has_tr:
                layout.build(d, BASE_URL, lambda p, m, v=None: set_status(bid, state="layout", progress=mid + p * (1 - mid),
                                                                       message=f"번역본 {m}", message_vars=v),
                             translated=True)
            set_status(bid, state="ready", progress=1.0, message="완료")
        except MessageError as e:
            traceback.print_exc()
            set_status(bid, state="error", message=e.message, message_vars=e.vars)
        except Exception as e:  # surface the failure in the UI
            traceback.print_exc()
            set_status(bid, state="error", message=f"{type(e).__name__}: {e}")


@app.get("/", response_class=HTMLResponse)
def index():
    if not (APP / "index.html").exists():
        return "<p>UI가 빌드되지 않았습니다. <code>cd frontend &amp;&amp; pnpm install &amp;&amp; pnpm build</code></p>"
    # no-cache: a stale index.html would keep loading the previous build's assets
    return HTMLResponse((APP / "index.html").read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache"})


@app.post("/api/books")
async def upload(file: UploadFile):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in FORMATS:
        raise HTTPException(400, "PDF, EPUB, HTML, Markdown, DOCX 파일만 올릴 수 있습니다")
    bid = uuid.uuid4().hex[:10]
    d = DATA / bid
    d.mkdir(parents=True)
    with open(d / f"source{ext}", "wb") as f:
        shutil.copyfileobj(file.file, f)
    set_status(bid, state="queued", progress=0.0, message="대기 중", filename=file.filename,
               format=ext.lstrip("."), created=time.time())
    jobs.put(("convert", bid))
    return {"id": bid}


# ---- updates --------------------------------------------------------------------------
# Releases are published on GitHub; the feed is its latest-release API (tag, notes, assets).
# REBIND_UPDATE_FEED may point elsewhere, also at a JSON file like
#   {"version": "0.2.0", "notes": "…", "url": "https://…/rebind-0.2.0.dmg"}
# optionally per platform: {"version": …, "notes": …, "downloads": {"mac": url, "windows": url}}
UPDATE_FEED = "https://api.github.com/repos/6-keem/Rebind/releases/latest"
# installer of each platform among a GitHub release's assets
ASSET_TYPES = {"mac": (".dmg",), "windows": (".msi", ".exe"), "linux": (".AppImage", ".deb")}
_update_url: str | None = None  # download link from the last check


def app_version() -> str:
    if v := os.environ.get("REBIND_VERSION"):
        return v
    try:
        from importlib.metadata import version

        return version("rebind")
    except Exception:
        return "dev"


def _vtuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("-")[0].split(".") if x.isdigit())


@app.get("/api/version")
def get_version():
    return {"version": app_version()}


@app.get("/api/update")
def check_update():
    current = app_version()
    feed = os.environ.get("REBIND_UPDATE_FEED") or UPDATE_FEED
    if not feed:
        return {"current": current, "configured": False}
    import urllib.error
    import urllib.request

    plat = "mac" if sys.platform == "darwin" else "windows" if sys.platform == "win32" else "linux"
    try:
        req = urllib.request.Request(feed, headers={"Accept": "application/vnd.github+json", "User-Agent": "Rebind"})
        with urllib.request.urlopen(req, timeout=10) as r:
            info = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404 and "api.github.com" in feed:  # nothing released yet
            return {"current": current, "configured": True, "latest": "", "available": False, "notes": "", "url": None}
        raise HTTPException(502, {"message": "업데이트 정보를 받지 못했습니다: {error}", "vars": {"error": str(e)}}) from e
    except Exception as e:
        raise HTTPException(502, {"message": "업데이트 정보를 받지 못했습니다: {error}", "vars": {"error": str(e)}}) from e
    if "tag_name" in info:  # a GitHub release
        assets = [a.get("browser_download_url", "") for a in info.get("assets") or []]
        info = {"version": info["tag_name"].lstrip("v"), "notes": info.get("body") or "",
                "url": next((u for u in assets if u.endswith(ASSET_TYPES[plat])), info.get("html_url"))}
    latest = str(info.get("version", ""))
    url = (info.get("downloads") or {}).get(plat) or info.get("url")
    global _update_url
    _update_url = url
    return {
        "current": current,
        "configured": True,
        "latest": latest,
        "available": bool(latest) and _vtuple(latest) > _vtuple(current),
        "notes": info.get("notes", ""),
        "url": url,
    }


@app.post("/api/update/download")
def open_update():
    """Open the release download in the default browser (the app webview can't)."""
    if not _update_url:
        raise HTTPException(400, "먼저 업데이트를 확인하세요")
    import webbrowser

    webbrowser.open(_update_url)
    return {"ok": True}


@app.get("/api/books")
def list_books(trash: bool = False):
    """Books on the shelf, or with trash=true the ones in the trash."""
    out = []
    if DATA.exists():
        for d in DATA.iterdir():
            st = load_json(d / "status.json")
            if not st or bool(st.get("trashed")) != trash:
                continue
            book = load_json(d / "book.json", {})
            style = d / "style.json"
            out.append({"id": d.name, "title": book.get("title") or st.get("filename"), "author": book.get("author", ""),
                        "has_pdf": (d / "book.pdf").exists(),
                        "cover": f"/books/{d.name}/cover" if cover_source(d, book) else None,
                        "edited": style.stat().st_mtime if style.exists() else st.get("created"),
                        **{k: st.get(k) for k in ("state", "progress", "message", "message_vars", "filename", "format",
                                                  "created", "opened", "trashed")}})
    out.sort(key=lambda b: b.get("created") or 0, reverse=True)
    return out


@app.get("/api/books/{bid}")
def get_book(bid: str):
    d = DATA / bid
    book = load_json(d / "book.json")
    if not book:
        raise HTTPException(404)
    return {"id": bid, **book, "layout": load_json(d / "layout.json", {}), "status": load_json(d / "status.json", {}),
            "style": book_style(d), "has_pdf": (d / "book.pdf").exists(), "translation": translation_info(d, book)}


def translation_info(d: Path, book: dict) -> dict | None:
    """What the reader needs for the translated view; None before anything was exported or imported."""
    export = load_json(d / "translation" / "export.json")
    parts = translation.stored_parts(d)
    if not parts and not export:
        return None
    tr = translation.translated_book(d, book) if parts else None
    return {"parts": parts, "exported": export and export.get("path"),
            "lang": (export or {}).get("lang") or translation.titles(d).get("lang") or translation.LANG,
            "report": load_json(d / "translation" / "report.json"),
            "title": tr and tr["title"], "book_parts": tr and tr["parts"],
            "layout": load_json(layout_file(d, translated=True), {}), "has_pdf": (d / "book.tr.pdf").exists(),
            "style": book_style(d, translated=True)}


def reveal(path: Path):
    """Show a file or folder in Finder / Explorer (the server runs on the user's own machine)."""
    import subprocess
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    elif os.name == "nt":
        subprocess.Popen(["explorer", f"/select,{path}"])


def export_dir(d: Path) -> Path | None:
    p = (load_json(d / "translation" / "export.json") or {}).get("path")
    return Path(p) if p else None


class ExportReq(BaseModel):
    lang: str = translation.LANG
    ui_lang: str = "ko"  # language of CLAUDE.md and check.py's output


@app.post("/api/books/{bid}/translation/export")
def export_translation(bid: str, req: ExportReq | None = None):
    """Write the folder to translate in (Documents/Rebind Translations/<title> (<lang>)).
    Exporting again in the same language reuses the folder and keeps translated/."""
    req = req or ExportReq()
    lang, ui_lang = req.lang, translation.ui_lang(req.ui_lang)
    if lang not in translation.LANGS:
        raise HTTPException(400, {"message": "지원하지 않는 언어입니다: {lang}", "vars": {"lang": lang}})
    d = book_dir(bid)
    book = load_json(d / "book.json")
    prev = load_json(d / "translation" / "export.json") or {}
    same = prev.get("path") and prev.get("lang", translation.LANG) == lang
    dest = Path(prev["path"]) if same else (
        Path.home() / "Documents" / "Rebind Translations"
        / f"{translation.safe_name(book['title'])} ({translation.LANGS[lang]})")
    translation.export(d, book, dest, lang, ui_lang)
    (d / "translation").mkdir(exist_ok=True)
    write_atomic(d / "translation" / "export.json",
                 json.dumps({"path": str(dest), "lang": lang, "ui_lang": ui_lang}, ensure_ascii=False))
    return {"path": str(dest)}


@app.post("/api/books/{bid}/translation/reveal")
def reveal_translation(bid: str):
    dest = export_dir(book_dir(bid))
    if not dest or not dest.exists():
        raise HTTPException(404, "내보낸 번역 폴더가 없습니다")
    reveal(dest / "CLAUDE.md")
    return {"ok": True}


class ImportReq(BaseModel):
    ui_lang: str | None = None  # language of the report's messages; default: the export's


@app.post("/api/books/{bid}/translation/import")
def import_translation(bid: str, req: ImportReq | None = None):
    """Take the valid parts from the export folder's translated/, then typeset the translation."""
    d = book_dir(bid)
    dest = export_dir(d)
    if not dest or not (dest / "translated").exists():
        raise HTTPException(400, "먼저 번역용으로 내보내세요")
    return import_from(bid, dest / "translated", req and req.ui_lang)


def import_from(bid: str, tr_dir: Path, ui_lang: str | None = None) -> dict:
    """Import tr_dir into the book, keep the report for the reader, and typeset the translation."""
    d = book_dir(bid)
    export = load_json(d / "translation" / "export.json") or {}
    lang = export.get("lang") or translation.LANG
    ui_lang = translation.ui_lang(ui_lang or export.get("ui_lang"))
    report = translation.import_folder(d, load_json(d / "book.json"), tr_dir, lang, ui_lang)
    report["at"] = time.time()
    write_atomic(d / "translation" / "report.json", json.dumps(report, ensure_ascii=False))
    if report["imported"]:
        set_status(bid, state="layout", progress=0.0, message="번역본 조판 대기 중")
        jobs.put(("translation", bid))
    return report


def watch_inboxes():
    """Import what check.py --deliver handed over (Claude Code runs it when it finishes)."""
    while True:
        time.sleep(2)
        for box in DATA.glob("*/translation/inbox"):
            bid = box.parent.parent.name
            try:
                import_from(bid, box)
            except Exception as e:  # a bad delivery must not stop the watcher
                print(f"번역본 가져오기 실패 {bid}: {e}", file=sys.stderr)
            finally:
                shutil.rmtree(box, ignore_errors=True)


@app.post("/api/books/{bid}/opened")
def mark_opened(bid: str):
    """Remember when the book was last opened (for the library's sort)."""
    book_dir(bid)
    write_status_field(bid, "opened", time.time())
    return {"ok": True}


@app.get("/api/themes")
def list_themes():
    return themes()


class Style(BaseModel):
    theme: str = DEFAULT_STYLE["theme"]
    css: str = ""
    font: str = ""  # installed font family for the body text; "" = the theme's
    dark: bool = False  # light text on dark pages (dark.css)


def book_dir(bid: str) -> Path:
    d = DATA / bid
    if not (d / "book.json").exists() or d.parent != DATA:
        raise HTTPException(404)
    return d


@app.get("/api/fonts")
def installed_fonts(lang: str = ""):
    """Installed font families that can set text in lang (all of them for Latin languages)."""
    return fonts.for_lang(lang)


@app.put("/api/books/{bid}/style")
def save_style(bid: str, style: Style, translated: bool = False):
    """Save one edition's style and typeset that edition again (its current PDF stays until the new
    one is ready). The other edition keeps its look."""
    d = book_dir(bid)
    if not any(t["id"] == style.theme for t in themes()):
        raise HTTPException(400, "없는 테마입니다")
    if not translated and not style_file(d, True).exists():
        # the translation followed the original's style until now: pin what it has
        style_file(d, True).write_text(json.dumps(book_style(d, translated=True)), encoding="utf-8")
    style_file(d, translated).write_text(style.model_dump_json(), encoding="utf-8")
    style_file(d, translated, draft=True).unlink(missing_ok=True)
    set_status(bid, state="layout", progress=0.0, message="다시 조판 대기 중")
    jobs.put(("translation" if translated else "original", bid))
    return {"ok": True}


class Meta(BaseModel):
    title: str
    author: str = ""


@app.put("/api/books/{bid}/meta")
def save_meta(bid: str, meta: Meta):
    """Rename the book, then typeset again: running heads and the PDF's metadata carry the title."""
    d = book_dir(bid)
    title = meta.title.strip()
    if not title:
        raise HTTPException(400, "제목을 입력하세요")
    book = load_json(d / "book.json")
    book["title"], book["author"] = title, meta.author.strip()
    (d / "book.json").write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")
    set_status(bid, state="layout", progress=0.0, message="다시 조판 대기 중")
    jobs.put(("layout", bid))
    return {"ok": True}


@app.put("/api/books/{bid}/draft")
def save_draft(bid: str, style: Style, translated: bool = False):
    """Unsaved style for previews: /books/{bid}/render/{key}?draft=1"""
    d = book_dir(bid)
    style_file(d, translated, draft=True).write_text(style.model_dump_json(), encoding="utf-8")
    return {"ok": True}


def write_status_field(bid: str, key: str, value):
    """Change one status field without touching `updated` (that tracks conversion progress)."""
    cur = load_json(status_path(bid), {})
    cur[key] = value
    write_atomic(status_path(bid), json.dumps(cur, ensure_ascii=False))


@app.delete("/api/books/{bid}")
def delete_book(bid: str, permanent: bool = False):
    """Move the book to the trash; permanent=true deletes it for good."""
    d = DATA / bid
    if not d.exists() or d.parent != DATA:
        raise HTTPException(404)
    if permanent:
        shutil.rmtree(d)
    else:
        write_status_field(bid, "trashed", time.time())
    return {"ok": True}


@app.post("/api/books/{bid}/restore")
def restore_book(bid: str):
    d = DATA / bid
    if not d.exists() or d.parent != DATA:
        raise HTTPException(404)
    write_status_field(bid, "trashed", None)
    return {"ok": True}


@app.get("/books/{bid}/render/{key}", response_class=HTMLResponse)
def render(bid: str, key: str, start: int | None = None, style: str | None = None,
           build: bool = False, draft: bool = False, translated: bool = False):
    return part_page(book_dir(bid), key, start, style, building=build, draft=draft, translated=translated)


@app.get("/books/{bid}/view/{key}", response_class=HTMLResponse)
def view(bid: str, key: str, translated: bool = False):
    """What the reader shows: the part's PDF, or until it has one, the live layout."""
    d = book_dir(bid)
    return view_page(d, key, translated) or part_page(d, key, translated=translated)


@app.get("/books/{bid}/part/{key}.pdf")
def part_pdf(bid: str, key: str, translated: bool = False):
    p = book_dir(bid) / ("pdf.tr" if translated else "pdf") / f"{Path(key).name}.pdf"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="application/pdf")


@app.get("/books/{bid}/img/{name}")
def image(bid: str, name: str):
    p = DATA / bid / "img" / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


def cover_source(d: Path, book: dict) -> Path | None:
    """The book's cover image, else the first page of its PDF."""
    src = next((p.get("cover") for p in book.get("parts", []) if p.get("kind") == "cover" and p.get("cover")), None)
    if src and (d / "img" / Path(src).name).exists():
        return d / "img" / Path(src).name
    if (d / "book.pdf").exists():
        return d / "book.pdf"
    return None


@app.get("/books/{bid}/cover")
def cover(bid: str):
    d = book_dir(bid)
    src = cover_source(d, load_json(d / "book.json", {}))
    if not src:
        raise HTTPException(404)
    if src.suffix != ".pdf":
        return FileResponse(src)
    thumb = d / "cover.png"
    if not thumb.exists() or thumb.stat().st_mtime < src.stat().st_mtime:
        import pypdfium2 as pdfium
        pdfium.PdfDocument(str(src))[0].render(scale=1).to_pil().save(thumb)
    return FileResponse(thumb)


@app.get("/books/{bid}/book.pdf")
def download(bid: str, translated: bool = False, label: str = "번역"):
    """label: the translation's file name suffix, in the UI language"""
    p = DATA / bid / ("book.tr.pdf" if translated else "book.pdf")
    if not p.exists():
        raise HTTPException(404, "아직 PDF가 만들어지지 않았습니다")
    book = load_json(DATA / bid / "book.json", {})
    title = (translation.titles(DATA / bid).get("book") if translated else None) or book.get("title") or "book"
    name = title.replace("/", "-") + (f" ({label.replace('/', '-')}).pdf" if translated else " (book layout).pdf")
    return FileResponse(p, media_type="application/pdf", filename=name)


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    # resume anything interrupted by a restart
    for d in DATA.iterdir():
        st = load_json(d / "status.json", {})
        if st.get("state") in ("queued", "extracting"):
            jobs.put(("convert", d.name))
        elif st.get("state") == "layout":
            jobs.put(("layout" if (d / "book.json").exists() else "convert", d.name))
        elif st.get("state") == "ready" and (d / "book.json").exists() and not st.get("trashed") \
                and load_json(d / "layout.json", {}).get("v") != layout.LAYOUT_VERSION:
            # typeset by an earlier version of the app: the PDF no longer matches the current CSS
            set_status(d.name, state="layout", progress=0.0, message="다시 조판 대기 중")
            jobs.put(("layout", d.name))
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=watch_inboxes, daemon=True).start()
    if os.environ.get("REBIND_EXIT_WITH_PARENT"):
        # the desktop app holds our stdin open; EOF means it quit or crashed, so don't outlive it
        def watch_parent():
            sys.stdin.read()
            os._exit(0)
        threading.Thread(target=watch_parent, daemon=True).start()
    print(f"rebind → {BASE_URL}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
