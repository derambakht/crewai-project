"""Offline fixtures: a deterministic embedder and a local Qdrant in a temp folder."""

from __future__ import annotations

import hashlib
import math
from dataclasses import replace
from pathlib import Path

import pytest

from support_system.rag.config import RagSettings
from support_system.rag.persian import lexical_terms
from support_system.rag.reranker import NoReranker
from support_system.rag.service import RagService

KNOWLEDGE = Path(__file__).resolve().parents[2] / "knowledge"


class FakeEmbedder:
    """Hashed bag of keyword terms: no network, same text -> same vector."""

    name = "fake-embedder"
    dimension = 256

    def __init__(self) -> None:
        self.calls = 0
        self.texts = 0

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dimension
        for term in lexical_terms(text):
            h = int(hashlib.md5(term.encode()).hexdigest(), 16)
            v[h % self.dimension] += 1.0 if (h >> 8) % 2 else -1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts):
        self.calls += 1
        self.texts += len(texts)
        return [self._vec(t) for t in texts]

    def embed_queries(self, texts):
        return [self._vec(t) for t in texts]


@pytest.fixture
def settings(tmp_path, monkeypatch) -> RagSettings:
    for name in ("APP_ENV", "RAG_VECTOR_STORE", "QDRANT_URL"):
        monkeypatch.delenv(name, raising=False)
    base = RagSettings.from_env()
    return replace(
        base,
        local_path=tmp_path / "qdrant",
        knowledge_dir=KNOWLEDGE,
        manifest=KNOWLEDGE / "manifest.yaml",
        reranker="none",
        query_expansion=False,
        embedding_model="fake-embedder",
    )


@pytest.fixture
def service(settings):
    svc = RagService(settings, embedder=FakeEmbedder(), reranker=NoReranker())
    yield svc
    svc.store.close()
