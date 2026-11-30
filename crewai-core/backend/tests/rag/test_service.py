"""Indexing and retrieval on a local Qdrant (offline, deterministic embedder)."""

from dataclasses import replace

import pytest

from support_system.rag.config import RagConfigError, RagSettings
from support_system.rag.service import RagService
from support_system.rag.sparse import encode_document, encode_query, term_index
from tests.rag.conftest import FakeEmbedder


def test_sparse_vectors_are_stable_and_persian_aware():
    a = encode_query("خطای ۵۰۴ در کلاس")
    b = encode_query("خطاي ٥٠٤ در كلاس")
    assert a.indices == b.indices and a.values == b.values
    assert term_index("504") in a.indices
    doc = encode_document("بازگشت وجه بازگشت وجه")
    assert len(doc.indices) == 2 and all(v > 0 for v in doc.values)


def test_ingest_is_idempotent(service):
    # 6 shipped documents + whatever was uploaded from the UI in this workspace
    expected = len(service.manifest())
    assert expected >= 6
    first = service.ingest()
    assert not first["errors"], first["errors"]
    assert len(first["indexed"]) == expected and first["chunks"] > 20
    texts_after_first = service.embedder.texts
    second = service.ingest()
    assert second["indexed"] == [] and len(second["skipped"]) == expected
    assert service.embedder.texts == texts_after_first      # no new embeddings
    assert second["embedding_requests"] == 0
    assert service.store.count() == first["chunks"]


def test_changed_and_removed_documents(service, settings, tmp_path):
    knowledge = tmp_path / "kb"
    (knowledge / "fa").mkdir(parents=True)
    doc = knowledge / "fa" / "a.md"
    doc.write_text("# سند الف\n\nمهلت بازگشت وجه ۷ روز است.", encoding="utf-8")
    (knowledge / "b.md").write_text("# سند ب\n\nمتن دوم.", encoding="utf-8")
    manifest = knowledge / "manifest.yaml"
    manifest.write_text("documents:\n  - {path: fa/a.md, domain: policy}\n  - {path: b.md, domain: platform}\n", encoding="utf-8")
    svc = RagService(replace(settings, knowledge_dir=knowledge, manifest=manifest), store=service.store,
                     embedder=FakeEmbedder(), reranker=service.reranker)
    svc.ingest()
    doc.write_text("# سند الف\n\nمهلت بازگشت وجه ۱۰ روز است.", encoding="utf-8")
    manifest.write_text("documents:\n  - {path: fa/a.md, domain: policy}\n", encoding="utf-8")
    report = svc.ingest()
    assert [d["doc_id"] for d in report["indexed"]] == ["fa/a.md"]
    assert report["removed"] == ["b.md"]
    hits = svc.search("مهلت بازگشت وجه چند روز", mode="keyword").results
    assert hits and "۱۰ روز" in hits[0].text


@pytest.mark.parametrize(
    ("query", "expected_doc"),
    [
        ("بازگشت وجه تا ۷ روز", "fa/refund_policy.md"),
        ("بازگشت وجه تا ٧ روز", "fa/refund_policy.md"),           # Arabic-Indic digit
        ("بازگشت وجه تا 7 روز", "fa/refund_policy.md"),           # ASCII digit
        ("كارمزد درگاه بانكي", "fa/refund_policy.md"),             # Arabic kaf / yeh
        ("نمره قبولي آزمون نهايي", "fa/exam_certificate_rules.pdf"),
        ("خطای ۵۰۴ هنگام ارسال تکلیف", "fa/technical_faq.md"),
        ("ERR_CONNECTION_TIMED_OUT", "fa/technical_faq.md"),
        ("Video buffering", "network_troubleshooting_guide.pdf"),
    ],
)
def test_keyword_search_handles_persian_variants(service, query, expected_doc):
    service.ingest()
    results = service.search(query, mode="keyword", top_k=3).results
    assert results, query
    assert expected_doc in [r.doc_id for r in results], [r.doc_id for r in results]


def test_zwnj_variants_find_the_same_chunk(service):
    service.ingest()
    top = {
        service.search(q, mode="keyword", top_k=1).results[0].id
        for q in ("دوره‌های قسطی", "دوره های قسطی", "دورههای قسطی")
    }
    assert len(top) == 1


def test_domain_filter(service):
    service.ingest()
    results = service.search("بازگشت وجه", domains=["network"], top_k=10).results
    assert results and all("network" in r.domain for r in results)


def test_hybrid_reports_branch_ranks(service):
    service.ingest()
    response = service.search("کارمزد درگاه بانکی", mode="hybrid", top_k=3)
    top = response.results[0]
    assert top.semantic_rank is not None and top.keyword_rank is not None and top.fused_rank == 1
    assert response.diagnostics["branches"] == {"semantic": 1, "keyword": 1}
    assert "کارمزد" in response.diagnostics["keyword_terms"]


def test_rerank_reorders_and_thresholds(service):
    class ReverseReranker:
        name = "reverse"

        def score(self, query, passages):
            n = len(passages)
            return [0.001 if i == 0 else (i + 1) / n for i in range(n)]

    service.reranker = ReverseReranker()
    service.ingest()
    plain = service.search("بازگشت وجه", rerank=False, top_k=5).results
    ranked = service.search("بازگشت وجه", rerank=True, top_k=5).results
    assert plain[0].id not in [r.id for r in ranked]        # score 0.001 < min_score 0.02
    assert len(ranked) <= service.settings.rerank_top_n
    assert all(r.rerank_score >= service.settings.min_score for r in ranked)
    assert ranked == sorted(ranked, key=lambda r: r.rerank_score, reverse=True)


def test_rerank_failure_falls_back_to_fused_order(service):
    class Broken:
        name = "broken"

        def score(self, query, passages):
            raise RuntimeError("model missing")

    service.reranker = Broken()
    service.ingest()
    response = service.search("بازگشت وجه", top_k=3)
    assert response.results and response.diagnostics["rerank_error"] == "model missing"


def test_production_requires_qdrant_url(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("RAG_VECTOR_STORE", raising=False)
    with pytest.raises(RagConfigError, match="QDRANT_URL"):
        RagSettings.from_env()
    monkeypatch.setenv("QDRANT_URL", "http://qdrant:6333")
    monkeypatch.setenv("RAG_VECTOR_STORE", "local")
    with pytest.raises(RagConfigError, match="production"):
        RagSettings.from_env()


def test_development_defaults_to_local(monkeypatch):
    for name in ("APP_ENV", "RAG_VECTOR_STORE", "QDRANT_URL"):
        monkeypatch.delenv(name, raising=False)
    s = RagSettings.from_env()
    assert s.store == "local" and s.local_path.name == "qdrant" and not s.production
