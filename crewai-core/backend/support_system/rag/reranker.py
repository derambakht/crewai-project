"""Rerankers (docs/rag-design.md, section 9-2).

    RAG_RERANKER=cross_encoder  local ONNX cross-encoder (default
                                BAAI/bge-reranker-v2-m3-int8, multilingual, Apache-2.0)
    RAG_RERANKER=llm            the chat model scores every passage
    RAG_RERANKER=none           keep the fused order (tests / comparisons)

All return relevance scores in [0, 1] (higher is better).
"""

from __future__ import annotations

import logging
import math
import threading
from typing import Protocol

from support_system.rag.config import RagSettings
from support_system.rag.embeddings import MODELS_DIR
from support_system.rag.llm import chat_json

log = logging.getLogger(__name__)


class Reranker(Protocol):
    name: str

    def score(self, query: str, passages: list[str]) -> list[float]: ...


class NoReranker:
    name = "none"

    def score(self, query: str, passages: list[str]) -> list[float]:
        # Keep the incoming order: a decreasing pseudo score.
        n = len(passages)
        return [1.0 - i / max(n, 1) for i in range(n)]


class CrossEncoderReranker:
    def __init__(self, model: str, threads: int | None = None, cuda: bool = False):
        self.name = model
        self.threads = threads
        self.cuda = cuda
        self._model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                from fastembed.rerank.cross_encoder import TextCrossEncoder

                log.info("Loading reranker %s (first run downloads it to %s)", self.name, MODELS_DIR)
                self._model = TextCrossEncoder(
                    model_name=self.name, cache_dir=str(MODELS_DIR), threads=self.threads, cuda=self.cuda
                )

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        self.load()
        logits = list(self._model.rerank(query, passages, batch_size=16))  # type: ignore[union-attr]
        return [1.0 / (1.0 + math.exp(-x)) for x in logits]


_LLM_PROMPT = """You rank passages for a search system of an online academy.
Query (may be Persian or English):
{query}

Passages:
{passages}

Rate how well each passage helps to answer the query, from 0 (irrelevant) to 10
(directly answers it). Answer with JSON only: {{"scores": [<one number per passage, in order>]}}"""


class LLMReranker:
    def __init__(self, model: str):
        self.name = f"llm:{model}"
        self._model = model

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        numbered = "\n\n".join(f"[{i + 1}] {p[:1200]}" for i, p in enumerate(passages))
        scores = chat_json(self._model, _LLM_PROMPT.format(query=query, passages=numbered)).get("scores", [])
        if len(scores) != len(passages):
            raise ValueError(f"LLM reranker returned {len(scores)} scores for {len(passages)} passages")
        return [max(0.0, min(1.0, float(s) / 10.0)) for s in scores]


def create_reranker(settings: RagSettings) -> Reranker:
    if settings.reranker == "cross_encoder":
        return CrossEncoderReranker(settings.rerank_model, settings.rerank_threads, settings.rerank_cuda)
    if settings.reranker == "llm":
        return LLMReranker(settings.llm_model)
    return NoReranker()
