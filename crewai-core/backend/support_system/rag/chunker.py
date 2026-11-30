"""Structure-aware chunking (docs/rag-design.md, section 5-3).

- Chunks never cross a section (heading) boundary.
- Inside a section, sentences are packed up to a target size; a sentence is
  only cut when it alone is longer than the maximum, and then only on
  whitespace, so a word, number, date or code is never split.
- Tables are atomic; a large table is split by rows and its header row is
  repeated in every piece.
- The last sentence of a chunk is repeated at the start of the next one
  (overlap) when it is short enough.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from support_system.rag.loaders import LoadedDocument, Section
from support_system.rag.persian import normalize_semantic, split_sentences
from support_system.rag.persian.normalizer import FA_LETTERS

SECTION_SEP = " › "


@dataclass
class Chunk:
    index: int
    text: str                     # display text (shown to agents / users)
    section: str                  # heading path, e.g. "ماده ۳ › تبصره ۱"
    page: int | None = None
    pages: list[int] = field(default_factory=list)
    lang: str = "fa"

    def embedding_text(self, title: str) -> str:
        """Semantic text with a context header (title › section)."""
        header = SECTION_SEP.join(p for p in (title, self.section) if p)
        return normalize_semantic(f"{header}\n{self.text}" if header else self.text)


@dataclass
class _Unit:
    text: str
    block: int                    # index of the block inside the section
    kind: str                     # sentence | table
    page: int | None


def detect_lang(text: str) -> str:
    fa = len(re.findall(f"[{FA_LETTERS}]", text))
    en = len(re.findall(r"[A-Za-z]", text))
    if fa and en and min(fa, en) / max(fa, en) > 0.3:
        return "mixed"
    return "fa" if fa >= en else "en"


def _split_long(text: str, max_chars: int) -> list[str]:
    """Cut text longer than max_chars on whitespace only."""
    pieces: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and len(candidate) > max_chars:
            pieces.append(current)
            current = word
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def _table_units(text: str, block: int, page: int | None, max_chars: int) -> list[_Unit]:
    rows = [r for r in text.split("\n") if r.strip()]
    if not rows:
        return []
    if len(text) <= max_chars or len(rows) < 3:
        return [_Unit(text, block, "table", page)]
    header, body = rows[0], rows[1:]
    units: list[_Unit] = []
    group: list[str] = []
    for row in body:
        if group and len("\n".join([header, *group, row])) > max_chars:
            units.append(_Unit("\n".join([header, *group]), block, "table", page))
            group = []
        group.append(row)
    if group:
        units.append(_Unit("\n".join([header, *group]), block, "table", page))
    return units


def _section_units(section: Section, max_chars: int) -> list[_Unit]:
    units: list[_Unit] = []
    for i, block in enumerate(section.blocks):
        if block.kind == "table":
            units.extend(_table_units(block.text, i, block.page, max_chars))
            continue
        for sentence in split_sentences(block.text):
            for piece in _split_long(sentence, max_chars) if len(sentence) > max_chars else [sentence]:
                units.append(_Unit(piece, i, "sentence", block.page))
    return units


def _join(units: list[_Unit]) -> str:
    out = ""
    for prev, unit in zip([None, *units[:-1]], units):
        if prev is None:
            out = unit.text
        elif prev.block == unit.block and unit.kind == "sentence" and prev.kind == "sentence":
            out += " " + unit.text
        else:
            out += "\n" + unit.text
    return out


def chunk_document(
    doc: LoadedDocument,
    target_chars: int = 800,
    max_chars: int = 1200,
    overlap_chars: int = 200,
) -> list[Chunk]:
    chunks: list[Chunk] = []

    def emit(units: list[_Unit], section: Section) -> None:
        text = _join(units)
        pages = sorted({u.page for u in units if u.page is not None})
        chunks.append(
            Chunk(
                index=len(chunks),
                text=text,
                section=SECTION_SEP.join(section.path),
                page=pages[0] if pages else None,
                pages=pages,
                lang=detect_lang(text),
            )
        )

    for section in doc.sections:
        current: list[_Unit] = []
        size = 0
        fresh = 0  # units in `current` that are not overlap from the previous chunk
        for unit in _section_units(section, max_chars):
            length = len(unit.text) + 1
            if fresh and (size + length > max_chars or size >= target_chars):
                emit(current, section)
                last = current[-1]
                if (
                    last.kind == "sentence"
                    and unit.kind == "sentence"
                    and len(last.text) <= overlap_chars
                    and len(last.text) + length <= max_chars
                ):
                    current, size = [last], len(last.text) + 1
                else:
                    current, size = [], 0
                fresh = 0
            current.append(unit)
            size += length
            fresh += 1
        if fresh:
            emit(current, section)
    return chunks
