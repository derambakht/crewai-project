"""Extracted document: sections of blocks plus a per-page extraction report."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Literal

BlockKind = Literal["text", "list", "table"]
EXTRACTOR_VERSION = 2   # bump when extraction changes: cached extractions are redone

# progress(stage, current, total) - e.g. ("ocr", 3, 12)
Progress = Callable[[str, int, int], None]


@dataclass
class Block:
    kind: BlockKind
    text: str
    page: int | None = None


@dataclass
class Section:
    path: list[str]
    blocks: list[Block] = field(default_factory=list)


@dataclass
class PageReport:
    page: int                       # 1-based page / frame / sheet number
    method: str                     # text | ocr | cloud-ocr | empty | docx | sheet | csv | markdown | txt
    label: str = ""                 # e.g. "برگه: فروش"
    score: float | None = None      # Persian text health 0..1
    chars: int = 0
    confidence: float | None = None  # OCR confidence
    warnings: list[str] = field(default_factory=list)
    text: str = ""                  # extracted text (for the preview)


@dataclass
class ExtractionReport:
    kind: str                       # pdf | image | docx | xlsx | csv | markdown | txt
    pages: list[PageReport] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ocr_engine: str | None = None
    version: int = EXTRACTOR_VERSION

    def summary(self) -> dict[str, Any]:
        methods = Counter(p.method for p in self.pages)
        scores = [p.score for p in self.pages if p.score is not None]
        return {
            "kind": self.kind,
            "pages": len(self.pages),
            "methods": dict(methods),
            "ocr_pages": methods.get("ocr", 0) + methods.get("cloud-ocr", 0),
            "score": round(sum(scores) / len(scores), 3) if scores else None,
            "ocr_engine": self.ocr_engine,
            "warnings": len(self.warnings) + sum(len(p.warnings) for p in self.pages),
        }

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExtractionReport":
        pages = [PageReport(**p) for p in data.get("pages", [])]
        return cls(**{**data, "pages": pages})


@dataclass
class LoadedDocument:
    doc_id: str          # path relative to the knowledge folder, e.g. "fa/refund_policy.md"
    title: str
    sections: list[Section]
    doc_hash: str        # sha256 of the file bytes
    pages: int | None = None
    report: ExtractionReport | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "doc_hash": self.doc_hash,
            "pages": self.pages,
            "sections": [asdict(s) for s in self.sections],
            "report": self.report.to_dict() if self.report else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LoadedDocument":
        sections = [Section(s["path"], [Block(**b) for b in s["blocks"]]) for s in data["sections"]]
        report = ExtractionReport.from_dict(data["report"]) if data.get("report") else None
        return cls(data["doc_id"], data["title"], sections, data["doc_hash"], data.get("pages"), report)

    def plain_text(self) -> str:
        return "\n".join(b.text for s in self.sections for b in s.blocks)
