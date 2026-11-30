"""RagService: indexing and retrieval (docs/rag-design.md, sections 5-9).

    service = get_rag_service()
    service.ingest()                                    # idempotent
    response = service.search("پولمو پس میدین؟", domains=["policy"])
    response.results -> RetrievedChunk (text, citation, scores, ranks)

Search pipeline:
    normalize -> [query expansion] -> Semantic branches (dense, one per query)
    + Keyword branch (Persian BM25) -> one batched Qdrant request
    -> Reciprocal Rank Fusion -> rerank (cross-encoder) -> threshold -> top-k
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

import yaml

from support_system.rag import events
from support_system.rag.chunker import SECTION_SEP, chunk_document
from support_system.rag.config import PIPELINE_VERSION, SEARCH_MODES, RagConfigError, RagSettings
from support_system.rag.embeddings import Embedder, create_embedder
from support_system.rag.loaders import file_hash, load_document
from support_system.rag.persian import normalize_semantic
from support_system.rag.query_expansion import expand_query
from support_system.rag.reranker import CrossEncoderReranker, NoReranker, Reranker, create_reranker
from support_system.rag.sparse import encode_document, encode_query
from support_system.rag.store import DENSE, SPARSE, Hit, QdrantStore, VectorStore

log = logging.getLogger(__name__)

RRF_K = 60
_ID_NAMESPACE = uuid.UUID("6f1d3c2e-8a4b-4c1e-9f7a-2b5d8e0c4a91")


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------
@dataclass
class RetrievedChunk:
    id: str
    doc_id: str
    title: str
    section: str
    page: int | None
    domain: list[str]
    text: str
    score: float                       # final score (rerank, or fused when rerank is off)
    rerank_score: float | None = None
    fused_score: float = 0.0
    fused_rank: int | None = None
    semantic_score: float | None = None
    semantic_rank: int | None = None
    keyword_score: float | None = None
    keyword_rank: int | None = None

    @property
    def citation(self) -> str:
        parts = [p for p in (self.title, self.section) if p]
        page = f" (ص {self.page})" if self.page else ""
        return SECTION_SEP.join(parts) + page


@dataclass
class SearchResponse:
    query: str
    mode: str
    results: list[RetrievedChunk]
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "mode": self.mode,
            "results": [{**asdict(r), "citation": r.citation} for r in self.results],
            "diagnostics": self.diagnostics,
        }


@dataclass
class ManifestEntry:
    path: str
    domains: list[str]
    title: str | None = None
    ocr: str = "auto"                  # auto | local | cloud | off (PDFs and images)
    uploaded: bool = False             # from the UI (knowledge/uploads/manifest.yaml)
    original_name: str | None = None
    uploaded_at: str | None = None
    source_url: str | None = None       # web pages added by URL


def _entries(data: dict, uploaded: bool) -> list[ManifestEntry]:
    out = []
    for item in (data or {}).get("documents", []) or []:
        domain = item.get("domain") or []
        out.append(
            ManifestEntry(
                path=str(item["path"]).replace("\\", "/"),
                domains=[domain] if isinstance(domain, str) else list(domain),
                title=item.get("title"),
                ocr=item.get("ocr", "auto"),
                uploaded=uploaded,
                original_name=item.get("original_name"),
                uploaded_at=item.get("uploaded_at"),
                source_url=item.get("source_url"),
            )
        )
    return out


# ---------------------------------------------------------------------------
# service
# ---------------------------------------------------------------------------
class RagService:
    def __init__(
        self,
        settings: RagSettings,
        store: VectorStore | None = None,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
    ):
        self.settings = settings
        self.store = store or QdrantStore(settings)
        self.embedder = embedder or create_embedder(settings)
        self.reranker = reranker or create_reranker(settings)
        self._ingest_lock = threading.Lock()
        self.ready = False
        self.last_ingest: dict[str, Any] | None = None
        self.last_error: str | None = None
        self.rerank_error: str | None = None
        self.last_guard_report: dict[str, Any] | None = None

    # -- manifest --------------------------------------------------------------
    @property
    def uploads_manifest(self):
        return self.settings.knowledge_dir / "uploads" / "manifest.yaml"

    def manifest(self) -> list[ManifestEntry]:
        """Hand-written knowledge/manifest.yaml + documents uploaded from the UI."""
        entries = _entries(yaml.safe_load(self.settings.manifest.read_text(encoding="utf-8")), uploaded=False)
        if self.uploads_manifest.exists():
            entries += _entries(yaml.safe_load(self.uploads_manifest.read_text(encoding="utf-8")), uploaded=True)
        return entries

    def entry(self, doc_id: str) -> ManifestEntry | None:
        return next((e for e in self.manifest() if e.path == doc_id), None)

    # -- indexing ----------------------------------------------------------------
    def ingest(self, force: bool = False) -> dict[str, Any]:
        """Index new/changed documents, remove deleted ones. Safe to call often."""
        with self._ingest_lock:
            start = time.perf_counter()
            report: dict[str, Any] = {"indexed": [], "skipped": [], "removed": [], "errors": [], "chunks": 0}
            calls_before = getattr(self.embedder, "calls", 0)
            self.store.ensure_collection(self.embedder.dimension)
            existing = self.store.document_index()
            entries = self.manifest()

            for entry in entries:
                path = self.settings.knowledge_dir / entry.path
                if not path.exists():
                    report["errors"].append({"doc_id": entry.path, "error": "file not found"})
                    continue
                doc_hash = file_hash(path)
                prev = existing.get(entry.path)
                unchanged = (
                    prev
                    and prev.get("doc_hash") == doc_hash
                    and prev.get("pipeline_version") == PIPELINE_VERSION
                    and sorted(prev.get("domain") or []) == sorted(entry.domains)
                    and (entry.title is None or prev.get("title") == entry.title)
                    and prev.get("ocr", "auto") == entry.ocr
                )
                if unchanged and not force:
                    report["skipped"].append(entry.path)
                    continue
                try:
                    n, _ = self._index_document(entry, path)
                    report["indexed"].append({"doc_id": entry.path, "chunks": n})
                    report["chunks"] += n
                except Exception as e:  # noqa: BLE001  one bad file must not stop the others
                    log.exception("Indexing %s failed", entry.path)
                    report["errors"].append({"doc_id": entry.path, "error": str(e)})

            wanted = {e.path for e in entries}
            for doc_id in existing:
                if doc_id not in wanted:
                    self.store.delete_document(doc_id)
                    report["removed"].append(doc_id)

            report["embedding_requests"] = getattr(self.embedder, "calls", 0) - calls_before
            report["seconds"] = round(time.perf_counter() - start, 2)
            report["at"] = datetime.now(timezone.utc).isoformat()
            self.last_ingest = report
            self.ready = True
            self.last_error = None
            return report

    def index_entry(self, doc_id: str, progress=None, use_cache: bool = True) -> dict[str, Any]:
        """(Re)index one document now: used for uploads. Returns chunks + extraction summary."""
        entry = self.entry(doc_id)
        if entry is None:
            raise KeyError(doc_id)
        path = self.settings.knowledge_dir / entry.path
        with self._ingest_lock:
            self.store.ensure_collection(self.embedder.dimension)
            chunks, doc = self._index_document(entry, path, progress, use_cache)
            guard = dict(self.last_guard_report or {})
        return {"doc_id": doc_id, "chunks": chunks, "title": doc.title,
                "extraction": doc.report.summary() if doc.report else None,
                "guardrails": guard}

    def preview(self, doc_id: str) -> dict[str, Any]:
        """Extracted text per page + extraction report (cached for PDFs and images)."""
        entry = self.entry(doc_id)
        if entry is None:
            raise KeyError(doc_id)
        doc = load_document(self.settings.knowledge_dir / entry.path, entry.path, entry.title, ocr=entry.ocr)
        return {
            "doc_id": doc_id,
            "title": doc.title,
            "sections": [{"path": s.path, "blocks": len(s.blocks)} for s in doc.sections],
            "report": doc.report.to_dict() if doc.report else None,
            "summary": doc.report.summary() if doc.report else None,
        }

    def _guard_chunks(self, entry: ManifestEntry, chunks: list) -> tuple[list, dict[str, Any]]:
        """Data-poisoning defence (OWASP LLM04/LLM08): scan every chunk before it is embedded.

        quarantine  the chunk tries to instruct an AI (or the judge says so) -> not indexed
        sanitize    suspicious sentences / hidden characters neutralized -> indexed cleaned
        """
        report: dict[str, Any] = {"scanned": len(chunks), "quarantined": [], "sanitized": [], "judge_calls": 0}
        try:
            from support_system.guardrails import get_settings as guard_settings
            from support_system.guardrails import screen_context
            from support_system.guardrails.judge import JudgeError, judge_available, judge_text
        except Exception as e:  # noqa: BLE001
            log.warning("guardrails unavailable, indexing without the injection scan: %s", e)
            return chunks, report
        gs = guard_settings()
        if not gs.enabled:
            return chunks, report
        kept = []
        for chunk in chunks:
            decision = screen_context(chunk.text, f"{entry.path}#{chunk.index}", stage="ingest", record=False)
            quarantine = decision.quarantined
            reason = decision.finding.message if decision.finding else ""
            # gray zone: ask the judge whether the passage instructs an AI
            if not quarantine and decision.score >= gs.context_sanitize_threshold and judge_available():
                try:
                    report["judge_calls"] += 1
                    verdict = judge_text(chunk.text)
                    if verdict.injection >= 0.7:
                        quarantine, reason = True, f"judge: {verdict.reason}"
                except JudgeError as e:
                    log.warning("ingest judge failed: %s", e)
            item = {"chunk": chunk.index, "section": chunk.section, "score": round(decision.score, 3),
                    "preview": chunk.text[:160], "reason": reason[:200]}
            if quarantine and gs.mode == "enforce":
                report["quarantined"].append(item)
                continue
            if decision.changed:
                chunk.text = decision.text
                report["sanitized"].append(item)
            kept.append(chunk)
        for i, chunk in enumerate(kept):  # contiguous indexes (chunk 0 carries the document info)
            chunk.index = i
        if report["quarantined"] or report["sanitized"]:
            log.warning("guardrails on %s: %d quarantined, %d sanitized chunks",
                        entry.path, len(report["quarantined"]), len(report["sanitized"]))
        return kept, report

    def _index_document(self, entry: ManifestEntry, path, progress=None, use_cache: bool = True):
        doc = load_document(path, entry.path, entry.title, ocr=entry.ocr, progress=progress, use_cache=use_cache)
        if progress:
            progress("index", 0, 1)
        s = self.settings
        chunks = chunk_document(doc, s.chunk_target, s.chunk_max, s.chunk_overlap)
        chunks, guard_report = self._guard_chunks(entry, chunks)
        self.last_guard_report = {"doc_id": entry.path, **guard_report}
        guard_summary = {"quarantined": len(guard_report["quarantined"]), "sanitized": len(guard_report["sanitized"]),
                         "scanned": guard_report["scanned"]}
        texts = [c.embedding_text(doc.title) for c in chunks]
        dense = self.embedder.embed_documents(texts) if texts else []
        sparse = [encode_document(t) for t in texts]
        now = datetime.now(timezone.utc).isoformat()
        ids, payloads = [], []
        for chunk, text_semantic in zip(chunks, texts):
            ids.append(str(uuid.uuid5(_ID_NAMESPACE, f"{entry.path}:{doc.doc_hash}:{chunk.index}")))
            payloads.append(
                {
                    "doc_id": entry.path,
                    "doc_hash": doc.doc_hash,
                    "title": doc.title,
                    "section": chunk.section,
                    "page": chunk.page,
                    "pages": doc.pages,
                    "chunk_index": chunk.index,
                    "doc_chunks": len(chunks),
                    "domain": entry.domains,
                    "lang": chunk.lang,
                    "text": chunk.text,
                    "text_semantic": text_semantic,
                    "pipeline_version": PIPELINE_VERSION,
                    "embedding_model": self.embedder.name,
                    "indexed_at": now,
                    "ocr": entry.ocr,
                    "uploaded": entry.uploaded,
                    "original_name": entry.original_name,
                    "source_url": entry.source_url,
                    "extraction": doc.report.summary() if doc.report else None,
                    "guardrails": guard_summary,
                }
            )
        self.store.delete_document(entry.path)
        self.store.upsert(ids, dense, sparse, payloads)
        return len(chunks), doc

    def ensure_ready(self) -> None:
        if self.ready:
            return
        try:
            self.ingest()
        except Exception as e:
            self.last_error = str(e)
            raise

    def warm_up(self) -> None:
        """Index (if needed), load the reranker model and open the LLM/embedding
        clients, so the first chat does not pay the start-up cost."""
        self.ensure_ready()
        try:
            self.embedder.embed_queries(["warm up"])
            if self.settings.query_expansion:
                expand_query(self.settings.llm_model, "بازگشت وجه", self.settings.expansion_timeout)
        except Exception as e:  # noqa: BLE001
            log.warning("RAG warm-up call failed: %s", e)
        if isinstance(self.reranker, CrossEncoderReranker):
            try:
                self.reranker.load()
                self.reranker.score("گرم کردن", ["warm up"])
                self.rerank_error = None
            except Exception as e:
                self.rerank_error = str(e)
                if self.settings.production:
                    raise RagConfigError(f"Reranker {self.reranker.name} could not be loaded: {e}") from e
                log.warning("Reranker unavailable, results keep the fused order: %s", e)

    # -- search ------------------------------------------------------------------
    def search(
        self,
        query: str,
        domains: list[str] | None = None,
        mode: str | None = None,
        top_k: int | None = None,
        rerank: bool = True,
        expand: bool | None = None,
        caller: str | None = None,
    ) -> SearchResponse:
        mode = (mode or self.settings.search_mode).lower()
        if mode not in SEARCH_MODES:
            raise ValueError(f"mode must be one of {SEARCH_MODES}")
        started = events.emit_started(self, query, mode, domains, caller)
        try:
            response = self._search(query, domains, mode, top_k, rerank, expand)
        except Exception as e:
            events.emit_finished(self, started, events.RagSearchFailedEvent(query=query, mode=mode, error=str(e)))
            raise
        events.emit_finished(
            self,
            started,
            events.RagSearchCompletedEvent(query=query, mode=mode, details={**response.to_dict(), "caller": caller}),
        )
        return response

    def _search(
        self, query: str, domains: list[str] | None, mode: str, top_k: int | None, rerank: bool, expand: bool | None
    ) -> SearchResponse:
        s = self.settings
        self.ensure_ready()
        timings: dict[str, float] = {}
        t0 = time.perf_counter()
        top_k = top_k or s.top_k
        q_sem = normalize_semantic(query)
        q_sparse = encode_query(q_sem)
        diag: dict[str, Any] = {
            "normalized_query": q_sem,
            "keyword_terms": q_sparse.terms,
            "domains": domains,
            "expansions": [],
            "backend": self.store.backend,
        }

        # 1) Semantic Search queries (original + expansions)
        semantic_queries: list[str] = []
        if mode in ("hybrid", "semantic"):
            semantic_queries = [q_sem]
            if expand if expand is not None else s.query_expansion:
                exp = expand_query(s.llm_model, query, s.expansion_timeout)
                semantic_queries += exp.queries
                diag["expansions"] = exp.queries
                if exp.error:
                    diag["expansion_error"] = exp.error
                timings["expansion_ms"] = round(exp.ms, 1)
        requests: list[tuple[str, Any]] = []
        if semantic_queries:
            t = time.perf_counter()
            vectors = self.embedder.embed_queries(semantic_queries)
            timings["embedding_ms"] = round((time.perf_counter() - t) * 1000, 1)
            requests += [(DENSE, v) for v in vectors]
        if mode in ("hybrid", "keyword") and q_sparse:
            requests.append((SPARSE, q_sparse))

        # 2) one batched request to the vector store
        t = time.perf_counter()
        branches = self.store.search_batch(requests, domains, s.candidates)
        timings["search_ms"] = round((time.perf_counter() - t) * 1000, 1)
        n_sem = len(semantic_queries)
        semantic_branches, keyword_branches = branches[:n_sem], branches[n_sem:]

        # 3) Reciprocal Rank Fusion (k=60) + per-branch ranks for the trace
        fused: dict[str, RetrievedChunk] = {}
        fused_score: dict[str, float] = {}

        def chunk_of(hit: Hit) -> RetrievedChunk:
            if hit.id not in fused:
                p = hit.payload
                fused[hit.id] = RetrievedChunk(
                    id=hit.id, doc_id=p.get("doc_id", ""), title=p.get("title", ""),
                    section=p.get("section", ""), page=p.get("page"), domain=p.get("domain") or [],
                    text=p.get("text", ""), score=0.0,
                )
                fused[hit.id]._passage = p.get("text_semantic", "")  # type: ignore[attr-defined]
                fused_score[hit.id] = 0.0
            return fused[hit.id]

        for branch in semantic_branches:
            for rank, hit in enumerate(branch, start=1):
                c = chunk_of(hit)
                fused_score[hit.id] += 1.0 / (RRF_K + rank)
                if c.semantic_rank is None or rank < c.semantic_rank:
                    c.semantic_rank = rank
                c.semantic_score = max(c.semantic_score or 0.0, round(hit.score, 4))
        for branch in keyword_branches:
            for rank, hit in enumerate(branch, start=1):
                c = chunk_of(hit)
                fused_score[hit.id] += 1.0 / (RRF_K + rank)
                c.keyword_rank, c.keyword_score = rank, round(hit.score, 4)

        ordered = sorted(fused.values(), key=lambda c: fused_score[c.id], reverse=True)
        for i, c in enumerate(ordered, start=1):
            c.fused_rank, c.fused_score = i, round(fused_score[c.id], 5)
        candidates = ordered[: s.candidates]
        diag["candidates"] = len(candidates)
        diag["branches"] = {"semantic": len(semantic_branches), "keyword": len(keyword_branches)}

        # 4) rerank the best fused candidates, threshold, top-k.
        # The reranker sees the original question plus the first formal rewrite:
        # on colloquial Persian the original alone scores the right passages
        # near zero, the rewrite alone could drift from what was asked.
        use_rerank = rerank and not isinstance(self.reranker, NoReranker) and candidates
        results: list[RetrievedChunk]
        if use_rerank:
            t = time.perf_counter()
            rerank_query = f"{q_sem} | {diag['expansions'][0]}" if diag["expansions"] else q_sem
            pool = candidates[: s.rerank_top_n]
            try:
                scores = self.reranker.score(
                    rerank_query, [getattr(c, "_passage", c.text)[: s.rerank_max_chars] for c in pool]
                )
                for c, sc in zip(pool, scores):
                    c.rerank_score = round(sc, 4)
                    c.score = c.rerank_score
                diag["rerank_query"] = rerank_query
                diag["reranked"] = len(pool)
                ranked = sorted(pool, key=lambda c: c.rerank_score or 0.0, reverse=True)
                results = [c for c in ranked if (c.rerank_score or 0.0) >= s.min_score][:top_k]
                diag["reranker"] = self.reranker.name
                diag["threshold"] = s.min_score
            except Exception as e:  # noqa: BLE001  degrade to fused order, never break the chat
                log.warning("Rerank failed: %s", e)
                diag["rerank_error"] = str(e)
                use_rerank = False
            timings["rerank_ms"] = round((time.perf_counter() - t) * 1000, 1)
        if not use_rerank:
            pool = candidates
            if mode == "semantic":
                pool = [c for c in pool if (c.semantic_score or 0.0) >= s.semantic_min_score]
                diag["threshold"] = s.semantic_min_score
            for c in pool:
                c.score = c.semantic_score if mode == "semantic" else c.fused_score
            results = pool[:top_k]
            diag["reranker"] = None

        diag["candidate_list"] = [
            {
                "id": c.id, "title": c.title, "section": c.section,
                "semantic_rank": c.semantic_rank, "semantic_score": c.semantic_score,
                "keyword_rank": c.keyword_rank, "keyword_score": c.keyword_score,
                "fused_rank": c.fused_rank, "rerank_score": c.rerank_score,
                "selected": c in results,
            }
            for c in candidates[:15]
        ]
        timings["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        diag["timings"] = timings
        return SearchResponse(query=query, mode=mode, results=results, diagnostics=diag)

    # -- info ----------------------------------------------------------------------
    def documents(self) -> list[dict[str, Any]]:
        index = self.store.document_index()
        out = []
        for entry in self.manifest():
            info = index.get(entry.path, {})
            out.append(
                {
                    "doc_id": entry.path,
                    "title": info.get("title") or entry.title or entry.path,
                    "domain": entry.domains,
                    "chunks": info.get("doc_chunks", 0),
                    "pages": info.get("pages"),
                    "indexed": bool(info),
                    "indexed_at": info.get("indexed_at"),
                    "doc_hash": (info.get("doc_hash") or "")[:12],
                    "uploaded": entry.uploaded,
                    "original_name": entry.original_name,
                    "uploaded_at": entry.uploaded_at,
                    "ocr": entry.ocr,
                    "extraction": info.get("extraction"),
                    "source_url": entry.source_url,
                    "guardrails": info.get("guardrails"),
                }
            )
        return out

    def status(self) -> dict[str, Any]:
        s = self.settings
        reranker_loaded = getattr(self.reranker, "loaded", None)
        try:
            chunks = self.store.count()
        except Exception:  # noqa: BLE001
            chunks = None
        return {
            "app_env": s.app_env,
            "backend": self.store.backend,
            "location": getattr(self.store, "location", None),
            "collection": s.collection,
            "embedding": {"provider": s.embedding_provider, "model": s.embedding_model},
            "reranker": {"type": s.reranker, "model": self.reranker.name, "loaded": reranker_loaded, "error": self.rerank_error},
            "search_mode": s.search_mode,
            "modes": list(SEARCH_MODES),
            "query_expansion": s.query_expansion,
            "candidates": s.candidates,
            "top_k": s.top_k,
            "min_score": s.min_score,
            "semantic_min_score": s.semantic_min_score,
            "chunks": chunks,
            "ready": self.ready,
            "last_ingest": self.last_ingest,
            "error": self.last_error,
        }


_service: RagService | None = None
_service_lock = threading.Lock()


def get_rag_service() -> RagService:
    """Process-wide service (one vector store client, one reranker model)."""
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = RagService(RagSettings.from_env())
    return _service


def rag_enabled() -> bool:
    import os

    return os.getenv("RAG_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}
