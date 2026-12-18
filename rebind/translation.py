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

# CLAUDE.md in the export folder, in the UI language (ui_lang); every version says the same
INSTRUCTIONS = {"ko": """\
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
""",
"en": """\
# Translation instructions

This folder is the book “{title}” exported from Rebind. Translate the files in `source/` into {lang_name}.

**Goal: translate → check and fix → send to Rebind → Rebind typesets the translation in the same layout as the original.**
The job is done only when the last step, `python3 check.py --deliver`, prints "✓ The translation has been typeset".

## Steps

1. Translate `source/titles.json` and save it as `translated/titles.json`. Keep the keys and structure; translate only the values (titles).
2. Translate each `.html` file in `source/` and save it in `translated/` under the same file name.
   - Skip a file already in `translated/` if it is translated to the end (when resuming).
   - A long file may be translated in pieces from the start and joined. In the end, though, it must contain everything in the original.
   - Each time you save a file, run `python3 check.py <file name>` and fix its errors right away.
3. Keep terms in `glossary.md` and use the same translation throughout the book (record the term you chose first and keep to it).
4. **Final check.** When all files are done, check them all with `python3 check.py`.
   - If there are errors (✗), fix those files and run it again. **Repeat until there are no errors at all.** Chapters with errors left are not imported.
   - For warnings, compare with the original and fix only real problems (missing numbers, dropped sentences, untranslated paragraphs).
     Leave warnings about text the rules keep as in the original (references, product names, code).
5. **Send.** Run `python3 check.py --deliver`. It waits while Rebind checks the files again, imports them and typesets them,
   and prints the result. If Rebind rejects a chapter, fix the printed errors and run `--deliver` again.
   If Rebind isn't running, it says so and stops; the app imports the files automatically when it is opened.

## Rules you must follow (a chapter that breaks them can't be imported)

- **Don't change a single character of HTML tags or attributes.** Keep `id`, `class`, `href`, `src` and `data-*` as they are,
  and don't add, remove or merge tags. Translate only the text between tags.
- Keep the number and order of paragraphs (`<p>`), headings, list items, figures and tables exactly as in the original. Don't merge or split paragraphs.
- Don't change a single character inside `<pre>`, `<code>`, `<svg>` or `<math>` (code, commands, identifiers, formulas, diagrams).
- In tables, translate only the text in cells and keep rows and columns as they are. Don't touch images (`<img>`).
- Don't translate URLs. Don't change numbers in the text (years, values, units) (changing only how they are written, like 1,000,000 → 100만, is fine).
- Keep numbers like `<span class="num">1.1</span>` and footnote and reference numbers (`[1]`) as they are.
- In References entries, keep the authors' names, the titles of papers and books, and the publication details as in the original.
- Emphasis tags such as `<em>` and `<b>` may move to a natural place in the translation, but keep their number.

## Style

- Write natural {lang_name} sentences, not stiff technical-book translationese, and carry over the full meaning of the original.
- For widely used technical terms, follow the wording used in the industry; where needed, add the original term in parentheses where it first appears.
""",
"ja": """\
# 翻訳作業の手順

このフォルダーは Rebind から書き出した本『{title}』です。`source/` のファイルを{lang_name}に翻訳します。

**目標：翻訳 → 検証・修正 → Rebind に送る → Rebind が翻訳版を原本と同じ体裁で組版し直すところまで。**
最後の手順の `python3 check.py --deliver` が「✓ 翻訳版の組版が終わりました」と出力して、はじめて作業完了です。

## やること

1. `source/titles.json` を翻訳し、`translated/titles.json` として保存します。キーと構造はそのままにし、値（タイトル）だけを翻訳します。
2. `source/` の各 `.html` ファイルを翻訳し、`translated/` に同じファイル名で保存します。
   - すでに `translated/` にあるファイルは、最後まで翻訳済みならスキップします（作業を再開するとき）。
   - 長いファイルは先頭から分けて翻訳し、つなげてもかまいません。ただし最終的には原本の内容がすべて入っている必要があります。
   - ファイルを 1 つ保存するたびに `python3 check.py <ファイル名>` を実行し、エラーをすぐに直します。
3. 用語は `glossary.md` にまとめ、本全体で同じ訳語を使います（最初に決めた訳語を記録し、それに従い続けます）。
4. **最終検証。** すべてのファイルが終わったら `python3 check.py` で全体を検査します。
   - エラー（✗）があれば該当ファイルを直して再実行します。**エラーが 1 つもなくなるまで繰り返します。** エラーが残った章は取り込まれません。
   - 警告は原文と比べ、実際の問題（抜けた数字、抜け落ちた文、翻訳していない段落）だけを直します。
     ルール上原文のまま残すもの（参考文献、製品名、コード）についての警告はそのままにします。
5. **送信。** `python3 check.py --deliver` を実行します。Rebind が再検査して取り込み、組版まで終えるのを待ちながら
   結果を出力します。Rebind が拒否した章があれば、出力されたエラーを直してから `--deliver` を再実行します。
   Rebind が起動していなければその旨を伝えて終了し、アプリを開くと自動で取り込まれます。

## 必ず守るルール（破るとその章は取り込めません）

- **HTML のタグと属性は 1 文字も変えません。** `id`、`class`、`href`、`src`、`data-*` はそのままにし、
  タグを追加・削除・統合しません。タグの間のテキストだけを翻訳します。
- 段落（`<p>`）、見出し、リスト項目、図、表の数と順序を原本とまったく同じに保ちます。段落を結合・分割しません。
- `<pre>`、`<code>`、`<svg>`、`<math>` の中は 1 文字も変えません（コード、コマンド、識別子、数式、図形）。
- 表はセル内の文字だけを翻訳し、行・列はそのままにします。画像（`<img>`）には触れません。
- URL は翻訳しません。本文の数値（年、値、単位）は変えません（1,000,000 → 100万 のように表記だけ変えるのはかまいません）。
- `<span class="num">1.1</span>` のような番号、脚注・参考文献の番号（`[1]`）はそのままにします。
- 参考文献（References）の項目の著者名、論文・書籍のタイトル、出版情報は原文のままにします。
- `<em>`、`<b>` などの強調タグは訳文の自然な位置に移してもかまいませんが、数は保ちます。

## 文体

- 技術書の翻訳調ではない自然な{lang_name}の文で、原文の意味を漏れなく訳します。
- 広く使われている技術用語は業界で使われる表記に従い、初出時に必要なら原語を括弧で併記します。
""",
"zh": """\
# 翻译说明

此文件夹是从 Rebind 导出的书《{title}》。请将 `source/` 中的文件翻译成{lang_name}。

**目标：翻译 → 检查并修正 → 发送到 Rebind → Rebind 按原书的版式重新排版译文，直到这一步完成。**
最后一步 `python3 check.py --deliver` 输出“✓ 译文排版完成”时，任务才算完成。

## 步骤

1. 翻译 `source/titles.json`，保存为 `translated/titles.json`。键和结构保持不变，只翻译值（标题）。
2. 翻译 `source/` 中的每个 `.html` 文件，以相同的文件名保存到 `translated/`。
   - `translated/` 中已有的文件，如果已经完整翻译则跳过（继续之前的工作时）。
   - 文件较长时，可以从头分段翻译再拼接。但最终必须包含原文的全部内容。
   - 每保存一个文件，就运行 `python3 check.py <文件名>`，立即修正错误。
3. 将术语整理在 `glossary.md` 中，全书使用相同的译名（记录最先确定的译名并始终沿用）。
4. **最终检查。** 所有文件完成后，用 `python3 check.py` 检查全部文件。
   - 如有错误（✗），修正相应文件后重新运行。**反复进行，直到没有任何错误。** 仍有错误的章节不会被导入。
   - 对于警告，请与原文对照，只修正实际问题（缺失的数字、漏译的句子、未翻译的段落）。
     对按规则保留原文的内容（参考文献、产品名、代码）的警告不必处理。
5. **发送。** 运行 `python3 check.py --deliver`。它会等待 Rebind 重新检查、导入并完成排版，
   然后输出结果。如果 Rebind 拒绝了某些章节，请修正输出的错误后再次运行 `--deliver`。
   如果 Rebind 没有运行，它会提示后结束；打开应用后会自动导入。

## 必须遵守的规则（违反则该章无法导入）

- **HTML 标签和属性一个字符都不能改。** `id`、`class`、`href`、`src`、`data-*` 保持原样，
  不添加、删除或合并标签。只翻译标签之间的文本。
- 段落（`<p>`）、标题、列表项、图、表的数量和顺序与原文完全一致。不合并、不拆分段落。
- `<pre>`、`<code>`、`<svg>`、`<math>` 内一个字符都不能改（代码、命令、标识符、公式、图形）。
- 表格只翻译单元格中的文字，行和列保持不变。不要改动图片（`<img>`）。
- 不翻译 URL。不改动正文中的数字（年份、数值、单位）（只改写法，如 1,000,000 → 100万，是可以的）。
- `<span class="num">1.1</span>` 这样的编号，以及脚注、参考文献编号（`[1]`）保持不变。
- 参考文献（References）条目中的作者名、论文和书籍标题、出版信息保持原文。
- `<em>`、`<b>` 等强调标签可以移到译文中自然的位置，但数量保持不变。

## 文风

- 用自然的{lang_name}句子，而不是技术书的翻译腔，完整传达原文的意思。
- 广泛使用的技术术语遵循业界通用的写法，首次出现时如有需要，在括号中附上原文。
"""}
GLOSSARY = {"ko": "# 용어집\n\n| 원어 | 번역어 | 메모 |", "en": "# Glossary\n\n| Term | Translation | Notes |",
            "ja": "# 用語集\n\n| 原語 | 訳語 | メモ |", "zh": "# 术语表\n\n| 原文 | 译名 | 备注 |"}


def ui_lang(lang: str | None) -> str:
    """The UI language for CLAUDE.md and check.py's messages (ko when unknown)."""
    return lang if lang in LANGS else "ko"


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


def export(book_dir: Path, book: dict, dest: Path, lang: str = LANG, ui: str = "ko") -> Path:
    """Write the translation folder (source/, translated/, CLAUDE.md) to dest."""
    (dest / "source").mkdir(parents=True, exist_ok=True)
    (dest / "translated").mkdir(exist_ok=True)
    parts = exportable(book, book_dir)
    for p in parts:
        shutil.copyfile(book_dir / "parts" / f"{p['key']}.html", dest / "source" / f"{p['key']}.html")
    src_titles = {"book": book["title"], "parts": {p["key"]: p["title"] for p in parts}}
    (dest / "source" / "titles.json").write_text(json.dumps(src_titles, ensure_ascii=False, indent=2), encoding="utf-8")
    (dest / "CLAUDE.md").write_text(INSTRUCTIONS[ui].format(title=book["title"], lang_name=LANGS[lang]), encoding="utf-8")
    shutil.copyfile(Path(translation_check.__file__), dest / "check.py")
    # where check.py --deliver hands the result over (the app imports it from there), and the
    # language check.py prints in
    (dest / "rebind.json").write_text(json.dumps({"inbox": str(inbox(book_dir)), "ui_lang": ui}, ensure_ascii=False),
                                      encoding="utf-8")
    glossary = dest / "glossary.md"
    if not glossary.exists():
        glossary.write_text(GLOSSARY[ui] + "\n|---|---|---|\n", encoding="utf-8")
    return dest


# ---------------------------------------------------------------- import

def _root(html: str):
    return lxml.html.fragment_fromstring(html, create_parent="div")


def _text(root) -> str:
    return " ".join(root.text_content().split())


def check(source: str, translated: str, ui: str = "ko") -> tuple[list[str], list[str]]:
    """(errors, warnings) in language ui: see translation_check.py, which is also shipped as the folder's check.py."""
    return translation_check.check(source, translated, ui)


def inbox(book_dir: Path) -> Path:
    """Where check.py --deliver puts finished translations for the app to import."""
    return book_dir / "translation" / "inbox"


def import_folder(book_dir: Path, book: dict, tr_dir: Path, lang: str = LANG, ui: str = "ko") -> dict:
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
        errors, warnings = check(source, translated, ui)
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
