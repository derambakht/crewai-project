"""Vector store (docs/rag-design.md, section 7).

One class for both environments; only the client differs:
    development -> QdrantClient(path=backend/.rag/qdrant)   (embedded, on disk)
    production  -> QdrantClient(url=QDRANT_URL, api_key=...) (Qdrant server)

Each point has a named dense vector ("dense", Semantic Search) and a named
sparse vector ("bm25", Keyword Search, IDF computed by Qdrant).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Protocol

from qdrant_client import QdrantClient, models

from support_system.rag.config import RagConfigError, RagSettings
from support_system.rag.sparse import Sparse

DENSE = "dense"
SPARSE = "bm25"


@dataclass
class Hit:
    id: str
    score: float
    payload: dict[str, Any]


class VectorStore(Protocol):
    """Interface kept small so another backend could be added later."""

    backend: str

    def ensure_collection(self, dimension: int) -> None: ...
    def document_index(self) -> dict[str, dict[str, Any]]: ...
    def delete_document(self, doc_id: str) -> None: ...
    def upsert(self, ids: list[str], dense: list[list[float]], sparse: list[Sparse], payloads: list[dict]) -> None: ...
    def search_batch(self, requests: list[tuple[str, Any]], domains: list[str] | None, limit: int) -> list[list[Hit]]: ...
    def count(self) -> int: ...


class QdrantStore:
    def __init__(self, settings: RagSettings):
        self.collection = settings.collection
        self._lock = threading.RLock()
        if settings.store == "qdrant":
            self.backend = "qdrant-server"
            self.location = settings.qdrant_url
            self.client = QdrantClient(
                url=settings.qdrant_url, api_key=settings.qdrant_api_key or None, timeout=30
            )
            try:
                self.client.get_collections()
            except Exception as e:  # fail fast: no silent fallback to the local store
                raise RagConfigError(f"Cannot reach the Qdrant server at {settings.qdrant_url}: {e}") from e
        else:
            self.backend = "qdrant-local"
            settings.local_path.mkdir(parents=True, exist_ok=True)
            self.location = str(settings.local_path)
            try:
                self.client = QdrantClient(path=str(settings.local_path))
            except RuntimeError as e:
                if "already accessed" in str(e):
                    raise RagConfigError(
                        f"The local vector database at {settings.local_path} is in use by another "
                        "process (local Qdrant allows one process per folder). Stop the API server "
                        "or index through POST /api/rag/ingest."
                    ) from e
                raise

    # -- collection --------------------------------------------------------
    def ensure_collection(self, dimension: int) -> None:
        with self._lock:
            if self.client.collection_exists(self.collection):
                info = self.client.get_collection(self.collection)
                vectors = info.config.params.vectors
                size = vectors[DENSE].size if isinstance(vectors, dict) else None
                if size != dimension:
                    raise RagConfigError(
                        f"Collection {self.collection} has dense size {size}, the embedding model gives "
                        f"{dimension}. Delete the collection or change RAG_COLLECTION."
                    )
                return
            self.client.create_collection(
                self.collection,
                vectors_config={DENSE: models.VectorParams(size=dimension, distance=models.Distance.COSINE)},
                sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
            )
            if self.backend == "qdrant-server":  # payload indexes have no effect in local mode
                for field in ("domain", "doc_id"):
                    self.client.create_payload_index(
                        self.collection, field, field_schema=models.PayloadSchemaType.KEYWORD
                    )

    def drop_collection(self) -> None:
        with self._lock:
            if self.client.collection_exists(self.collection):
                self.client.delete_collection(self.collection)

    # -- documents ----------------------------------------------------------
    def document_index(self) -> dict[str, dict[str, Any]]:
        """doc_id -> document info, read from the first chunk of every document."""
        docs: dict[str, dict[str, Any]] = {}
        with self._lock:
            if not self.client.collection_exists(self.collection):
                return docs
            offset = None
            first = models.Filter(must=[models.FieldCondition(key="chunk_index", match=models.MatchValue(value=0))])
            while True:
                points, offset = self.client.scroll(
                    self.collection, scroll_filter=first, limit=256, offset=offset,
                    with_payload=["doc_id", "doc_hash", "pipeline_version", "title", "domain",
                                  "doc_chunks", "indexed_at", "embedding_model", "pages",
                                  "ocr", "uploaded", "original_name", "extraction",
                                  "source_url", "guardrails"],
                    with_vectors=False,
                )
                for p in points:
                    docs[p.payload["doc_id"]] = dict(p.payload)
                if offset is None:
                    break
        return docs

    def delete_document(self, doc_id: str) -> None:
        with self._lock:
            self.client.delete(
                self.collection,
                points_selector=models.FilterSelector(
                    filter=models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])
                ),
                wait=True,
            )

    def upsert(self, ids: list[str], dense: list[list[float]], sparse: list[Sparse], payloads: list[dict]) -> None:
        points = []
        for pid, vec, sp, payload in zip(ids, dense, sparse, payloads):
            vector: dict[str, Any] = {DENSE: vec}
            if sp:
                vector[SPARSE] = models.SparseVector(indices=sp.indices, values=sp.values)
            points.append(models.PointStruct(id=pid, vector=vector, payload=payload))
        with self._lock:
            for start in range(0, len(points), 128):
                self.client.upsert(self.collection, points=points[start : start + 128], wait=True)

    def count(self) -> int:
        with self._lock:
            if not self.client.collection_exists(self.collection):
                return 0
            return self.client.count(self.collection, exact=True).count

    # -- search ---------------------------------------------------------------
    def search_batch(
        self, requests: list[tuple[str, Any]], domains: list[str] | None, limit: int
    ) -> list[list[Hit]]:
        """Run several branch queries in one round trip.

        requests: ("dense", vector) or ("bm25", Sparse) per branch.
        """
        flt = (
            models.Filter(must=[models.FieldCondition(key="domain", match=models.MatchAny(any=list(domains)))])
            if domains
            else None
        )
        batch = []
        for using, query in requests:
            if using == SPARSE:
                query = models.SparseVector(indices=query.indices, values=query.values)
            batch.append(
                models.QueryRequest(query=query, using=using, filter=flt, limit=limit, with_payload=True)
            )
        if not batch:
            return []
        with self._lock:
            responses = self.client.query_batch_points(self.collection, requests=batch)
        return [[Hit(str(p.id), float(p.score), dict(p.payload or {})) for p in r.points] for r in responses]

    def close(self) -> None:
        with self._lock:
            self.client.close()
