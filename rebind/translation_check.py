"""Checks a translated chapter against its source. Standard library only: the same file is
copied into the translation folder as check.py so Claude Code can run it while translating,
and rebind runs it again when the translation is imported.

Errors (the chapter is rejected): anything but the text changed — block structure, tag
attributes, ids, links, images, code, figures (svg/math), table shapes, section numbers.
Warnings (shown, not rejected): numbers missing from the translation, paragraphs left untranslated,
paragraphs much shorter than the source (text may have been dropped).

Usage (in the translation folder):  python3 check.py [file.html ...]
"""
from __future__ import annotations

import re
import sys
import time
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "dl", "dt", "dd", "figure",
          "figcaption", "img", "pre", "table", "thead", "tbody", "tr", "td", "th", "blockquote",
          "aside", "div", "section", "hr"}
VOID = {"img", "br", "hr", "wbr", "col", "source", "input", "meta", "link"}
# copied verbatim, never translated
FROZEN = {"pre", "code", "svg", "math", "kbd", "samp", "var"}
NUM = re.compile(r"\d+(?:[.,:]\d+)*")
# a number as written in the translation, with a CJK unit after it: 100만, 3億, 2千
NUM_UNIT = re.compile(r"(\d+(?:[.,]\d+)*)\s*(천|만|억|조|千|万|萬|億|兆)?")
SRC_NUM_UNIT = re.compile(r"(\d+(?:[.,]\d+)*)(?:\s*(thousand|million|billion|trillion)\b)?", re.I)
SRC_UNITS = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
UNITS = {"천": 1e3, "千": 1e3, "만": 1e4, "万": 1e4, "萬": 1e4, "억": 1e8, "億": 1e8, "조": 1e12, "兆": 1e12}
# text kept as in the original on purpose (CLAUDE.md): references, glossary/index terms
KEEP_CLASSES = {"refs", "term"}

# Messages: the Korean text is the key. LANG (rebind.json's ui_lang) picks the language check.py
# prints in; the app passes its language to check().
LANG = "ko"
MESSAGES = {
    "en": {
        "빠짐 {x}": "missing {x}",
        "추가됨 {x}": "added {x}",
        "HTML을 읽을 수 없습니다 ({e})": "Can't read the HTML ({e})",
        "문단·제목 등 블록 수가 다릅니다 (원본 {a}개, 번역 {b}개)":
            "Different number of blocks such as paragraphs and headings (original {a}, translation {b})",
        "{i}번째 블록이 다릅니다 (원본 <{a}>, 번역 <{b}>)": "Block {i} differs (original <{a}>, translation <{b}>)",
        "{i}번째 <{tag}>의 속성이 바뀌었습니다 (class, id 등은 그대로 두어야 합니다)":
            "Attributes of <{tag}> {i} changed (class, id and the like must stay as they are)",
        "id가 원본과 다릅니다 ({diff})": "ids differ from the original ({diff})",
        "링크가 원본과 다릅니다 ({diff})": "Links differ from the original ({diff})",
        "그림이 원본과 다릅니다 ({diff})": "Images differ from the original ({diff})",
        "코드·수식·도형 개수가 다릅니다 (원본 {a}개, 번역 {b}개)":
            "Different number of code blocks, formulas and diagrams (original {a}, translation {b})",
        "{i}번째 코드·수식·도형이 바뀌었습니다 (<pre>, <code>, <svg>, <math> 안은 원문 그대로 둡니다)":
            "Code, formula or diagram {i} changed (keep what is inside <pre>, <code>, <svg> and <math> as in the original)",
        "표의 행·열 구성이 원본과 다릅니다": "Table rows and columns differ from the original",
        "절·그림 번호(span.num)가 바뀌었습니다 ({diff})": "Section or figure numbers (span.num) changed ({diff})",
        "{i}번째 <{tag}>에서 숫자가 빠졌습니다 ({nums}) — {text}…": "Numbers missing in <{tag}> {i} ({nums}) — {text}…",
        "{i}번째 <{tag}>가 번역되지 않았습니다 — {text}…": "<{tag}> {i} isn't translated — {text}…",
        "{i}번째 <{tag}>가 원문보다 지나치게 짧습니다(누락 의심) — {text}…":
            "<{tag}> {i} is much shorter than the original (text may be missing) — {text}…",
        "✗ {name}: source/에 같은 파일이 없습니다": "✗ {name}: no file of that name in source/",
        "· {name}: 아직 번역 파일이 없습니다": "· {name}: not translated yet",
        "오류: {e}": "Error: {e}",
        " (경고 {n}개)": " (warnings: {n})",
        "경고: {w}": "Warning: {w}",
        "rebind.json이 없습니다. rebind에서 번역 폴더를 다시 만드세요.":
            "rebind.json is missing. Export the translation folder from Rebind again.",
        "보낼 파일이 없습니다(오류 없는 번역 파일이 없음).": "Nothing to send (no translated file without errors).",
        "→ rebind로 {n}개 파일을 보냈습니다. 앱이 검사하고 조판할 때까지 기다립니다.":
            "→ Sent {n} file(s) to Rebind. Waiting for the app to check and typeset them.",
        "rebind가 실행 중이 아닌 것 같습니다. 앱을 열면 보낸 번역을 자동으로 가져가 조판합니다.":
            "Rebind doesn't seem to be running. When the app is opened, it imports and typesets the translation automatically.",
        "rebind의 가져오기 결과를 찾지 못했습니다. 앱에서 번역 창을 확인하세요.":
            "Couldn't find Rebind's import result. Check the translation menu in the app.",
        "rebind가 {n}개 장을 가져왔습니다.": "Rebind imported {n} chapter(s).",
        "✗ {key}.html 거부됨": "✗ {key}.html rejected",
        "✓ 번역본 조판이 끝났습니다. rebind에서 원문/번역을 바꿔 보거나 번역본 PDF를 받을 수 있습니다.":
            "✓ The translation has been typeset. In Rebind you can switch between the original and the translation, "
            "or download the translated PDF.",
        "✗ 조판 실패: {message}": "✗ Typesetting failed: {message}",
        "  조판 중 {pct}%": "  Typesetting {pct}%",
    },
    "ja": {
        "빠짐 {x}": "欠落 {x}",
        "추가됨 {x}": "追加 {x}",
        "HTML을 읽을 수 없습니다 ({e})": "HTML を読み込めません ({e})",
        "문단·제목 등 블록 수가 다릅니다 (원본 {a}개, 번역 {b}개)": "段落・見出しなどのブロック数が違います (原本 {a} 個、翻訳 {b} 個)",
        "{i}번째 블록이 다릅니다 (원본 <{a}>, 번역 <{b}>)": "{i} 番目のブロックが違います (原本 <{a}>、翻訳 <{b}>)",
        "{i}번째 <{tag}>의 속성이 바뀌었습니다 (class, id 등은 그대로 두어야 합니다)":
            "{i} 番目の <{tag}> の属性が変わっています (class、id などはそのままにしてください)",
        "id가 원본과 다릅니다 ({diff})": "id が原本と違います ({diff})",
        "링크가 원본과 다릅니다 ({diff})": "リンクが原本と違います ({diff})",
        "그림이 원본과 다릅니다 ({diff})": "画像が原本と違います ({diff})",
        "코드·수식·도형 개수가 다릅니다 (원본 {a}개, 번역 {b}개)": "コード・数式・図形の数が違います (原本 {a} 個、翻訳 {b} 個)",
        "{i}번째 코드·수식·도형이 바뀌었습니다 (<pre>, <code>, <svg>, <math> 안은 원문 그대로 둡니다)":
            "{i} 番目のコード・数式・図形が変わっています (<pre>、<code>、<svg>、<math> の中は原文のままにします)",
        "표의 행·열 구성이 원본과 다릅니다": "表の行・列の構成が原本と違います",
        "절·그림 번호(span.num)가 바뀌었습니다 ({diff})": "節・図の番号 (span.num) が変わっています ({diff})",
        "{i}번째 <{tag}>에서 숫자가 빠졌습니다 ({nums}) — {text}…": "{i} 番目の <{tag}> から数字が抜けています ({nums}) — {text}…",
        "{i}번째 <{tag}>가 번역되지 않았습니다 — {text}…": "{i} 番目の <{tag}> が翻訳されていません — {text}…",
        "{i}번째 <{tag}>가 원문보다 지나치게 짧습니다(누락 의심) — {text}…":
            "{i} 番目の <{tag}> が原文より短すぎます (訳抜けの疑い) — {text}…",
        "✗ {name}: source/에 같은 파일이 없습니다": "✗ {name}: source/ に同じ名前のファイルがありません",
        "· {name}: 아직 번역 파일이 없습니다": "· {name}: まだ翻訳ファイルがありません",
        "오류: {e}": "エラー: {e}",
        " (경고 {n}개)": " (警告 {n} 件)",
        "경고: {w}": "警告: {w}",
        "rebind.json이 없습니다. rebind에서 번역 폴더를 다시 만드세요.":
            "rebind.json がありません。Rebind で翻訳フォルダーを作り直してください。",
        "보낼 파일이 없습니다(오류 없는 번역 파일이 없음).": "送るファイルがありません (エラーのない翻訳ファイルがありません)。",
        "→ rebind로 {n}개 파일을 보냈습니다. 앱이 검사하고 조판할 때까지 기다립니다.":
            "→ Rebind に {n} 個のファイルを送りました。アプリが検査して組版するまで待ちます。",
        "rebind가 실행 중이 아닌 것 같습니다. 앱을 열면 보낸 번역을 자동으로 가져가 조판합니다.":
            "Rebind が起動していないようです。アプリを開くと、送った翻訳を自動で取り込んで組版します。",
        "rebind의 가져오기 결과를 찾지 못했습니다. 앱에서 번역 창을 확인하세요.":
            "Rebind の取り込み結果が見つかりません。アプリの翻訳メニューを確認してください。",
        "rebind가 {n}개 장을 가져왔습니다.": "Rebind が {n} 個の章を取り込みました。",
        "✗ {key}.html 거부됨": "✗ {key}.html は拒否されました",
        "✓ 번역본 조판이 끝났습니다. rebind에서 원문/번역을 바꿔 보거나 번역본 PDF를 받을 수 있습니다.":
            "✓ 翻訳版の組版が終わりました。Rebind で原文と翻訳を切り替えたり、翻訳版の PDF をダウンロードしたりできます。",
        "✗ 조판 실패: {message}": "✗ 組版に失敗しました: {message}",
        "  조판 중 {pct}%": "  組版中 {pct}%",
    },
    "zh": {
        "빠짐 {x}": "缺少 {x}",
        "추가됨 {x}": "多出 {x}",
        "HTML을 읽을 수 없습니다 ({e})": "无法读取 HTML ({e})",
        "문단·제목 등 블록 수가 다릅니다 (원본 {a}개, 번역 {b}개)": "段落、标题等块的数量不同 (原文 {a} 个，译文 {b} 个)",
        "{i}번째 블록이 다릅니다 (원본 <{a}>, 번역 <{b}>)": "第 {i} 个块不同 (原文 <{a}>，译文 <{b}>)",
        "{i}번째 <{tag}>의 속성이 바뀌었습니다 (class, id 등은 그대로 두어야 합니다)":
            "第 {i} 个 <{tag}> 的属性被改动了 (class、id 等必须保持不变)",
        "id가 원본과 다릅니다 ({diff})": "id 与原文不同 ({diff})",
        "링크가 원본과 다릅니다 ({diff})": "链接与原文不同 ({diff})",
        "그림이 원본과 다릅니다 ({diff})": "图片与原文不同 ({diff})",
        "코드·수식·도형 개수가 다릅니다 (원본 {a}개, 번역 {b}개)": "代码、公式、图形的数量不同 (原文 {a} 个，译文 {b} 个)",
        "{i}번째 코드·수식·도형이 바뀌었습니다 (<pre>, <code>, <svg>, <math> 안은 원문 그대로 둡니다)":
            "第 {i} 个代码、公式或图形被改动了 (<pre>、<code>、<svg>、<math> 内保持原文)",
        "표의 행·열 구성이 원본과 다릅니다": "表格的行列结构与原文不同",
        "절·그림 번호(span.num)가 바뀌었습니다 ({diff})": "章节、图的编号 (span.num) 被改动了 ({diff})",
        "{i}번째 <{tag}>에서 숫자가 빠졌습니다 ({nums}) — {text}…": "第 {i} 个 <{tag}> 缺少数字 ({nums}) — {text}…",
        "{i}번째 <{tag}>가 번역되지 않았습니다 — {text}…": "第 {i} 个 <{tag}> 没有翻译 — {text}…",
        "{i}번째 <{tag}>가 원문보다 지나치게 짧습니다(누락 의심) — {text}…":
            "第 {i} 个 <{tag}> 比原文短得多 (可能有漏译) — {text}…",
        "✗ {name}: source/에 같은 파일이 없습니다": "✗ {name}: source/ 中没有同名文件",
        "· {name}: 아직 번역 파일이 없습니다": "· {name}: 还没有译文文件",
        "오류: {e}": "错误: {e}",
        " (경고 {n}개)": " (警告 {n} 条)",
        "경고: {w}": "警告: {w}",
        "rebind.json이 없습니다. rebind에서 번역 폴더를 다시 만드세요.":
            "缺少 rebind.json。请在 Rebind 中重新导出翻译文件夹。",
        "보낼 파일이 없습니다(오류 없는 번역 파일이 없음).": "没有可发送的文件 (没有无错误的译文文件)。",
        "→ rebind로 {n}개 파일을 보냈습니다. 앱이 검사하고 조판할 때까지 기다립니다.":
            "→ 已向 Rebind 发送 {n} 个文件。正在等待应用检查并排版。",
        "rebind가 실행 중이 아닌 것 같습니다. 앱을 열면 보낸 번역을 자동으로 가져가 조판합니다.":
            "Rebind 似乎没有运行。打开应用后，会自动导入已发送的译文并排版。",
        "rebind의 가져오기 결과를 찾지 못했습니다. 앱에서 번역 창을 확인하세요.":
            "找不到 Rebind 的导入结果。请在应用中查看翻译菜单。",
        "rebind가 {n}개 장을 가져왔습니다.": "Rebind 已导入 {n} 个章节。",
        "✗ {key}.html 거부됨": "✗ {key}.html 被拒绝",
        "✓ 번역본 조판이 끝났습니다. rebind에서 원문/번역을 바꿔 보거나 번역본 PDF를 받을 수 있습니다.":
            "✓ 译文排版完成。可以在 Rebind 中切换原文和译文，或下载译文 PDF。",
        "✗ 조판 실패: {message}": "✗ 排版失败: {message}",
        "  조판 중 {pct}%": "  排版中 {pct}%",
    },
}


def _t(ko: str, lang: str | None = None, **kw) -> str:
    """ko in lang (default LANG), with {placeholders} filled from kw."""
    return MESSAGES.get(lang or LANG, {}).get(ko, ko).format(**kw)


class _Doc(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict]] = []
        self.blocks: list[tuple[str, dict]] = []  # (tag, attrs) in order
        self.texts: list[list[str]] = []  # text per block
        self.ids, self.links, self.images = Counter(), Counter(), Counter()
        self.frozen: list[str] = []  # serialized FROZEN elements, in order
        self.nums: list[str] = []  # text of span.num
        self.tables: list[list[int]] = []  # cells per row, per table
        self._frozen_depth = 0
        self._buf: list[str] = []
        self._num_depth = 0
        self._numbuf: list[str] = []
        self._block_idx: list[int] = []
        self.keep: list[bool] = []  # per block: text that stays in the original language

    def _attrs(self, tag, attrs):
        return {k: (v or "") for k, v in attrs}

    def handle_starttag(self, tag, attrs):
        a = self._attrs(tag, attrs)
        if self._frozen_depth:
            self._buf.append(f"<{tag} {sorted(a.items())}>")
            if tag in FROZEN:
                self._frozen_depth += 1
        elif tag in FROZEN:
            self._frozen_depth = 1
            self._buf = [f"<{tag} {sorted(a.items())}>"]
        if a.get("id"):
            self.ids[a["id"]] += 1
        if a.get("href"):
            self.links[a["href"]] += 1
        if a.get("src"):
            self.images[a["src"]] += 1
        if tag == "span" and "num" in a.get("class", "").split():
            self._num_depth = 1
            self._numbuf = []
        elif self._num_depth and tag not in VOID:
            self._num_depth += 1
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append(0)
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            self.tables[-1][-1] += 1
        if tag == "a" and "ixref" in a.get("class", "").split() and self._block_idx:
            self.keep[self._block_idx[-1]] = True  # an index entry
        if tag in BLOCKS:
            self.blocks.append((tag, a))
            self.texts.append([])
            self.keep.append(any(set(c.get("class", "").split()) & KEEP_CLASSES for _, c in [*self.stack, (tag, a)]))
            if tag not in VOID:
                self._block_idx.append(len(self.blocks) - 1)
        if tag not in VOID:
            self.stack.append((tag, a))

    def handle_endtag(self, tag):
        if self._frozen_depth:
            self._buf.append(f"</{tag}>")
            if tag in FROZEN:
                self._frozen_depth -= 1
                if not self._frozen_depth:
                    self.frozen.append("".join(self._buf))
        if self._num_depth:
            self._num_depth -= 1
            if not self._num_depth:
                self.nums.append(" ".join("".join(self._numbuf).split()))
        if tag in BLOCKS and tag not in VOID and self._block_idx:
            self._block_idx.pop()
        # pop to the matching open tag (tolerates sloppy nesting)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self._frozen_depth:
            self._buf.append(data)
            return  # code etc. is not prose
        if self._num_depth:
            self._numbuf.append(data)
            return
        if self._block_idx:
            self.texts[self._block_idx[-1]].append(data)


def parse(html: str) -> _Doc:
    d = _Doc()
    d.feed(html)
    d.close()
    return d


def _diff(a: Counter, b: Counter, lang: str | None = None) -> str:
    missing = list((a - b).elements())[:3]
    extra = list((b - a).elements())[:3]
    return ", ".join([_t("빠짐 {x}", lang, x=x) for x in missing] + [_t("추가됨 {x}", lang, x=x) for x in extra])


def _prose(s: str) -> bool:
    """Running text rather than names: product lists, credits, copyright lines and the like stay
    in the original and aren't worth a warning. Latin text counts as prose when it has enough
    lowercase words; other scripts always do."""
    words = re.findall(r"[A-Za-z][A-Za-z'’-]*", s)
    if len(words) < 0.5 * len(s.split()):
        return True  # mostly not Latin script
    lower = [w for w in words if w[0].islower() and len(w) > 3]
    return len(lower) >= 6 and len(lower) >= 0.35 * len(words)


def _letters(s: str) -> int:
    return sum(ch.isalpha() for ch in s)


def _values(text: str, units: bool) -> list[float]:
    out = []
    for digits, unit in NUM_UNIT.findall(text):
        try:
            v = float(digits.replace(",", ""))
        except ValueError:  # 1.2.3 (a version, a section): compare as written
            v = float(abs(hash(digits)) % 10**9) + 0.5
        out.append(v * UNITS.get(unit, 1) if units else v)
    return out


def _lost_numbers(source: str, translated: str) -> list[str]:
    """Numbers of the source missing from the translation. Only numbers that can't be written
    as words (10 and up, or with a fraction) count, and 1,000,000 may become 100만/100万."""
    have = Counter(_values(translated, True)) + Counter(_values(translated, False))
    lost = []
    found = [(d, v) for d, v in zip(NUM.findall(source), _values(source, False))]
    # "500 million" is one number (5억), not 500
    scaled = {d: float(d.replace(",", "")) * SRC_UNITS[u.lower()]
              for d, u in SRC_NUM_UNIT.findall(source) if u and d.replace(",", "").replace(".", "", 1).isdigit()}
    for digits, v in found:
        if digits in scaled and have[scaled[digits]] > 0:
            have[scaled[digits]] -= 1
            continue
        if v < 10 and v == int(v):
            continue  # one, first, twice: often words in a translation
        if have[v] > 0:
            have[v] -= 1
        else:
            lost.append(digits)
    return lost


def check(source: str, translated: str, lang: str | None = None) -> tuple[list[str], list[str]]:
    """(errors, warnings) for one chapter, in lang (default LANG)."""
    try:
        a, b = parse(source), parse(translated)
    except Exception as e:  # pragma: no cover - html.parser is lenient
        return [_t("HTML을 읽을 수 없습니다 ({e})", lang, e=e)], []
    errors: list[str] = []
    ta, tb = [x[0] for x in a.blocks], [x[0] for x in b.blocks]
    if ta != tb:
        if len(ta) != len(tb):
            errors.append(_t("문단·제목 등 블록 수가 다릅니다 (원본 {a}개, 번역 {b}개)", lang, a=len(ta), b=len(tb)))
        else:
            i = next(i for i, (x, y) in enumerate(zip(ta, tb)) if x != y)
            errors.append(_t("{i}번째 블록이 다릅니다 (원본 <{a}>, 번역 <{b}>)", lang, i=i + 1, a=ta[i], b=tb[i]))
        return errors, []  # nothing below lines up any more
    for i, ((tag, x), (_, y)) in enumerate(zip(a.blocks, b.blocks)):
        if x != y:
            errors.append(_t("{i}번째 <{tag}>의 속성이 바뀌었습니다 (class, id 등은 그대로 두어야 합니다)", lang, i=i + 1, tag=tag))
            break
    for key, msg in (("ids", "id가 원본과 다릅니다 ({diff})"), ("links", "링크가 원본과 다릅니다 ({diff})"),
                     ("images", "그림이 원본과 다릅니다 ({diff})")):
        if getattr(a, key) != getattr(b, key):
            errors.append(_t(msg, lang, diff=_diff(getattr(a, key), getattr(b, key), lang)))
    if a.frozen != b.frozen:
        if len(a.frozen) != len(b.frozen):
            errors.append(_t("코드·수식·도형 개수가 다릅니다 (원본 {a}개, 번역 {b}개)", lang, a=len(a.frozen), b=len(b.frozen)))
        else:
            i = next(i for i, (x, y) in enumerate(zip(a.frozen, b.frozen)) if x != y)
            errors.append(_t("{i}번째 코드·수식·도형이 바뀌었습니다 (<pre>, <code>, <svg>, <math> 안은 원문 그대로 둡니다)",
                            lang, i=i + 1))
    if a.tables != b.tables:
        errors.append(_t("표의 행·열 구성이 원본과 다릅니다", lang))
    if a.nums != b.nums:
        errors.append(_t("절·그림 번호(span.num)가 바뀌었습니다 ({diff})", lang, diff=_diff(Counter(a.nums), Counter(b.nums), lang)))

    warnings: list[str] = []
    for i, ((tag, _), sa, sb, keep) in enumerate(zip(a.blocks, a.texts, b.texts, a.keep)):
        x, y = " ".join("".join(sa).split()), " ".join("".join(sb).split())
        if not x:
            continue
        lost = _lost_numbers(x, y)
        if lost:
            warnings.append(_t("{i}번째 <{tag}>에서 숫자가 빠졌습니다 ({nums}) — {text}…", lang,
                              i=i + 1, tag=tag, nums=", ".join(lost[:3]), text=x[:40]))
        if keep:
            continue
        if x == y and _letters(x) > 40 and _prose(x):
            warnings.append(_t("{i}번째 <{tag}>가 번역되지 않았습니다 — {text}…", lang, i=i + 1, tag=tag, text=x[:40]))
        elif _letters(x) > 120 and _letters(y) < 0.2 * _letters(x):
            warnings.append(_t("{i}번째 <{tag}>가 원문보다 지나치게 짧습니다(누락 의심) — {text}…", lang,
                              i=i + 1, tag=tag, text=x[:40]))
    return errors, warnings


def main(argv: list[str]) -> int:
    global LANG
    here = Path(__file__).resolve().parent
    try:
        import json
        LANG = json.loads((here / "rebind.json").read_text(encoding="utf-8")).get("ui_lang") or LANG
    except (OSError, ValueError, AttributeError):
        pass
    deliver = "--deliver" in argv
    argv = [a for a in argv if a != "--deliver"]
    names = argv or sorted(p.name for p in (here / "translated").glob("*.html"))
    bad = 0
    passed = []
    for name in names:
        name = Path(name).name
        src, tr = here / "source" / name, here / "translated" / name
        if not src.exists():
            print(_t("✗ {name}: source/에 같은 파일이 없습니다", name=name))
            bad += 1
            continue
        if not tr.exists():
            print(_t("· {name}: 아직 번역 파일이 없습니다", name=name))
            continue
        errors, warnings = check(src.read_text(encoding="utf-8"), tr.read_text(encoding="utf-8"))
        if errors:
            bad += 1
            print(f"✗ {name}")
            for e in errors:
                print("    " + _t("오류: {e}", e=e))
        else:
            passed.append(tr)
            print(f"✓ {name}" + (_t(" (경고 {n}개)", n=len(warnings)) if warnings else ""))
        for w in warnings[:20]:
            print("    " + _t("경고: {w}", w=w))
    if deliver:
        return hand_over(here, passed) or (1 if bad else 0)
    return 1 if bad else 0


def hand_over(here: Path, files: list[Path]) -> int:
    """Copy the files that passed (and titles.json) to rebind's inbox; the app imports them from there."""
    import json
    import shutil
    try:
        inbox = Path(json.loads((here / "rebind.json").read_text(encoding="utf-8"))["inbox"])
    except (OSError, ValueError, KeyError):
        print(_t("rebind.json이 없습니다. rebind에서 번역 폴더를 다시 만드세요."))
        return 1
    if not files:
        print(_t("보낼 파일이 없습니다(오류 없는 번역 파일이 없음)."))
        return 1
    # write next to the inbox, then rename: the app never sees a half-copied set
    tmp = inbox.with_name(inbox.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for f in files:
        shutil.copyfile(f, tmp / f.name)
    titles = here / "translated" / "titles.json"
    if titles.exists():
        shutil.copyfile(titles, tmp / "titles.json")
    shutil.rmtree(inbox, ignore_errors=True)
    sent = time.time()
    tmp.rename(inbox)
    print(_t("→ rebind로 {n}개 파일을 보냈습니다. 앱이 검사하고 조판할 때까지 기다립니다.", n=len(files)), flush=True)
    return wait_for_app(inbox, sent)


def wait_for_app(inbox: Path, sent: float) -> int:
    """Follow the app: its import report, then the typesetting, so the job ends with the finished book."""
    import json
    book = inbox.parent.parent
    read = lambda p: json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}  # noqa: E731
    # 1. the app picks the delivery up within seconds while it runs
    deadline = time.time() + 60
    while inbox.exists():
        if time.time() > deadline:
            print(_t("rebind가 실행 중이 아닌 것 같습니다. 앱을 열면 보낸 번역을 자동으로 가져가 조판합니다."))
            return 0
        time.sleep(1)
    time.sleep(0.5)
    report = read(book / "translation" / "report.json")
    if report.get("at", 0) < sent - 1:
        print(_t("rebind의 가져오기 결과를 찾지 못했습니다. 앱에서 번역 창을 확인하세요."))
        return 1
    print(_t("rebind가 {n}개 장을 가져왔습니다.", n=len(report.get("imported", []))))
    broken = report.get("broken", [])
    for b in broken:
        print(_t("✗ {key}.html 거부됨", key=b["key"]))
        for e in b.get("errors") or [b.get("reason", "")]:
            print("    " + _t("오류: {e}", e=e))
    if not report.get("imported"):
        return 1
    # 2. typesetting the translation (the whole book: minutes for a long one)
    last = -1
    while True:
        st = read(book / "status.json")
        state = st.get("state")
        if state == "ready":
            print(_t("✓ 번역본 조판이 끝났습니다. rebind에서 원문/번역을 바꿔 보거나 번역본 PDF를 받을 수 있습니다."))
            return 1 if broken else 0
        if state == "error":
            # the app's status message is a Korean template with message_vars (rebind/server.py)
            message = str(st.get("message") or "")
            try:
                message = message.format(**(st.get("message_vars") or {}))
            except (KeyError, IndexError, ValueError):
                pass
            print(_t("✗ 조판 실패: {message}", message=message))
            return 1
        pct = int((st.get("progress") or 0) * 100) // 10 * 10
        if pct != last:
            print(_t("  조판 중 {pct}%", pct=pct), flush=True)
            last = pct
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
