"""Lines (from a PDF text layer or from OCR) -> title + sections of blocks.

Headings are lines clearly larger than the body text (or bold and short);
paragraphs end at a sentence end on a short line, at a list marker, or at a
vertical gap. Consecutive Markdown table rows (cloud OCR) form a table block.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from support_system.rag.extract.document import Block, Section
from support_system.rag.persian.normalizer import normalize_display

TERMINAL = tuple(".!?؟؛:")
RE_LIST = re.compile(r"^\s*(?:[-*+•]|\d{1,3}[.)]|[۰-۹]{1,3}[.)\-])\s+")


@dataclass
class Line:
    text: str
    page: int
    size: float = 0.0          # font size (points); estimated from the box height for OCR
    bold: bool = False
    kind: str = "text"         # text | heading | table
    new_para: bool = False     # vertical gap / blank line before this line
    source: str = "text"       # text | ocr


def _body_size(lines: list[Line], source: str) -> float:
    sizes: Counter[float] = Counter()
    for line in lines:
        if line.source == source and line.kind == "text" and line.size:
            sizes[round(line.size * 2) / 2] += len(line.text)
    return sizes.most_common(1)[0][0] if sizes else 0.0


def build_sections(lines: list[Line]) -> tuple[str | None, list[Section]]:
    body = {src: _body_size(lines, src) for src in ("text", "ocr")}
    title: str | None = None
    sections: list[Section] = [Section(path=[])]
    para: list[str] = []
    para_page: int | None = None
    table: list[str] = []
    table_page: int | None = None

    def flush() -> None:
        nonlocal para, para_page, table, table_page
        if para:
            sections[-1].blocks.append(Block("text", normalize_display(" ".join(para)), para_page))
            para, para_page = [], None
        if table:
            sections[-1].blocks.append(Block("table", "\n".join(normalize_display(r) for r in table), table_page))
            table, table_page = [], None

    def is_heading(line: Line) -> bool:
        if line.kind == "heading":
            return True
        b = body[line.source]
        if not b or not line.size or len(line.text) > 120:
            return False
        if line.source == "ocr":  # box heights are noisy
            return line.size >= b * 1.35 and not line.text.endswith(TERMINAL)
        return line.size >= b + 1.5 or (line.bold and not line.text.endswith(TERMINAL))

    for line in lines:
        text = normalize_display(line.text)
        if not text:
            continue
        if line.kind == "table":
            if para:
                flush()
            if table_page is None:
                table_page = line.page
            table.append(text)
            continue
        if table:
            flush()
        if is_heading(line):
            flush()
            b = body[line.source]
            big = line.kind == "heading" or (b and line.size >= (b * 1.6 if line.source == "ocr" else b + 4))
            if title is None and big and not any(s.blocks for s in sections) and len(sections) == 1:
                title = text
            elif title is not None and text == title:
                continue
            else:
                sections.append(Section(path=[text]))
            continue
        if line.new_para or (para and para[-1].endswith(TERMINAL) and RE_LIST.match(text)):
            flush()
        if para_page is None:
            para_page = line.page
        para.append(text)
        if text.endswith(TERMINAL) and len(text) < 60:
            flush()
    flush()
    return title, [s for s in sections if s.blocks]
