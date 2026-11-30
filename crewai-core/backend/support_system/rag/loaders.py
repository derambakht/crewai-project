"""Document loaders -> sections of blocks (+ an extraction report).

    .md .markdown .txt        here
    .pdf                      extract/pdf.py   (text layer; OCR for scanned / broken pages)
    .png .jpg .tif ...        extract/image.py (OCR)
    .docx                     extract/office.py
    .xlsx .xlsm .csv          extract/office.py

Every loader returns display-normalized text (Persian letters, ZWNJ, invisible
marks). Extractions are cached by file hash in backend/.rag/extract_cache, so a
scanned document is OCR'd once even when it is re-indexed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path

from support_system.rag.config import BACKEND_DIR
from support_system.rag.extract.document import (  # noqa: F401  (re-exported)
    EXTRACTOR_VERSION,
    Block,
    BlockKind,
    ExtractionReport,
    LoadedDocument,
    PageReport,
    Progress,
    Section,
)
from support_system.rag.extract.pdf import (  # noqa: F401  (re-exported for tests)
    is_visual_order,
    pre_reverse_ligatures,
    visual_to_logical,
)
from support_system.rag.persian.normalizer import normalize_display

log = logging.getLogger(__name__)
CACHE_DIR = BACKEND_DIR / ".rag" / "extract_cache"

TEXT_SUFFIXES = {".md", ".markdown", ".txt"}
OFFICE_SUFFIXES = {".docx", ".xlsx", ".xlsm", ".csv"}
PDF_SUFFIXES = {".pdf"}
from support_system.rag.extract.image import IMAGE_SUFFIXES  # noqa: E402

SUPPORTED_SUFFIXES = TEXT_SUFFIXES | OFFICE_SUFFIXES | PDF_SUFFIXES | IMAGE_SUFFIXES


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cache_path(doc_hash: str, ocr_mode: str) -> Path:
    return CACHE_DIR / f"{doc_hash[:32]}_{ocr_mode}.json"


def cached_extraction(doc_hash: str, ocr_mode: str = "auto") -> LoadedDocument | None:
    path = _cache_path(doc_hash, ocr_mode)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != EXTRACTOR_VERSION:
            return None
        return LoadedDocument.from_dict(data["document"])
    except Exception:  # noqa: BLE001  a broken cache entry is just ignored
        return None


def drop_cached_extraction(doc_hash: str) -> None:
    for path in CACHE_DIR.glob(f"{doc_hash[:32]}_*.json"):
        path.unlink(missing_ok=True)


def load_document(
    path: Path,
    doc_id: str,
    title: str | None = None,
    ocr: str = "auto",
    progress: Progress | None = None,
    use_cache: bool = True,
) -> LoadedDocument:
    """Load a document; ``ocr`` = auto | local | cloud | off (for PDFs and images)."""
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(
            f"Unsupported document type: {path.name}. Supported: "
            + ", ".join(sorted(s.lstrip('.') for s in SUPPORTED_SUFFIXES))
        )
    doc_hash = file_hash(path)
    cacheable = suffix in PDF_SUFFIXES | IMAGE_SUFFIXES  # the slow ones
    doc = cached_extraction(doc_hash, ocr) if (use_cache and cacheable) else None
    if doc is None:
        doc = _extract(path, doc_id, doc_hash, suffix, ocr, progress)
        if cacheable:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            _cache_path(doc_hash, ocr).write_text(
                json.dumps({"version": EXTRACTOR_VERSION, "document": doc.to_dict()}, ensure_ascii=False),
                encoding="utf-8",
            )
    doc.doc_id = doc_id
    if title:
        doc.title = normalize_display(title)
    return doc


def _extract(path: Path, doc_id: str, doc_hash: str, suffix: str, ocr: str, progress: Progress | None) -> LoadedDocument:
    if suffix in {".md", ".markdown"}:
        return _load_markdown(path, doc_id, doc_hash)
    if suffix == ".txt":
        return _load_text(path, doc_id, doc_hash)
    if suffix in PDF_SUFFIXES:
        from support_system.rag.extract.pdf import load_pdf

        return load_pdf(path, doc_id, doc_hash, ocr, progress)
    if suffix in IMAGE_SUFFIXES:
        from support_system.rag.extract.image import load_image

        return load_image(path, doc_id, doc_hash, ocr, progress)
    from support_system.rag.extract import office

    if suffix == ".docx":
        return office.load_docx(path, doc_id, doc_hash)
    if suffix in {".xlsx", ".xlsm"}:
        return office.load_xlsx(path, doc_id, doc_hash)
    return office.load_csv(path, doc_id, doc_hash)


def _single_page_report(kind: str, doc: LoadedDocument) -> ExtractionReport:
    from support_system.rag.extract.quality import text_health

    text = doc.plain_text()
    h = text_health(text)
    return ExtractionReport(kind=kind, pages=[PageReport(1, kind, "متن", h.score, h.chars, text=text[:20000])])


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------
_RE_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_RE_LIST = re.compile(r"^\s*(?:[-*+•]|\d{1,3}[.)]|[۰-۹]{1,3}[.)\-])\s+")
_RE_TABLE_SEP = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_RE_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_RE_EMPHASIS = re.compile(r"(\*\*|__|`)")


def _clean_inline(text: str) -> str:
    text = _RE_LINK.sub(r"\1 (\2)", text)
    return _RE_EMPHASIS.sub("", text)


def _parse_markdown(text: str) -> tuple[str | None, list[Section]]:
    title: str | None = None
    stack: list[tuple[int, str]] = []
    sections: list[Section] = [Section(path=[])]
    para: list[str] = []
    table: list[str] = []
    list_item: list[str] | None = None

    def current() -> Section:
        return sections[-1]

    def flush() -> None:
        nonlocal para, table, list_item
        if para:
            current().blocks.append(Block("text", normalize_display(_clean_inline(" ".join(para)))))
            para = []
        if list_item is not None:
            current().blocks.append(Block("list", normalize_display(_clean_inline(" ".join(list_item)))))
            list_item = None
        if table:
            rows = [normalize_display(_clean_inline(r)) for r in table if not _RE_TABLE_SEP.match(r)]
            current().blocks.append(Block("table", "\n".join(rows)))
            table = []

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        heading = _RE_HEADING.match(stripped)
        if heading:
            flush()
            level, name = len(heading.group(1)), normalize_display(_clean_inline(heading.group(2)))
            if level == 1 and title is None:
                title = name
                continue
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, name))
            sections.append(Section(path=[n for _, n in stack]))
            continue
        if not stripped:
            flush()
            continue
        if stripped.startswith("|"):
            if para or list_item is not None:
                flush()
            table.append(stripped)
            continue
        if table:
            flush()
        if _RE_LIST.match(line):
            flush()
            list_item = [stripped]
            continue
        if list_item is not None and raw[:1] in (" ", "\t"):
            list_item.append(stripped)
            continue
        if list_item is not None:
            flush()
        para.append(stripped)
    flush()
    return title, [s for s in sections if s.blocks]


def _load_markdown(path: Path, doc_id: str, doc_hash: str) -> LoadedDocument:
    from support_system.rag.extract.office import decode_text

    text, _ = decode_text(path.read_bytes())
    title, sections = _parse_markdown(text)
    doc = LoadedDocument(doc_id, title or path.stem, sections, doc_hash)
    doc.report = _single_page_report("markdown", doc)
    return doc


def _load_text(path: Path, doc_id: str, doc_hash: str) -> LoadedDocument:
    from support_system.rag.extract.office import decode_text

    text, _ = decode_text(path.read_bytes())
    blocks = [
        Block("text", normalize_display(" ".join(p.split("\n"))))
        for p in re.split(r"\n\s*\n", text)
        if p.strip()
    ]
    doc = LoadedDocument(doc_id, path.stem, [Section([], blocks)], doc_hash)
    doc.report = _single_page_report("txt", doc)
    return doc
