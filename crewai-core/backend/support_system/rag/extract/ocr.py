"""OCR for scanned pages and images (docs/rag-upload-design.md, sections 2-2 and 3-2).

    local  RapidOCR, PP-OCRv5 "arabic" recognition (Persian/Arabic/Urdu), ONNX on
           CPU. Default: documents never leave the organization.
    cloud  OpenAI vision model (RAG_OCR_CLOUD_MODEL, default gpt-4.1-mini). Only
           when RAG_OCR_ALLOW_CLOUD=true: better on Latin words and codes inside
           Persian text, but the page image is sent to the API.

Both return an OcrPage: lines in reading order (right-to-left for Persian rows).
"""

from __future__ import annotations

import base64
import io
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache

from PIL import Image, ImageOps

from support_system.rag.embeddings import MODELS_DIR
from support_system.rag.extract.quality import repair_ocr
from support_system.rag.persian.normalizer import FA_LETTERS

log = logging.getLogger(__name__)
Image.MAX_IMAGE_PIXELS = 120_000_000  # decompression-bomb guard (~ A0 at 300 DPI)

_RE_FA = re.compile(f"[{FA_LETTERS}]")
_RE_LATIN = re.compile(r"[A-Za-z]")


class OcrUnavailable(RuntimeError):
    """The requested OCR engine cannot be used (not allowed or not installed)."""


@dataclass
class OcrLine:
    text: str
    conf: float | None = None
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0
    kind: str = "text"            # text | heading | table (cloud Markdown)
    new_para: bool = False

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass
class OcrPage:
    lines: list[OcrLine] = field(default_factory=list)
    engine: str = ""
    confidence: float | None = None
    low_confidence: int = 0       # kept lines below 0.6
    dropped: int = 0              # unreadable lines removed (low confidence + letter soup)
    width: int = 0
    height: int = 0


def is_unreadable(line: OcrLine) -> bool:
    """A low-confidence line made mostly of lone letters ("یو ی ی ی و ی") is noise."""
    tokens = line.text.split()
    if line.conf is None or line.conf >= 0.7 or len(tokens) < 4:
        return False
    lone = sum(1 for t in tokens if len(t) <= 1)
    return lone / len(tokens) > 0.5


def prepare_image(img: Image.Image) -> Image.Image:
    """EXIF rotation, RGB, sensible size for the detector."""
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        background = Image.new("RGB", img.size, "white")
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            background.paste(img, mask=img.split()[-1])
            img = background
        else:
            img = img.convert("RGB")
    img = img.convert("RGB")
    long_side = max(img.size)
    if long_side < 1200:  # small photos: upscale so letters are big enough
        factor = 1600 / long_side
        img = img.resize((int(img.width * factor), int(img.height * factor)), Image.LANCZOS)
    elif long_side > 3500:
        factor = 3500 / long_side
        img = img.resize((int(img.width * factor), int(img.height * factor)), Image.LANCZOS)
    return img


def group_rows(items: list[OcrLine]) -> list[OcrLine]:
    """Merge text boxes into printed lines, in reading order.

    Boxes whose vertical centers fall in the same band form one row. A row with
    more Persian than Latin letters is read right to left (largest x first).
    A gap above a row larger than 1.5 line heights starts a new paragraph.
    """
    if not items:
        return []
    items = sorted(items, key=lambda b: (b.y0 + b.y1) / 2)
    rows: list[list[OcrLine]] = []
    for box in items:
        center = (box.y0 + box.y1) / 2
        if rows:
            last = rows[-1]
            top = min(b.y0 for b in last)
            bottom = max(b.y1 for b in last)
            band = (bottom - top) * 0.5
            if abs(center - (top + bottom) / 2) <= max(band, box.height * 0.5):
                last.append(box)
                continue
        rows.append([box])

    lines: list[OcrLine] = []
    prev_bottom: float | None = None
    for row in rows:
        text_all = " ".join(b.text for b in row)
        rtl = len(_RE_FA.findall(text_all)) >= len(_RE_LATIN.findall(text_all))
        row.sort(key=lambda b: (b.x0 + b.x1) / 2, reverse=rtl)
        confs = [(b.conf, len(b.text)) for b in row if b.conf is not None]
        weight = sum(n for _, n in confs)
        conf = sum(c * n for c, n in confs) / weight if weight else None
        line = OcrLine(
            text=" ".join(b.text.strip() for b in row if b.text.strip()),
            conf=conf,
            x0=min(b.x0 for b in row), y0=min(b.y0 for b in row),
            x1=max(b.x1 for b in row), y1=max(b.y1 for b in row),
        )
        if prev_bottom is not None and line.y0 - prev_bottom > 1.5 * max(line.height, 1):
            line.new_para = True
        prev_bottom = line.y1
        if line.text:
            lines.append(line)
    return lines


class LocalOcr:
    def __init__(self, threads: int | None = None):
        self.name = "rapidocr:arabic-PP-OCRv5"
        self.threads = threads
        self._engine = None
        self._lock = threading.Lock()

    def _load(self):
        if self._engine is None:
            try:
                from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
            except ImportError as e:  # pragma: no cover
                raise OcrUnavailable("rapidocr is not installed: pip install 'rapidocr[rtl]'") from e
            model_dir = MODELS_DIR / "rapidocr"
            model_dir.mkdir(parents=True, exist_ok=True)
            params = {
                "Global.model_root_dir": str(model_dir),
                "Global.log_level": "warning",
                "Rec.lang_type": LangRec.ARABIC,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
            }
            if self.threads:
                params["EngineConfig.onnxruntime.intra_op_num_threads"] = self.threads
            self._engine = RapidOCR(params=params)
        return self._engine

    def read(self, img: Image.Image) -> OcrPage:
        import numpy as np

        img = prepare_image(img)
        with self._lock:
            result = self._load()(np.array(img))
        boxes = [] if result.boxes is None else result.boxes
        items = []
        for box, text, score in zip(boxes, result.txts or (), result.scores or ()):
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            items.append(OcrLine(repair_ocr(text), float(score), min(xs), min(ys), max(xs), max(ys)))
        grouped = group_rows(items)
        lines = [line for line in grouped if not is_unreadable(line)]
        confs = [line.conf for line in lines if line.conf is not None]
        return OcrPage(
            lines=lines,
            engine=self.name,
            confidence=round(sum(confs) / len(confs), 3) if confs else None,
            low_confidence=sum(1 for c in confs if c < 0.6),
            dropped=len(grouped) - len(lines),
            width=img.width,
            height=img.height,
        )


def ocr_warnings(page: OcrPage) -> list[str]:
    notes = []
    if page.dropped:
        notes.append(f"{page.dropped} سطر ناخوانا (اطمینان کم و حروف پراکنده) کنار گذاشته شد — کیفیت اسکن را بررسی کنید")
    if page.low_confidence:
        notes.append(f"{page.low_confidence} سطر با اطمینان کم (زیر ۰٫۶) — متن را بازبینی کنید")
    return notes


_CLOUD_PROMPT = """Transcribe every piece of text on this scanned document page exactly as printed.
The document is mostly Persian (right-to-left) and may contain English words, codes and numbers.
Rules:
- Output the text in reading order, in logical (not visual) order.
- Keep every number, date, code, e-mail and Latin word exactly as printed; keep Persian digits as Persian digits.
- Use Markdown: '# ' / '## ' for headings, '- ' for list items, Markdown table rows for tables,
  a blank line between paragraphs. One printed line per output line is fine.
- Do not translate, summarise, correct or add anything. No commentary.
- If a word is unreadable, write [?]."""


class CloudOcr:
    def __init__(self, model: str):
        self.model = model
        self.name = f"cloud:{model}"

    def read(self, img: Image.Image) -> OcrPage:
        from openai import OpenAI

        img = prepare_image(img)
        if max(img.size) > 2000:
            factor = 2000 / max(img.size)
            img = img.resize((int(img.width * factor), int(img.height * factor)), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        response = OpenAI().chat.completions.create(
            model=self.model,
            temperature=0,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": _CLOUD_PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "high"}},
                ],
            }],
            timeout=120,
        )
        markdown = (response.choices[0].message.content or "").strip()
        markdown = re.sub(r"^```\w*\n?|\n?```$", "", markdown)
        lines: list[OcrLine] = []
        new_para = False
        for raw in markdown.splitlines():
            text = raw.strip()
            if not text:
                new_para = True
                continue
            if re.match(r"^\|?\s*:?-{2,}", text):
                continue  # table separator row
            if text.startswith("#"):
                lines.append(OcrLine(text.lstrip("#").strip(), kind="heading"))
            elif text.startswith("|"):
                lines.append(OcrLine(text, kind="table"))
            else:
                lines.append(OcrLine(text, new_para=new_para))
            new_para = False
        return OcrPage(lines=lines, engine=self.name, width=img.width, height=img.height)


# ---------------------------------------------------------------------------
# engine selection
# ---------------------------------------------------------------------------
def _env(name: str, default: str) -> str:
    return (os.getenv(name) or default).strip()


def cloud_allowed() -> bool:
    return _env("RAG_OCR_ALLOW_CLOUD", "false").lower() in {"1", "true", "yes", "on"}


def default_engine() -> str:
    engine = _env("RAG_OCR_ENGINE", "local").lower()
    return "cloud" if engine == "cloud" and cloud_allowed() else "local"


@lru_cache(maxsize=1)
def _local() -> LocalOcr:
    return LocalOcr(int(_env("RAG_OCR_THREADS", str(max(1, min(8, (os.cpu_count() or 2) // 2))))))


@lru_cache(maxsize=4)
def _cloud(model: str) -> CloudOcr:
    return CloudOcr(model)


def get_ocr(mode: str = "auto") -> LocalOcr | CloudOcr | None:
    """mode: auto (server default) | local | cloud | off."""
    if mode == "off":
        return None
    if mode == "auto":
        mode = default_engine()
    if mode == "cloud":
        if not cloud_allowed():
            raise OcrUnavailable(
                "Cloud OCR is disabled on this server (RAG_OCR_ALLOW_CLOUD=false): scanned "
                "documents are not sent outside the organization."
            )
        return _cloud(_env("RAG_OCR_CLOUD_MODEL", "gpt-4.1-mini"))
    return _local()


def ocr_dpi() -> int:
    return int(_env("RAG_OCR_DPI", "200"))
