"""Dense embeddings for Semantic Search (docs/rag-design.md, sections 6-1 and 8-4).

    RAG_EMBEDDING_PROVIDER=openai     (default) RAG_EMBEDDING_MODEL=text-embedding-3-small
    RAG_EMBEDDING_PROVIDER=fastembed  local ONNX, e.g. intfloat/multilingual-e5-large
"""

from __future__ import annotations

import threading
from typing import Protocol

from support_system.rag.config import BACKEND_DIR, RagSettings

MODELS_DIR = BACKEND_DIR / ".rag" / "models"


class Embedder(Protocol):
    name: str

    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_queries(self, texts: list[str]) -> list[list[float]]: ...


class OpenAIEmbedder:
    _DIMENSIONS = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072, "text-embedding-ada-002": 1536}

    def __init__(self, model: str, batch: int = 64):
        from openai import OpenAI

        self.name = model
        self.batch = batch
        self._client = OpenAI()
        self._dim = self._DIMENSIONS.get(model)
        self.calls = 0  # number of API requests (used by tests and ingest reports)

    @property
    def dimension(self) -> int:
        if self._dim is None:
            self._dim = len(self.embed_queries(["dimension"])[0])
        return self._dim

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch):
            batch = [t if t.strip() else " " for t in texts[start : start + self.batch]]
            response = self._client.embeddings.create(model=self.name, input=batch)
            self.calls += 1
            vectors.extend(item.embedding for item in sorted(response.data, key=lambda d: d.index))
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)


class FastEmbedEmbedder:
    """Local ONNX embeddings; e5 models need "query: " / "passage: " prefixes."""

    def __init__(self, model: str, batch: int = 32):
        from fastembed import TextEmbedding

        self.name = model
        self.batch = batch
        self._model = TextEmbedding(model_name=model, cache_dir=str(MODELS_DIR))
        self._lock = threading.Lock()
        self._e5 = "e5" in model.lower()
        self._dim: int | None = None
        self.calls = 0

    @property
    def dimension(self) -> int:
        if self._dim is None:
            self._dim = len(self.embed_queries(["dimension"])[0])
        return self._dim

    def _embed(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            self.calls += 1
            return [v.tolist() for v in self._model.embed(texts, batch_size=self.batch)]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([f"passage: {t}" for t in texts] if self._e5 else texts)

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        return self._embed([f"query: {t}" for t in texts] if self._e5 else texts)


def create_embedder(settings: RagSettings) -> Embedder:
    if settings.embedding_provider == "openai":
        return OpenAIEmbedder(settings.embedding_model, settings.embedding_batch)
    if settings.embedding_provider == "fastembed":
        return FastEmbedEmbedder(settings.embedding_model)
    raise ValueError(f"Unknown RAG_EMBEDDING_PROVIDER: {settings.embedding_provider} (openai | fastembed)")
