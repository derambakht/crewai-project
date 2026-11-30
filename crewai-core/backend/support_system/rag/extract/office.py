"""Word (.docx), Excel (.xlsx/.xlsm) and CSV (docs/rag-upload-design.md, 3-3 and 3-4).

Text inside these files is stored in logical order, so there is no visual-order
problem; the Persian work is in normalization (done by the chunker/normalizer),
structure (headings, tables) and, for CSV, the legacy Windows-1256 encoding.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from pathlib import Path

from support_system.rag.extract.document import (
    Block,
    ExtractionReport,
    LoadedDocument,
    PageReport,
    Section,
)
from support_system.rag.extract.quality import text_health
from support_system.rag.persian.normalizer import normalize_display

MAX_ROWS = 20_000

# ---------------------------------------------------------------------------
# Word
# ---------------------------------------------------------------------------
_RE_HEADING_STYLE = re.compile(r"(?:heading|عنوان|سرفصل|تیتر)\s*([1-9])", re.I)
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _paragraph_text(p) -> str:
    """Text of a w:p in document order (incl. hyperlinks, inserted text, text boxes);
    deleted text of tracked changes (w:delText) is not read."""
    parts: list[str] = []
    for el in p.iter():
        tag = el.tag
        if tag == f"{_W}t":
            parts.append(el.text or "")
        elif tag in (f"{_W}tab",):
            parts.append(" ")
        elif tag in (f"{_W}br", f"{_W}cr"):
            parts.append("\n")
        elif tag == f"{_W}noBreakHyphen":
            parts.append("-")
    return "".join(parts)


def _heading_level(p, style_name: str) -> int | None:
    if style_name.lower() == "title":
        return 0
    m = _RE_HEADING_STYLE.search(style_name)
    if m:
        return int(m.group(1))
    outline = p.find(f"{_W}pPr/{_W}outlineLvl")
    if outline is not None:
        try:
            return int(outline.get(f"{_W}val")) + 1
        except (TypeError, ValueError):
            return None
    return None


def _is_list(p, style_name: str) -> bool:
    return "list" in style_name.lower() or p.find(f"{_W}pPr/{_W}numPr") is not None


def _all_bold(p) -> bool:
    runs = [r for r in p.iter(f"{_W}r") if "".join(t.text or "" for t in r.iter(f"{_W}t")).strip()]
    if not runs:
        return False
    for r in runs:
        rpr = r.find(f"{_W}rPr")
        b = None if rpr is None else (rpr.find(f"{_W}b") if rpr.find(f"{_W}b") is not None else rpr.find(f"{_W}bCs"))
        if b is None or b.get(f"{_W}val") in ("0", "false"):
            return False
    return True


def _body_items(parent):
    """Paragraphs and tables of the body, including those inside content controls (w:sdt)."""
    for child in parent.iterchildren():
        if child.tag == f"{_W}sdt":
            content = child.find(f"{_W}sdtContent")
            if content is not None:
                yield from _body_items(content)
        else:
            yield child


def load_docx(path: Path, doc_id: str, doc_hash: str) -> LoadedDocument:
    from docx import Document
    from docx.table import Table

    if path.suffix.lower() == ".doc":
        raise ValueError("قالب قدیمی .doc پشتیبانی نمی‌شود؛ فایل را در Word با قالب .docx ذخیره کنید.")
    doc = Document(str(path))
    styles = {s.style_id: s.name for s in doc.styles}
    title: str | None = (doc.core_properties.title or "").strip() or None
    sections: list[Section] = [Section(path=[])]
    stack: list[tuple[int, str]] = []
    warnings: list[str] = []

    def add(block: Block) -> None:
        sections[-1].blocks.append(block)

    for child in _body_items(doc.element.body):
        if child.tag == f"{_W}p":
            text = normalize_display(_paragraph_text(child))
            if not text:
                continue
            style_el = child.find(f"{_W}pPr/{_W}pStyle")
            style = styles.get(style_el.get(f"{_W}val"), "") if style_el is not None else ""
            level = _heading_level(child, style or "")
            if level is None and len(text) < 90 and _all_bold(child) and not text.endswith(tuple(".!?؟؛:")):
                level = 9  # bold short line: a heading of the lowest level
            if level == 0 and title is None:
                title = text
                continue
            if level is not None:
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, text))
                sections.append(Section(path=[t for _, t in stack]))
                continue
            add(Block("list" if _is_list(child, style or "") else "text", text))
        elif child.tag == f"{_W}tbl":
            table = Table(child, doc)
            rows: list[str] = []
            for row in table.rows:
                seen: set[int] = set()
                cells = []
                for cell in row.cells:
                    if id(cell._tc) in seen:  # merged cells repeat the same element
                        continue
                    seen.add(id(cell._tc))
                    cells.append(normalize_display(" ".join(_paragraph_text(p) for p in cell._tc.iter(f"{_W}p"))))
                if any(cells):
                    rows.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
            if rows:
                add(Block("table", "\n".join(rows)))

    sections = [s for s in sections if s.blocks]
    text = "\n".join(b.text for s in sections for b in s.blocks)
    health = text_health(text)
    report = ExtractionReport(
        kind="docx",
        pages=[PageReport(1, "docx", "سند Word", health.score, health.chars, text=text[:20000], warnings=warnings)],
    )
    return LoadedDocument(doc_id, title or path.stem, sections, doc_hash, None, report)


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------
_EXCEL_ERRORS = {"#N/A", "#DIV/0!", "#REF!", "#VALUE!", "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!"}


def format_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "بله" if value else "خیر"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.6f}".rstrip("0").rstrip(".")
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d") if value.time() == dt.time() else value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    text = str(value).strip()
    if text in _EXCEL_ERRORS:
        return ""
    return normalize_display(text.replace("\n", " ").replace("|", "/"))


def _table_block(rows: list[list[str]]) -> tuple[Block | None, int]:
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return None, 0
    width = max(max((i + 1 for i, c in enumerate(r) if c), default=0) for r in rows)
    used = [j for j in range(width) if any(j < len(r) and r[j] for r in rows)]  # drop empty columns
    lines = ["| " + " | ".join(r[j] if j < len(r) else "" for j in used) + " |" for r in rows]
    return Block("table", "\n".join(lines)), len(rows)


def load_xlsx(path: Path, doc_id: str, doc_hash: str) -> LoadedDocument:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), data_only=True)  # values, never macros
    sections: list[Section] = []
    report = ExtractionReport(kind="xlsx")
    for n, ws in enumerate(wb.worksheets, start=1):
        if ws.sheet_state != "visible":
            report.warnings.append(f"برگه پنهان «{ws.title}» خوانده نشد")
            continue
        merged = {}
        for rng in ws.merged_cells.ranges:
            top_left = ws.cell(rng.min_row, rng.min_col).value
            for row in range(rng.min_row, rng.max_row + 1):
                for col in range(rng.min_col, rng.max_col + 1):
                    merged[(row, col)] = top_left
        rows: list[list[str]] = []
        truncated = False
        for r_idx, row in enumerate(ws.iter_rows(), start=1):
            if ws.row_dimensions[r_idx].hidden:
                continue
            if len(rows) >= MAX_ROWS:
                truncated = True
                break
            rows.append([format_cell(merged.get((r_idx, c.column), c.value)) for c in row])
        block, count = _table_block(rows)
        title = normalize_display(ws.title)
        pr = PageReport(n, "sheet", f"برگه: {title}", text=(block.text if block else "")[:20000])
        if truncated:
            pr.warnings.append(f"فقط {MAX_ROWS} ردیف اول خوانده شد")
        if block:
            sections.append(Section([title], [block]))
            h = text_health(block.text)
            pr.score, pr.chars = (h.score if h.script != "none" else None), h.chars
        else:
            pr.warnings.append("برگه خالی است")
        report.pages.append(pr)
    wb.close()
    return LoadedDocument(doc_id, path.stem, sections, doc_hash, len(report.pages), report)


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------
def decode_text(data: bytes) -> tuple[str, str]:
    """UTF-8 (with/without BOM), then Windows-1256 (legacy Persian Windows files)."""
    for encoding in ("utf-8-sig", "cp1256"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8 (with errors)"


def load_csv(path: Path, doc_id: str, doc_hash: str) -> LoadedDocument:
    text, encoding = decode_text(path.read_bytes())
    sample = text[:5000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|،")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    rows = []
    for i, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter)):
        if i >= MAX_ROWS:
            break
        rows.append([format_cell(c) for c in row])
    block, count = _table_block(rows)
    report = ExtractionReport(kind="csv")
    pr = PageReport(1, "csv", "CSV", text=(block.text if block else "")[:20000])
    pr.warnings.append(f"کدگذاری: {encoding}، جداکننده: {'TAB' if delimiter == chr(9) else delimiter}")
    if block:
        h = text_health(block.text)
        pr.score, pr.chars = (h.score if h.script != "none" else None), h.chars
    report.pages.append(pr)
    sections = [Section([], [block])] if block else []
    return LoadedDocument(doc_id, path.stem, sections, doc_hash, None, report)
