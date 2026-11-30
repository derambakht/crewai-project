"""RAG settings from environment variables (docs/rag-design.md, sections 7-9).

    APP_ENV=development   -> local Qdrant on disk (backend/.rag/qdrant)
    APP_ENV=production    -> Qdrant server (QDRANT_URL required, no fallback)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

BACKEND_DIR = Path(__file__).resolve().parents[2]

SearchMode = Literal["hybrid", "semantic", "keyword"]
SEARCH_MODES: tuple[str, ...] = ("hybrid", "semantic", "keyword")
# bump when normalization/chunking/extraction changes: documents are re-indexed
# 3: chunks are scanned by the guardrails (indirect prompt injection) before indexing
PIPELINE_VERSION = 3


class RagConfigError(RuntimeError):
    """Invalid RAG configuration (e.g. production without QDRANT_URL)."""


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _env_bool(name: str, default: bool) -> bool:
    value = _env(name)
    return default if not value else value.lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


def _env_float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@dataclass(frozen=True)
class RagSettings:
    app_env: str
    store: Literal["local", "qdrant"]
    local_path: Path
    qdrant_url: str
    qdrant_api_key: str
    collection_prefix: str
    knowledge_dir: Path
    manifest: Path
    embedding_provider: str
    embedding_model: str
    embedding_batch: int
    reranker: Literal["cross_encoder", "llm", "none"]
    rerank_model: str
    rerank_top_n: int
    rerank_threads: int
    rerank_cuda: bool
    rerank_max_chars: int
    llm_model: str
    search_mode: SearchMode
    query_expansion: bool
    expansion_timeout: float
    candidates: int
    top_k: int
    min_score: float
    semantic_min_score: float
    chunk_target: int
    chunk_max: int
    chunk_overlap: int
    admin_token: str

    @property
    def production(self) -> bool:
        return self.app_env == "production"

    @property
    def collection(self) -> str:
        """One collection per embedding model (vector sizes differ)."""
        return f"{self.collection_prefix}__{_slug(self.embedding_model)}"

    @classmethod
    def from_env(cls) -> "RagSettings":
        app_env = _env("APP_ENV", "development").lower()
        if app_env not in {"development", "production"}:
            raise RagConfigError(f"APP_ENV must be 'development' or 'production', got {app_env!r}")

        store = _env("RAG_VECTOR_STORE", "auto").lower()
        if store == "auto":
            store = "qdrant" if app_env == "production" else "local"
        if store not in {"local", "qdrant"}:
            raise RagConfigError(f"RAG_VECTOR_STORE must be auto, local or qdrant, got {store!r}")
        if app_env == "production" and store != "qdrant":
            raise RagConfigError("In production the vector store must be the Qdrant server (RAG_VECTOR_STORE=qdrant).")

        qdrant_url = _env("QDRANT_URL")
        if store == "qdrant" and not qdrant_url:
            raise RagConfigError(
                "QDRANT_URL is required when the vector store is the Qdrant server "
                f"(APP_ENV={app_env}). There is no fallback to the local database."
            )

        reranker = _env("RAG_RERANKER", "cross_encoder").lower()
        if reranker not in {"cross_encoder", "llm", "none"}:
            raise RagConfigError(f"RAG_RERANKER must be cross_encoder, llm or none, got {reranker!r}")
        mode = _env("RAG_SEARCH_MODE", "hybrid").lower()
        if mode not in SEARCH_MODES:
            raise RagConfigError(f"RAG_SEARCH_MODE must be one of {SEARCH_MODES}, got {mode!r}")

        knowledge_dir = Path(_env("RAG_KNOWLEDGE_DIR", str(BACKEND_DIR / "knowledge")))
        return cls(
            app_env=app_env,
            store=store,  # type: ignore[arg-type]
            local_path=Path(_env("RAG_LOCAL_PATH", str(BACKEND_DIR / ".rag" / "qdrant"))),
            qdrant_url=qdrant_url,
            qdrant_api_key=_env("QDRANT_API_KEY"),
            collection_prefix=_env("RAG_COLLECTION", "support_kb"),
            knowledge_dir=knowledge_dir,
            manifest=Path(_env("RAG_MANIFEST", str(knowledge_dir / "manifest.yaml"))),
            embedding_provider=_env("RAG_EMBEDDING_PROVIDER", "openai").lower(),
            embedding_model=_env("RAG_EMBEDDING_MODEL", "text-embedding-3-small"),
            embedding_batch=_env_int("RAG_EMBEDDING_BATCH", 64),
            reranker=reranker,  # type: ignore[arg-type]
            rerank_model=_env("RAG_RERANK_MODEL", "BAAI/bge-reranker-v2-m3-int8"),
            # The cross-encoder is a large model (XLM-R, 568M): on a laptop CPU it
            # needs ~0.6-0.9 s per chunk, so only the best fused candidates are
            # reranked. Use RAG_RERANK_CUDA=true (onnxruntime-gpu) on a GPU server.
            rerank_top_n=_env_int("RAG_RERANK_TOP_N", 8),
            rerank_threads=_env_int("RAG_RERANK_THREADS", max(1, min(6, (os.cpu_count() or 2) // 2))),
            rerank_cuda=_env_bool("RAG_RERANK_CUDA", False),
            rerank_max_chars=_env_int("RAG_RERANK_MAX_CHARS", 1000),
            llm_model=_env("RAG_LLM_MODEL", _env("MODEL", "gpt-4o-mini")),
            search_mode=mode,  # type: ignore[arg-type]
            query_expansion=_env_bool("RAG_QUERY_EXPANSION", True),
            expansion_timeout=_env_float("RAG_EXPANSION_TIMEOUT", 8.0),
            candidates=_env_int("RAG_CANDIDATES", 30),
            top_k=_env_int("RAG_TOP_K", 5),
            # Calibrated with scripts/rag_eval.py: best relevant passage >= 0.021,
            # irrelevant queries <= 0.001 (bge-reranker-v2-m3, sigmoid scores).
            min_score=_env_float("RAG_MIN_SCORE", 0.02),
            semantic_min_score=_env_float("RAG_SEMANTIC_MIN_SCORE", 0.25),
            chunk_target=_env_int("RAG_CHUNK_TARGET", 800),
            chunk_max=_env_int("RAG_CHUNK_MAX", 1200),
            chunk_overlap=_env_int("RAG_CHUNK_OVERLAP", 200),
            admin_token=_env("RAG_ADMIN_TOKEN"),
        )
