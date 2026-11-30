"""Production path against a real Qdrant server.

    QDRANT_TEST_URL=http://localhost:6333 [QDRANT_TEST_API_KEY=...] pytest tests/rag/test_qdrant_server.py

Skipped when QDRANT_TEST_URL is not set. Uses its own collection and deletes it.
"""

import os
import uuid
from dataclasses import replace

import pytest

from support_system.rag.reranker import NoReranker
from support_system.rag.service import RagService
from support_system.rag.store import QdrantStore
from tests.rag.conftest import FakeEmbedder

URL = os.getenv("QDRANT_TEST_URL")
pytestmark = [
    pytest.mark.qdrant_server,
    pytest.mark.skipif(not URL, reason="set QDRANT_TEST_URL to test against a Qdrant server"),
]


@pytest.fixture
def server_service(settings):
    s = replace(
        settings,
        app_env="production",
        store="qdrant",
        qdrant_url=URL,
        qdrant_api_key=os.getenv("QDRANT_TEST_API_KEY", ""),
        collection_prefix=f"test_{uuid.uuid4().hex[:8]}",
    )
    store = QdrantStore(s)
    svc = RagService(s, store=store, embedder=FakeEmbedder(), reranker=NoReranker())
    yield svc
    store.drop_collection()
    store.close()


def test_server_ingest_search_and_idempotency(server_service):
    svc = server_service
    assert svc.store.backend == "qdrant-server"
    first = svc.ingest()
    assert not first["errors"] and first["chunks"] > 20
    assert svc.ingest()["embedding_requests"] == 0
    results = svc.search("كارمزد بانكي بازگشت وجه", domains=["policy"], top_k=3).results
    assert results and results[0].doc_id == "fa/refund_policy.md"
    assert all("policy" in r.domain for r in results)
