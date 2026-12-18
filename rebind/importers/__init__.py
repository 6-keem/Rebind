"""Structured-document input: EPUB, HTML, Markdown and DOCX → the book format (docs/book-format.md)."""
from __future__ import annotations

from pathlib import Path

from .normalize import build
from .sources import READERS

SUPPORTED = set(READERS)


def convert(src: Path, out_dir: Path, progress=lambda pct, msg: None) -> dict:
    src, out_dir = Path(src), Path(out_dir)
    reader = READERS.get(src.suffix.lower())
    if reader is None:
        raise ValueError(f"지원하지 않는 형식입니다: {src.suffix}")
    progress(0.0, "문서 읽는 중")
    return build(reader(src), out_dir, src.stem, progress)
