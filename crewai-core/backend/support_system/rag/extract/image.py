"""Images (scans, photos of documents): OCR every frame (multi-page TIFF)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageSequence

from support_system.rag.extract.document import ExtractionReport, LoadedDocument, PageReport, Progress
from support_system.rag.extract.ocr import get_ocr, ocr_warnings
from support_system.rag.extract.quality import text_health
from support_system.rag.extract.structure import Line, build_sections
from support_system.rag.persian.normalizer import normalize_display

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
MAX_FRAMES = 300


def load_image(
    path: Path, doc_id: str, doc_hash: str, ocr_mode: str = "auto", progress: Progress | None = None
) -> LoadedDocument:
    engine = get_ocr("auto" if ocr_mode == "off" else ocr_mode)  # an image needs OCR
    report = ExtractionReport(kind="image", ocr_engine=engine.name)
    if ocr_mode == "off":
        report.warnings.append("OCR خاموش بود ولی تصویر بدون OCR متنی ندارد؛ موتور پیش‌فرض استفاده شد")
    all_lines: list[Line] = []
    with Image.open(path) as img:
        frames = [f.copy() for f in ImageSequence.Iterator(img)][:MAX_FRAMES]
    for i, frame in enumerate(frames, start=1):
        if progress:
            progress("ocr", i, len(frames))
        ocr = engine.read(frame)
        # images have no DPI we can trust: sizes are relative (pixels / 4)
        lines = [
            Line(item.text, i, item.height / 4, kind=item.kind, new_para=item.new_para, source="ocr")
            for item in ocr.lines
        ]
        health = text_health("\n".join(l.text for l in lines))
        pr = PageReport(
            page=i,
            method="cloud-ocr" if ocr.engine.startswith("cloud") else "ocr",
            label=f"تصویر {i}" if len(frames) > 1 else "تصویر",
            score=health.score,
            chars=health.chars,
            confidence=ocr.confidence,
            text=normalize_display("\n".join(l.text for l in lines))[:20000],
        )
        pr.warnings.extend(ocr_warnings(ocr))
        if not lines:
            pr.warnings.append("متنی در تصویر پیدا نشد")
        report.pages.append(pr)
        all_lines.extend(lines)
    title, sections = build_sections(all_lines)
    return LoadedDocument(doc_id, title or path.stem, sections, doc_hash, len(frames), report)
