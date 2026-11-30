"""PDF extraction: text layer when it is healthy, OCR when it is not.

Per page (docs/rag-upload-design.md, sections 3-1, 3-2 and 3-5):
  1. text layer with pdfplumber -> right-to-left repair (visual order, lam-alef
     ligatures), running headers/footers removed, justification repairs;
  2. Persian health score of the page text;
  3. unhealthy or empty (scanned page, Word "kashida" justification, broken
     OCR layer) -> render the page and OCR it; the better text is kept.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from support_system.rag.extract.document import ExtractionReport, LoadedDocument, PageReport, Progress
from support_system.rag.extract.ocr import OcrPage, OcrUnavailable, get_ocr, ocr_dpi, ocr_warnings
from support_system.rag.extract.quality import repair_justified, text_health
from support_system.rag.extract.structure import Line, build_sections
from support_system.rag.persian.normalizer import FA_LETTERS, normalize_display

MAX_PAGES = 300

# ---------------------------------------------------------------------------
# right-to-left text layers
# ---------------------------------------------------------------------------
_RE_RTL_CHAR = re.compile(f"[{FA_LETTERS}ﭐ-﷿ﹰ-﻾]")
_RE_LTR_CHAR = re.compile(r"[A-Za-z]")
# A run that keeps left-to-right order inside right-to-left text: Latin words,
# digits (Persian digits are displayed left-to-right too) and their separators.
# The Persian percent sign ٪ is written on the RTL side, so it is not included.
_LTR_RUN = re.compile(
    r"[A-Za-z0-9۰-۹٠-٩](?:[A-Za-z0-9۰-۹٠-٩.,:/\\\-_%@+#=&?٫٬ ]*[A-Za-z0-9۰-۹٠-٩%])?"
)
_MIRROR = str.maketrans("()[]{}«»", ")(][}{»«")
_RE_FIRST_BRACKET = re.compile(r"[()\[\]{}«»]")


def visual_to_logical(line: str) -> str:
    """Reorder a right-to-left line that was extracted in visual (LTR) order.

    The line is reversed, then left-to-right runs (Latin, digits) are reversed
    back. Some producers store mirrored bracket glyphs and some do not: if the
    first bracket of the result is a closing one, brackets are swapped.
    """
    logical = _LTR_RUN.sub(lambda m: m.group(0)[::-1], line[::-1])
    first = _RE_FIRST_BRACKET.search(logical)
    if first and first.group(0) in ")]}»":
        logical = logical.translate(_MIRROR)
    return logical


def pre_reverse_ligatures(text: str, chars: list[dict]) -> str:
    """Reverse multi-character glyphs (e.g. lam-alef "لا") inside a visual line.

    A ligature is one glyph whose text is already in logical order. Reversing
    the whole line would turn it into "ال" ("تلاش" -> "تالش"), so it is
    reversed beforehand. ``chars`` are pdfplumber char objects in line order;
    spaces in ``text`` that pdfplumber inserted between them are kept.
    """
    if all(len(ch["text"]) <= 1 for ch in chars):
        return text
    out: list[str] = []
    i = 0
    for ch in chars:
        glyph = ch["text"]
        j = i
        while j < len(text) and not text.startswith(glyph, j) and text[j].isspace():
            j += 1
        if not text.startswith(glyph, j):
            continue  # duplicate/zero-width glyph that pdfplumber merged away
        out.append(text[i:j])
        out.append(glyph[::-1])
        i = j + len(glyph)
    out.append(text[i:])
    return "".join(out)


def line_needs_reorder(text: str) -> bool:
    rtl = len(_RE_RTL_CHAR.findall(text))
    return rtl > 0 and rtl >= len(_RE_LTR_CHAR.findall(text))


# Very frequent Persian words (none of them is a palindrome or a word reversed).
_COMMON_FA = frozenset(
    "در به از که را با این است برای تا یا هر اگر پس های شود باید روز دوره کند می دانشجو".split()
)


def _common_word_hits(text: str) -> int:
    words = re.findall(f"[{FA_LETTERS}]+", normalize_display(text))
    return sum(1 for w in words if w in _COMMON_FA)


def is_visual_order(rtl_lines: list[str]) -> bool:
    """Decide once per document whether RTL lines were extracted reversed.

    Most PDFs store Persian glyphs in visual order and pdfplumber reads them
    left to right, so words come out reversed ("هدام" instead of "ماده").
    Some producers store logical order. Frequent Persian words are counted in
    both orientations; the orientation with more hits wins.
    """
    sample = " ".join(rtl_lines)
    return _common_word_hits(sample[::-1]) > _common_word_hits(sample)


_EDGE_TOP, _EDGE_BOTTOM = 0.08, 0.93
_RE_PAGE_NUMBER = re.compile(r"^(?:صفحه|page|ص)?\s*[\d۰-۹٠-٩]+(?:\s*(?:از|of|/)\s*[\d۰-۹٠-٩]+)?$", re.I)


def _edge_key(text: str) -> str:
    return re.sub(r"[\d۰-۹٠-٩]+", "#", normalize_display(text))


# ---------------------------------------------------------------------------
# loader
# ---------------------------------------------------------------------------
def _text_layer(pdf) -> tuple[list[list[Line]], list[dict]]:
    """Lines of every page from the text layer (headers/footers removed)."""
    raw_pages = []
    sizes: Counter[float] = Counter()
    for page in pdf.pages:
        lines = page.extract_text_lines(return_chars=True, strip=True)
        raw_pages.append((page.height, lines))
        for line in lines:
            for ch in line["chars"]:
                sizes[round(ch["size"], 1)] += 1
    body = sizes.most_common(1)[0][0] if sizes else 10.0

    edge_texts: Counter[str] = Counter()
    for height, lines in raw_pages:
        edge_texts.update(
            {_edge_key(l["text"]) for l in lines if l["top"] < height * _EDGE_TOP or l["bottom"] > height * _EDGE_BOTTOM}
        )
    repeated = {t for t, c in edge_texts.items() if c > 1}
    reorder = is_visual_order(
        [l["text"] for _, lines in raw_pages for l in lines if line_needs_reorder(l["text"])]
    )

    pages: list[list[Line]] = []
    meta: list[dict] = []
    for page_no, (height, raw_lines) in enumerate(raw_pages, start=1):
        out: list[Line] = []
        prev_bottom = None
        for line in raw_lines:
            raw = line["text"]
            size = max((round(ch["size"], 1) for ch in line["chars"]), default=body)
            at_edge = line["top"] < height * _EDGE_TOP or line["bottom"] > height * _EDGE_BOTTOM
            if at_edge and (_edge_key(raw) in repeated or size < body - 0.5):
                continue
            if reorder and line_needs_reorder(raw):
                text = visual_to_logical(pre_reverse_ligatures(raw, line["chars"]))
            else:
                text = raw
            bold = all("bold" in ch["fontname"].lower() for ch in line["chars"] if ch["text"].strip())
            gap = None if prev_bottom is None else line["top"] - prev_bottom
            prev_bottom = line["bottom"]
            out.append(Line(text, page_no, size, bold, new_para=gap is not None and gap > size * 1.2))
        pages.append(out)
        meta.append({"reordered": reorder})
    return pages, meta


def _ocr_lines(ocr: OcrPage, page_no: int, dpi: int) -> list[Line]:
    lines = []
    for item in ocr.lines:
        # box height ~ 1.3 x font size; pixels -> points
        size = item.height * 72 / dpi / 1.3 if item.height else 0.0
        lines.append(Line(item.text, page_no, size, kind=item.kind, new_para=item.new_para, source="ocr"))
    return lines


def _drop_ocr_edges(pages: dict[int, tuple[OcrPage, list[Line]]]) -> None:
    """Running headers/footers and page numbers in OCR'd pages."""
    edge: Counter[str] = Counter()
    for ocr, _ in pages.values():
        for item in ocr.lines:
            if ocr.height and (item.y0 < ocr.height * _EDGE_TOP or item.y1 > ocr.height * _EDGE_BOTTOM):
                edge[_edge_key(item.text)] += 1
    for ocr, lines in pages.values():
        keep = []
        for item, line in zip(ocr.lines, lines):
            at_edge = ocr.height and (item.y0 < ocr.height * _EDGE_TOP or item.y1 > ocr.height * _EDGE_BOTTOM)
            if at_edge and (edge[_edge_key(item.text)] > 1 or _RE_PAGE_NUMBER.match(normalize_display(item.text))):
                continue
            keep.append(line)
        lines[:] = keep


def load_pdf(
    path: Path,
    doc_id: str,
    doc_hash: str,
    ocr_mode: str = "auto",
    progress: Progress | None = None,
) -> LoadedDocument:
    import pdfplumber

    report = ExtractionReport(kind="pdf")
    with pdfplumber.open(path) as pdf:
        n_pages = len(pdf.pages)
        if n_pages > MAX_PAGES:
            raise ValueError(f"PDF has {n_pages} pages; the limit is {MAX_PAGES}.")
        text_pages, meta = _text_layer(pdf)

    try:
        engine = get_ocr(ocr_mode)
    except OcrUnavailable as e:
        engine = None
        report.warnings.append(str(e))
    dpi = ocr_dpi()
    pdfium_doc = None
    final_pages: list[list[Line]] = []
    ocr_pages: dict[int, tuple[OcrPage, list[Line]]] = {}

    for i, lines in enumerate(text_pages):
        page_no = i + 1
        if progress:
            progress("extract", page_no, n_pages)
        page_text = "\n".join(l.text for l in lines)
        repaired, notes = repair_justified(page_text)
        if notes:  # apply the same repairs line by line (lone letters decided per page)
            for line in lines:
                line.text, _ = repair_justified(line.text)
        health = text_health("\n".join(l.text for l in lines))
        pr = PageReport(page=page_no, method="text", label=f"صفحه {page_no}", score=health.score, chars=health.chars)
        pr.warnings.extend(notes)
        if meta[i]["reordered"] and health.script == "fa":
            pr.warnings.append("متن راست‌به‌چپ از ترتیب بصری به ترتیب منطقی برگردانده شد")
        chosen = lines

        if not health.healthy:
            reason = "لایه متن ندارد (احتمالاً اسکن)" if health.chars < 20 else f"لایه متن ناسالم است (امتیاز {health.score})"
            if engine is None:
                pr.method = "empty" if health.chars < 20 else "text"
                pr.warnings.append(f"{reason}؛ OCR در دسترس نیست")
            else:
                if progress:
                    progress("ocr", page_no, n_pages)
                if pdfium_doc is None:
                    import pypdfium2 as pdfium

                    pdfium_doc = pdfium.PdfDocument(str(path))
                image = pdfium_doc[i].render(scale=dpi / 72).to_pil()
                ocr = engine.read(image)
                ocr_lines = _ocr_lines(ocr, page_no, dpi * ocr.width / max(image.width, 1))
                ocr_health = text_health("\n".join(l.text for l in ocr_lines))
                report.ocr_engine = ocr.engine
                if ocr_health.score > health.score or health.chars < 20:
                    chosen = ocr_lines
                    ocr_pages[page_no] = (ocr, ocr_lines)
                    pr.method = "cloud-ocr" if ocr.engine.startswith("cloud") else "ocr"
                    pr.score, pr.chars, pr.confidence = ocr_health.score, ocr_health.chars, ocr.confidence
                    # the text layer's repairs no longer apply
                    pr.warnings = [f"{reason}؛ صفحه با OCR خوانده شد", *ocr_warnings(ocr)]
                else:
                    pr.warnings.append(f"{reason}؛ نتیجه OCR بهتر نبود و لایه متن نگه داشته شد")
        final_pages.append(chosen)
        report.pages.append(pr)

    if pdfium_doc is not None:
        pdfium_doc.close()
    _drop_ocr_edges(ocr_pages)
    for pr, lines in zip(report.pages, final_pages):
        pr.text = normalize_display("\n".join(l.text for l in lines))[:20000]
        if not pr.text:
            pr.method = "empty" if pr.method == "text" else pr.method

    title, sections = build_sections([l for lines in final_pages for l in lines])
    return LoadedDocument(doc_id, title or path.stem, sections, doc_hash, n_pages, report)
