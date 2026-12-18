"""Translation round trip: export a book's chapters for translation, import the result.

The app does not call any AI itself. Export writes a folder with each part's HTML and a
CLAUDE.md with the rules; the user runs Claude Code (or anything else) in that folder,
which writes translated/<key>.html. Import checks that every translated file kept the
markup (ids, links, images, block structure) and stores it beside the original:

    <book>/translation/parts/<key>.html
    <book>/translation/titles.json   {"lang", "book", "parts": {key: title}}

The reader and the PDF then use a translated view of the book (translated_book).
"""
from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path

import lxml.html

from . import translation_check
from .render import load_json

# languages a book can be translated into (code -> name as written in that language)
LANGS = {"ko": "한국어", "en": "English", "ja": "日本語", "zh": "简体中文"}
LANG = "ko"  # default
# block-level structure must survive translation one for one; inline tags may move
BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "dl", "dt", "dd", "figure",
          "figcaption", "img", "pre", "table", "thead", "tbody", "tr", "td", "th", "blockquote",
          "aside", "div", "section", "hr"}

INSTRUCTIONS = """\
# 번역 작업 안내

이 폴더는 Rebind에서 내보낸 책 「{title}」입니다. `source/`의 파일을 {lang_name}로 번역합니다.

**목표: 번역 → 검증·수정 → Rebind로 보내기 → Rebind가 번역본을 원본과 같은 모양으로 다시 조판하는 것까지.**
마지막 단계의 `python3 check.py --deliver`가 "✓ 번역본 조판이 끝났습니다"를 출력해야 작업이 끝난 것입니다.

## 할 일

1. `source/titles.json`을 번역해 `translated/titles.json`으로 저장합니다. 키와 구조는 그대로 두고 값(제목)만 번역합니다.
2. `source/`의 각 `.html` 파일을 번역해 `translated/`에 같은 파일 이름으로 저장합니다.
   - 이미 `translated/`에 있는 파일은 끝까지 번역된 것이면 건너뜁니다(이어서 작업할 때).
   - 파일이 길면 앞에서부터 나눠 번역해 이어 붙여도 됩니다. 단, 마지막에는 원본의 모든 내용이 들어 있어야 합니다.
   - 파일 하나를 저장할 때마다 `python3 check.py <파일 이름>`을 실행해 오류를 바로 고칩니다.
3. 용어는 `glossary.md`에 정리하며 책 전체에서 같은 번역어를 씁니다(처음 정한 번역어를 기록하고 계속 따릅니다).
4. **최종 검증.** 모든 파일을 마치면 `python3 check.py`로 전체를 검사합니다.
   - 오류(✗)가 있으면 해당 파일을 고치고 다시 실행합니다. **오류가 하나도 없을 때까지 반복합니다.** 오류가 남은 장은 가져오지 않습니다.
   - 경고는 원문과 비교해 실제 문제(빠진 숫자, 빠뜨린 문장, 번역하지 않은 문단)만 고칩니다.
     규칙상 원문 그대로 두는 것(참고문헌, 제품명, 코드)에 대한 경고는 그대로 둡니다.
5. **보내기.** `python3 check.py --deliver`를 실행합니다. Rebind가 다시 검사해 가져가고 조판까지 하는 동안 기다리며
   결과를 출력합니다. Rebind가 거부한 장이 있으면 출력된 오류를 고친 뒤 `--deliver`를 다시 실행합니다.
   Rebind가 꺼져 있으면 그렇게 알려 주고 끝나며, 앱을 열면 자동으로 가져갑니다.

## 반드시 지킬 규칙 (어기면 그 장은 가져오지 못합니다)

- **HTML 태그와 속성은 한 글자도 바꾸지 않습니다.** `id`, `class`, `href`, `src`, `data-*`를 그대로 두고,
  태그를 추가·삭제·병합하지 않습니다. 태그 사이의 텍스트만 번역합니다.
- 문단(`<p>`), 제목, 목록 항목, 그림, 표의 개수와 순서를 원본과 똑같이 유지합니다. 문단을 합치거나 나누지 않습니다.
- `<pre>`, `<code>`, `<svg>`, `<math>` 안은 한 글자도 바꾸지 않습니다(코드, 명령어, 식별자, 수식, 도형).
- 표는 셀 안의 글만 번역하고 행·열은 그대로 둡니다. 그림(`<img>`)은 건드리지 않습니다.
- URL은 번역하지 않습니다. 본문의 수치(연도, 값, 단위)는 바꾸지 않습니다(1,000,000 → 100만처럼 표기만 바꾸는 것은 됩니다).
- `<span class="num">1.1</span>` 같은 번호, 각주·참고문헌 번호(`[1]`)는 그대로 둡니다.
- 참고문헌(References) 항목의 저자명, 논문·책 제목, 출판 정보는 원문 그대로 둡니다.
- `<em>`, `<b>` 같은 강조 태그는 번역문에서 자연스러운 위치로 옮겨도 되지만, 개수는 유지합니다.

## 문체

- 기술서 번역체가 아닌 자연스러운 {lang_name} 문장으로, 원문의 뜻을 빠짐없이 옮깁니다.
- 널리 쓰이는 기술 용어는 업계에서 쓰는 표기를 따르고, 처음 나올 때 필요하면 원어를 괄호로 병기합니다.
"""


# ---------------------------------------------------------------- views

def stored_parts(book_dir: Path) -> list[str]:
    """Keys of the parts that have an imported translation."""
    d = book_dir / "translation" / "parts"
    return sorted(p.stem for p in d.glob("*.html")) if d.exists() else []


def titles(book_dir: Path) -> dict:
    return load_json(book_dir / "translation" / "titles.json", {}) or {}


def part_html(book_dir: Path, key: str) -> Path:
    """The translated part if there is one, else the original."""
    tr = book_dir / "translation" / "parts" / f"{key}.html"
    return tr if tr.exists() else book_dir / "parts" / f"{key}.html"


def heading_texts(html: str) -> dict[str, str]:
    """id -> heading text (without its number span) for h1-h6 in a part."""
    out = {}
    for h in _root(html).iter("h1", "h2", "h3", "h4", "h5", "h6"):
        if not h.get("id"):
            continue
        h = copy.deepcopy(h)
        for num in h.find_class("num"):
            num.drop_tree()
        out[h.get("id")] = " ".join(h.text_content().split())
    return out


def translated_book(book_dir: Path, book: dict) -> dict:
    """book.json as the translation reads: translated book, part and heading titles.
    Parts without a translation keep their original text."""
    t = titles(book_dir)
    out = copy.deepcopy(book)
    out["title"] = t.get("book") or book["title"]
    out["lang"] = t.get("lang") or LANG
    part_titles = t.get("parts", {})
    for part in out["parts"]:
        key = part["key"]
        if part_titles.get(key):
            part["title"] = part_titles[key]
        tr = book_dir / "translation" / "parts" / f"{key}.html"
        if tr.exists() and part.get("headings"):
            texts = heading_texts(tr.read_text(encoding="utf-8"))
            for h in part["headings"]:
                h["text"] = texts.get(h["id"]) or h["text"]
    return out


# ---------------------------------------------------------------- export

def exportable(book: dict, book_dir: Path) -> list[dict]:
    return [p for p in book["parts"] if (book_dir / "parts" / f"{p['key']}.html").exists()]


def export(book_dir: Path, book: dict, dest: Path, lang: str = LANG) -> Path:
    """Write the translation folder (source/, translated/, CLAUDE.md) to dest."""
    (dest / "source").mkdir(parents=True, exist_ok=True)
    (dest / "translated").mkdir(exist_ok=True)
    parts = exportable(book, book_dir)
    for p in parts:
        shutil.copyfile(book_dir / "parts" / f"{p['key']}.html", dest / "source" / f"{p['key']}.html")
    src_titles = {"book": book["title"], "parts": {p["key"]: p["title"] for p in parts}}
    (dest / "source" / "titles.json").write_text(json.dumps(src_titles, ensure_ascii=False, indent=2), encoding="utf-8")
    (dest / "CLAUDE.md").write_text(INSTRUCTIONS.format(title=book["title"], lang_name=LANGS[lang]), encoding="utf-8")
    shutil.copyfile(Path(translation_check.__file__), dest / "check.py")
    # where check.py --deliver hands the result over (the app imports it from there)
    (dest / "rebind.json").write_text(json.dumps({"inbox": str(inbox(book_dir))}, ensure_ascii=False), encoding="utf-8")
    glossary = dest / "glossary.md"
    if not glossary.exists():
        glossary.write_text("# 용어집\n\n| 원어 | 번역어 | 메모 |\n|---|---|---|\n", encoding="utf-8")
    return dest


# ---------------------------------------------------------------- import

def _root(html: str):
    return lxml.html.fragment_fromstring(html, create_parent="div")


def _text(root) -> str:
    return " ".join(root.text_content().split())


def check(source: str, translated: str) -> tuple[list[str], list[str]]:
    """(errors, warnings): see translation_check.py, which is also shipped as the folder's check.py."""
    return translation_check.check(source, translated)


def inbox(book_dir: Path) -> Path:
    """Where check.py --deliver puts finished translations for the app to import."""
    return book_dir / "translation" / "inbox"


def import_folder(book_dir: Path, book: dict, tr_dir: Path, lang: str = LANG) -> dict:
    """Copy every valid translated part from tr_dir (<key>.html, titles.json) into the book.
    Only files named after the book's parts are read; anything else in tr_dir is ignored.
    Returns {"imported": [...], "untranslated": [...], "missing": [...], "broken": [{key, title, reason}]}."""
    out_dir = book_dir / "translation" / "parts"
    if titles(book_dir).get("lang", lang) != lang:
        # a book keeps one translation: switching language replaces the earlier one
        shutil.rmtree(out_dir, ignore_errors=True)
        (book_dir / "translation" / "titles.json").unlink(missing_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"imported": [], "untranslated": [], "missing": [], "broken": [], "warnings": []}
    for p in exportable(book, book_dir):
        key = p["key"]
        f = tr_dir / f"{key}.html"
        if not f.exists():
            # a delivery may carry only some chapters: ones imported earlier are not missing
            if not (out_dir / f"{key}.html").exists():
                report["missing"].append(key)
            continue
        source = (book_dir / "parts" / f"{key}.html").read_text(encoding="utf-8")
        translated = f.read_text(encoding="utf-8")
        errors, warnings = check(source, translated)
        if errors:
            report["broken"].append({"key": key, "title": p["title"], "reason": errors[0], "errors": errors})
            continue
        if _text(_root(source)) == _text(_root(translated)):
            if _text(_root(source)):  # an empty part (a cover) has nothing to translate
                report["untranslated"].append(key)
        else:
            if warnings:
                report["warnings"].append({"key": key, "title": p["title"], "items": warnings[:10], "count": len(warnings)})
            (out_dir / f"{key}.html").write_text(translated, encoding="utf-8")
            report["imported"].append(key)

    t = load_json(tr_dir / "titles.json", {}) or {}
    known = {p["key"] for p in book["parts"]}
    stored = {"lang": lang, "book": t.get("book") if isinstance(t.get("book"), str) else None,
              "parts": {k: v for k, v in (t.get("parts") or {}).items() if k in known and isinstance(v, str) and v.strip()}}
    prev = titles(book_dir)
    # keep titles from an earlier import for parts this import didn't touch
    stored["parts"] = {**prev.get("parts", {}), **stored["parts"]}
    stored["book"] = stored["book"] or prev.get("book")
    (book_dir / "translation" / "titles.json").write_text(json.dumps(stored, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def safe_name(title: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", title).strip(" .")[:80] or "book"
