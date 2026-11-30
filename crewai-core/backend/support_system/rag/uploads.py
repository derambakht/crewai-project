"""Uploading documents to the knowledge base (docs/rag-upload-design.md, sections 4 and 5).

    manager = get_upload_manager()
    job = manager.submit("آیین‌نامه.pdf", data, domains=["policy"], title=None, ocr="auto")
    manager.job(job.id)   -> status queued | extracting | ocr | indexing | done | failed

Files are stored in knowledge/uploads/<hash12>__<safe name> and listed in
knowledge/uploads/manifest.yaml (machine-managed, merged with the hand-written
manifest). Extraction + indexing run in one background worker: OCR is CPU-bound
and slow, so jobs are queued and report their progress (page x of y).
"""

from __future__ import annotations

import hashlib
import io
import logging
import queue
import re
import threading
import time
import unicodedata
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from support_system.rag.extract.ocr import OcrUnavailable, cloud_allowed, default_engine
from support_system.rag.loaders import SUPPORTED_SUFFIXES, drop_cached_extraction
from support_system.rag.service import RagService, get_rag_service

log = logging.getLogger(__name__)

OCR_MODES = ("auto", "local", "cloud", "off")
MAX_ZIP_UNCOMPRESSED = 200 * 1024 * 1024
_RE_DOMAIN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")

_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
    ".xlsm": (b"PK\x03\x04",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".bmp": (b"BM",),
    ".webp": (b"RIFF",),
}
_ZIP_REQUIRED = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".xlsm": "xl/workbook.xml"}
_TEXT_SUFFIXES = {".csv", ".txt", ".md", ".markdown"}


class UploadError(ValueError):
    """The upload was rejected (message is shown to the user)."""


def safe_filename(name: str) -> str:
    """Base name with Persian letters kept; no path, no special characters."""
    name = unicodedata.normalize("NFC", Path(name.replace("\\", "/")).name)
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    stem = re.sub(r"[^\w؀-ۿ‌ .\-]", "_", stem).strip(" .")
    stem = re.sub(r"[\s_]+", "_", stem)[:80] or "document"
    return f"{stem}{suffix}"


def validate_upload(filename: str, data: bytes, max_bytes: int) -> str:
    """Check size, extension and file signature; returns the lower-case suffix."""
    suffix = Path(filename).suffix.lower()
    if suffix == ".doc":
        raise UploadError("قالب قدیمی .doc پشتیبانی نمی‌شود؛ فایل را در Word با قالب .docx ذخیره کنید.")
    if suffix == ".xls":
        raise UploadError("قالب قدیمی .xls پشتیبانی نمی‌شود؛ فایل را در Excel با قالب .xlsx ذخیره کنید.")
    if suffix not in SUPPORTED_SUFFIXES:
        raise UploadError(f"نوع فایل «{suffix or '?'}» پشتیبانی نمی‌شود.")
    if not data:
        raise UploadError("فایل خالی است.")
    if len(data) > max_bytes:
        raise UploadError(f"حجم فایل بیش از {max_bytes // (1024 * 1024)} مگابایت است.")
    signatures = _SIGNATURES.get(suffix)
    if signatures and not any(data.startswith(sig) for sig in signatures):
        raise UploadError("محتوای فایل با پسوند آن همخوانی ندارد.")
    if suffix == ".webp" and data[8:12] != b"WEBP":
        raise UploadError("محتوای فایل با پسوند آن همخوانی ندارد.")
    if suffix in _ZIP_REQUIRED:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                if _ZIP_REQUIRED[suffix] not in names:
                    raise UploadError("فایل Office معتبر نیست.")
                if sum(i.file_size for i in zf.infolist()) > MAX_ZIP_UNCOMPRESSED:
                    raise UploadError("حجم محتوای فشرده فایل بیش از حد مجاز است.")
        except zipfile.BadZipFile as e:
            raise UploadError("فایل Office خراب است.") from e
    if suffix in _TEXT_SUFFIXES and b"\x00" in data[:4096]:
        raise UploadError("فایل متنی معتبر نیست.")
    return suffix


@dataclass
class Job:
    id: str
    doc_id: str
    filename: str
    status: str = "queued"          # queued | extracting | ocr | indexing | done | failed
    current: int = 0
    total: int = 0
    message: str = ""
    error: str | None = None
    result: dict[str, Any] | None = None
    force: bool = False
    meta: dict[str, Any] = field(default_factory=dict)  # e.g. web page scan report
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("force")
        return d


class UploadManager:
    def __init__(self, service: RagService, max_mb: int = 50):
        self.service = service
        self.max_bytes = max_mb * 1024 * 1024
        self.dir: Path = service.settings.knowledge_dir / "uploads"
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._worker = threading.Thread(target=self._run, name="rag-uploads", daemon=True)
        self._worker.start()

    # -- registry (knowledge/uploads/manifest.yaml) ------------------------------
    @property
    def registry_path(self) -> Path:
        return self.service.uploads_manifest

    def _read(self) -> list[dict[str, Any]]:
        if not self.registry_path.exists():
            return []
        data = yaml.safe_load(self.registry_path.read_text(encoding="utf-8")) or {}
        return list(data.get("documents") or [])

    def _write(self, docs: list[dict[str, Any]]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        header = "# Managed by the API (uploads from the knowledge-base page). Do not edit by hand.\n"
        body = yaml.safe_dump({"documents": docs}, allow_unicode=True, sort_keys=False)
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(header + body, encoding="utf-8")
        tmp.replace(self.registry_path)

    # -- public API ---------------------------------------------------------------------
    def config(self) -> dict[str, Any]:
        return {
            "max_mb": self.max_bytes // (1024 * 1024),
            "types": sorted(s.lstrip(".") for s in SUPPORTED_SUFFIXES),
            "ocr_default": default_engine(),
            "cloud_allowed": cloud_allowed(),
            "ocr_modes": list(OCR_MODES),
        }

    def submit(
        self,
        filename: str,
        data: bytes,
        domains: list[str],
        title: str | None = None,
        ocr: str = "auto",
        extra: dict[str, Any] | None = None,
    ) -> Job:
        validate_upload(filename, data, self.max_bytes)
        domains = [d.strip().lower() for d in domains if d and d.strip()]
        if not domains:
            raise UploadError("حداقل یک دامنه برای سند انتخاب کنید.")
        if any(not _RE_DOMAIN.match(d) for d in domains):
            raise UploadError("نام دامنه نامعتبر است.")
        self._check_ocr(ocr)
        doc_hash = hashlib.sha256(data).hexdigest()
        with self._lock:
            docs = self._read()
            existing = next((d for d in docs if d.get("sha256") == doc_hash), None)
            if existing:  # same file again: update its settings, keep the stored copy
                existing.update({"domain": domains, "title": title or existing.get("title"), "ocr": ocr})
                doc_id = existing["path"]
            else:
                stored = f"{doc_hash[:12]}__{safe_filename(filename)}"
                self.dir.mkdir(parents=True, exist_ok=True)
                (self.dir / stored).write_bytes(data)
                doc_id = f"uploads/{stored}"
                docs.append({
                    "path": doc_id,
                    "domain": domains,
                    "title": (title or "").strip() or None,
                    "ocr": ocr,
                    "original_name": Path(filename.replace("\\", "/")).name,
                    "size": len(data),
                    "sha256": doc_hash,
                    "uploaded_at": datetime.now(timezone.utc).isoformat(),
                    **({"source_url": extra["source_url"]} if extra and extra.get("source_url") else {}),
                })
            self._write(docs)
            job = self._enqueue(doc_id, Path(filename).name)
            if extra:
                job.meta.update(extra)
            return job

    def submit_url(self, url: str, domains: list[str], title: str | None = None, ocr: str = "auto") -> Job:
        """Add a web page (HTML, text, PDF or Word behind a URL) to the knowledge base.

        The page is fetched with SSRF protection (guardrails/web.py); for HTML only the
        text a reader can see is kept, and the hidden parts (display:none, comments...)
        are scanned separately: hidden instructions for an AI mark a poisoned page.
        Indexing then goes through the same chunk scan as every other document.
        """
        from urllib.parse import urlparse

        from support_system.guardrails import screen_context
        from support_system.guardrails.web import UrlError, fetch_url, html_to_text

        try:
            fetched = fetch_url(url)
        except UrlError as e:
            raise UploadError(str(e)) from e
        except Exception as e:  # noqa: BLE001  network errors
            raise UploadError(f"دریافت صفحه ممکن نشد: {type(e).__name__}") from e

        parsed = urlparse(fetched.final_url)
        # "docs.example.com/help/refund" -> "docs_example_com_help_refund" (dots would look like a suffix)
        base = re.sub(r"[^\w\-]+", "_", f"{parsed.hostname or 'page'}{parsed.path}").strip("_")[:60] or "page"
        web: dict[str, Any] = {"source_url": fetched.final_url, "content_type": fetched.content_type,
                               "redirects": fetched.redirects, "bytes": len(fetched.data)}
        if fetched.suffix == ".html":
            page = html_to_text(fetched.data.decode("utf-8", errors="replace"))
            web.update({"hidden_elements": page.hidden_elements, "comments": len(page.comments),
                        "hidden_chars": len(page.hidden_text)})
            if page.hidden_text.strip():
                hidden = screen_context(page.hidden_text, f"{fetched.final_url} (hidden text)", stage="ingest", record=False)
                web["hidden_injection_score"] = round(hidden.score, 3)
                if hidden.finding is not None:
                    web["hidden_injection"] = hidden.finding.message
            if len(page.text) < 40:
                raise UploadError("متن قابل‌خواندنی در این صفحه پیدا نشد (شاید با جاوااسکریپت ساخته می‌شود).")
            heading = (title or page.title or parsed.hostname or "web page").strip()
            body = f"# {heading}\n\n> منبع: {fetched.final_url}\n\n{page.text}\n"
            filename, data, title = f"{base}.md", body.encode("utf-8"), title or page.title or None
        else:
            filename, data = f"{base}{fetched.suffix}", fetched.data
        return self.submit(filename, data, domains, title, ocr, extra={"source_url": fetched.final_url, "web": web})

    def reprocess(self, doc_id: str, ocr: str | None = None) -> Job:
        entry = self.service.entry(doc_id)
        if entry is None:
            raise KeyError(doc_id)
        if ocr is not None and ocr != entry.ocr:
            if not entry.uploaded:
                raise UploadError("روش OCR فقط برای اسناد بارگذاری‌شده قابل تغییر است (بقیه در manifest.yaml).")
            self._check_ocr(ocr)
            with self._lock:
                docs = self._read()
                for d in docs:
                    if d["path"] == doc_id:
                        d["ocr"] = ocr
                self._write(docs)
        return self._enqueue(doc_id, entry.original_name or Path(doc_id).name, force=True)

    def delete(self, doc_id: str) -> None:
        entry = self.service.entry(doc_id)
        if entry is None:
            raise KeyError(doc_id)
        if not entry.uploaded:
            raise UploadError("فقط اسناد بارگذاری‌شده از این صفحه حذف می‌شوند؛ بقیه را از manifest.yaml بردارید.")
        with self._lock:
            docs = self._read()
            record = next((d for d in docs if d["path"] == doc_id), None)
            self._write([d for d in docs if d["path"] != doc_id])
        self.service.store.delete_document(doc_id)
        path = self.service.settings.knowledge_dir / doc_id
        if record and record.get("sha256"):
            drop_cached_extraction(record["sha256"])
        path.unlink(missing_ok=True)

    def job(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def jobs(self) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)[:50]

    # -- worker -----------------------------------------------------------------------------
    def _check_ocr(self, ocr: str) -> None:
        if ocr not in OCR_MODES:
            raise UploadError(f"حالت OCR باید یکی از {', '.join(OCR_MODES)} باشد.")
        if ocr == "cloud" and not cloud_allowed():
            raise UploadError("OCR ابری روی این سرور غیرفعال است (اسناد از سازمان خارج نمی‌شوند).")

    def _enqueue(self, doc_id: str, filename: str, force: bool = False) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], doc_id=doc_id, filename=filename, force=force, message="در صف پردازش")
        self._jobs[job.id] = job
        self._queue.put(job.id)
        return job

    def _run(self) -> None:
        while True:
            job = self._jobs.get(self._queue.get())
            if job is None:
                continue
            try:
                self._process(job)
            except Exception as e:  # noqa: BLE001
                log.exception("Upload job %s failed", job.id)
                job.status, job.error, job.message = "failed", str(e), "خطا در پردازش"
                job.updated_at = time.time()

    def _process(self, job: Job) -> None:
        labels = {"extract": "استخراج متن", "ocr": "OCR صفحه", "index": "ساخت embedding و ایندکس"}

        def progress(stage: str, current: int, total: int) -> None:
            job.status = {"ocr": "ocr", "index": "indexing"}.get(stage, "extracting")
            job.current, job.total = current, total
            job.message = f"{labels.get(stage, stage)} {current} از {total}" if total > 1 else labels.get(stage, stage)
            job.updated_at = time.time()

        job.status, job.message, job.updated_at = "extracting", "شروع استخراج", time.time()
        try:
            result = self.service.index_entry(job.doc_id, progress=progress, use_cache=not job.force)
        except OcrUnavailable as e:
            raise RuntimeError(str(e)) from e
        job.result = result
        job.status = "done"
        job.message = (
            f"{result['chunks']} قطعه ایندکس شد" if result["chunks"] else "متنی برای ایندکس پیدا نشد؛ پیش‌نمایش را ببینید"
        )
        job.updated_at = time.time()


_manager: UploadManager | None = None
_manager_lock = threading.Lock()


def get_upload_manager() -> UploadManager:
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                import os

                _manager = UploadManager(get_rag_service(), int(os.getenv("RAG_UPLOAD_MAX_MB", "50")))
    return _manager
