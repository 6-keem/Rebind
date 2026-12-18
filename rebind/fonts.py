"""Font families installed on this machine, for the style panel's font picker.

The reader and the PDF are drawn by the user's own Chrome, so any installed family can be named in
CSS. This reads the family names straight from the font files (TrueType/OpenType/collections), with
no dependency: the name table for the names, OS/2 code pages for the languages a font covers.
"""
from __future__ import annotations

import os
import struct
import sys
from functools import lru_cache
from pathlib import Path

FONT_FILES = {".ttf", ".otf", ".ttc", ".otc"}
# a font can set a language if it has these characters (code pages in OS/2 are often left unset)
SAMPLES = {"ko": "한글", "ja": "あア", "zh": "汉这"}
# localized family names (Windows language ids) shown beside the English one
NAME_LANGS = {"ko": 0x412, "ja": 0x411, "zh": 0x804}


def font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library/Fonts"]
    if os.name == "nt":
        win = Path(os.environ.get("WINDIR", r"C:\Windows"))
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData/Local"))
        return [win / "Fonts", local / "Microsoft/Windows/Fonts"]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".local/share/fonts", home / ".fonts"]


def _tables(data: bytes, offset: int) -> dict[bytes, tuple[int, int]]:
    n = struct.unpack_from(">H", data, offset + 4)[0]
    out = {}
    for i in range(n):
        tag, _, off, length = struct.unpack_from(">4sIII", data, offset + 12 + 16 * i)
        out[tag] = (off, length)
    return out


def _names(data: bytes, table: tuple[int, int]) -> dict[tuple[int, int], str]:
    """(nameID, langID) -> string, Windows Unicode records only."""
    base = table[0]
    _, count, strings = struct.unpack_from(">HHH", data, base)
    out = {}
    for i in range(count):
        pid, eid, lang, nid, length, off = struct.unpack_from(">HHHHHH", data, base + 6 + 12 * i)
        raw = data[base + strings + off: base + strings + off + length]
        if pid == 3 and eid in (0, 1, 10) and nid in (1, 16):
            out[(nid, lang)] = raw.decode("utf-16-be", "replace")
        elif pid == 1 and eid == 0 and lang == 0 and nid in (1, 16):  # older Mac fonts (AppleGothic)
            out.setdefault((nid, 0x409), raw.decode("mac_roman", "replace"))
    return out


def _covers(data: bytes, table: tuple[int, int], chars: list[int]) -> bool:
    """Whether the cmap maps every one of chars (formats 4 and 12, the Unicode ones)."""
    base = table[0]
    n = struct.unpack_from(">H", data, base + 2)[0]
    subs = [struct.unpack_from(">HHI", data, base + 4 + 8 * i) for i in range(n)]
    for pid, eid, off in sorted(subs, key=lambda s: (s[0], s[1]) not in ((3, 10), (0, 4), (0, 6))):
        o = base + off
        fmt = struct.unpack_from(">H", data, o)[0]
        if fmt == 12:
            groups = struct.unpack_from(">I", data, o + 12)[0]
            ranges = [struct.unpack_from(">II", data, o + 16 + 12 * i) for i in range(groups)]
            return all(any(a <= c <= b for a, b in ranges) for c in chars)
        if fmt == 4 and (pid, eid) in ((3, 1), (0, 3), (0, 4)):
            segs = struct.unpack_from(">H", data, o + 6)[0] // 2
            ends = struct.unpack_from(f">{segs}H", data, o + 14)
            starts = struct.unpack_from(f">{segs}H", data, o + 16 + 2 * segs)
            return all(any(a <= c <= b and a != 0xFFFF for a, b in zip(starts, ends)) for c in chars)
    return False


def _faces(path: Path):
    """(english family, {lang: localized family}, {langs it can set}) for each face in the file."""
    data = path.read_bytes()
    if data[:4] == b"ttcf":
        n = struct.unpack_from(">I", data, 8)[0]
        offsets = struct.unpack_from(f">{n}I", data, 12)
    else:
        offsets = (0,)
    for off in offsets:
        t = _tables(data, off)
        if b"name" not in t:
            continue
        names = _names(data, t[b"name"])
        family = names.get((16, 0x409)) or names.get((1, 0x409))
        if not family:
            continue
        local = {k: names.get((16, v)) or names.get((1, v)) for k, v in NAME_LANGS.items()}
        langs = {k for k, chars in SAMPLES.items()
                 if b"cmap" in t and _covers(data, t[b"cmap"], [ord(c) for c in chars])}
        yield family, {k: v for k, v in local.items() if v and v != family}, langs


@lru_cache(maxsize=1)
def installed() -> list[dict]:
    """[{family, local: {lang: name}, langs}] sorted by family; fonts hidden by the system (".SF…") left out."""
    seen: dict[str, dict] = {}
    for d in font_dirs():
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if p.suffix.lower() not in FONT_FILES:
                continue
            try:
                for family, local, langs in _faces(p):
                    if family.startswith(".") or family.startswith("#"):
                        continue
                    f = seen.setdefault(family, {"family": family, "local": {}, "langs": set()})
                    f["local"].update(local)
                    f["langs"] |= langs
            except (OSError, struct.error, IndexError):
                continue  # unreadable or unusual file: skip it
    return sorted(seen.values(), key=lambda f: f["family"].lower())


def for_lang(lang: str) -> list[dict]:
    """Families that can set text in lang, as {family, label}; for Latin languages, all of them."""
    out = []
    for f in installed():
        if lang in SAMPLES and lang not in f["langs"]:
            continue
        local = f["local"].get(lang)
        out.append({"family": f["family"], "label": f"{local} ({f['family']})" if local else f["family"]})
    return out
