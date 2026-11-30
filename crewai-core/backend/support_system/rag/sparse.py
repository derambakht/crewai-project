"""Persian BM25 as Qdrant sparse vectors (docs/rag-design.md, section 6-2).

Document vector: index = murmur3(term), value = BM25 term-frequency weight
    tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / avgdl))
Query vector: weight 1 for every distinct term.
IDF is computed by Qdrant itself (SparseVectorParams(modifier=Modifier.IDF)),
so it stays correct when documents are added or removed.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import mmh3

from support_system.rag.persian import lexical_terms, normalize_semantic

K1 = 1.2
B = 0.75
AVG_DOC_TERMS = 90.0  # average keyword terms per chunk (~800 chars of Persian)


@dataclass(frozen=True)
class Sparse:
    indices: list[int]
    values: list[float]
    terms: list[str]

    def __bool__(self) -> bool:
        return bool(self.indices)


def term_index(term: str) -> int:
    return mmh3.hash(term, signed=False)


def _merge(weights: dict[str, float]) -> Sparse:
    # Two terms could hash to the same index; add their weights.
    by_index: dict[int, float] = {}
    for term, weight in weights.items():
        idx = term_index(term)
        by_index[idx] = by_index.get(idx, 0.0) + weight
    indices = sorted(by_index)
    return Sparse(indices, [by_index[i] for i in indices], sorted(weights))


def encode_document(text: str, avgdl: float = AVG_DOC_TERMS) -> Sparse:
    terms = lexical_terms(normalize_semantic(text))
    if not terms:
        return Sparse([], [], [])
    tf = Counter(terms)
    dl = len(terms)
    norm = K1 * (1 - B + B * dl / avgdl)
    return _merge({t: f * (K1 + 1) / (f + norm) for t, f in tf.items()})


def encode_query(text: str) -> Sparse:
    terms = lexical_terms(normalize_semantic(text))
    return _merge({t: 1.0 for t in dict.fromkeys(terms)}) if terms else Sparse([], [], [])
