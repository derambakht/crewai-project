"""Upload flow: submit -> background job -> searchable -> delete (offline embedder)."""

import time
from dataclasses import replace

import pytest

from support_system.rag.reranker import NoReranker
from support_system.rag.service import RagService
from support_system.rag.uploads import UploadError, UploadManager
from tests.rag.conftest import FakeEmbedder
from tests.rag.test_extract import FIXTURES


@pytest.fixture
def manager(settings, tmp_path):
    knowledge = tmp_path / "kb"
    knowledge.mkdir()
    (knowledge / "manifest.yaml").write_text("documents: []\n", encoding="utf-8")
    s = replace(settings, knowledge_dir=knowledge, manifest=knowledge / "manifest.yaml")
    service = RagService(s, embedder=FakeEmbedder(), reranker=NoReranker())
    yield UploadManager(service, max_mb=5)
    service.store.close()


def wait(manager, job, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if manager.job(job.id).status in ("done", "failed"):
            return manager.job(job.id)
        time.sleep(0.1)
    raise TimeoutError(job.status)


def test_upload_index_search_delete(manager):
    data = (FIXTURES / "word_rtl.docx").read_bytes()
    job = manager.submit("آیین‌نامه بازگشت وجه.docx", data, ["policy"], title="آیین‌نامه آزمایشی")
    done = wait(manager, job)
    assert done.status == "done", done.error
    assert done.result["chunks"] > 0 and done.result["extraction"]["kind"] == "docx"

    svc = manager.service
    docs = {d["doc_id"]: d for d in svc.documents()}
    doc_id = job.doc_id
    assert doc_id.startswith("uploads/") and "آیین‌نامه_بازگشت_وجه.docx" in doc_id
    assert docs[doc_id]["uploaded"] and docs[doc_id]["indexed"] and docs[doc_id]["title"] == "آیین‌نامه آزمایشی"

    hits = svc.search("درخواست انصراف ۳۰ روز", domains=["policy"], mode="keyword").results
    assert hits and hits[0].doc_id == doc_id

    preview = svc.preview(doc_id)
    assert preview["report"]["pages"][0]["method"] == "docx"

    # same file again: no second copy, settings updated
    again = manager.submit("copy.docx", data, ["policy", "platform"])
    assert again.doc_id == doc_id
    wait(manager, again)
    assert sorted({d["doc_id"]: d for d in svc.documents()}[doc_id]["domain"]) == ["platform", "policy"]

    manager.delete(doc_id)
    assert not (svc.settings.knowledge_dir / doc_id).exists()
    assert all(d["doc_id"] != doc_id for d in svc.documents())
    assert not svc.search("درخواست انصراف ۳۰ روز", mode="keyword").results


def test_upload_rejections(manager):
    with pytest.raises(UploadError):
        manager.submit("a.pdf", b"not a pdf", ["policy"])
    with pytest.raises(UploadError, match="دامنه"):
        manager.submit("a.pdf", (FIXTURES / "word_justify_both.pdf").read_bytes(), [])
    with pytest.raises(UploadError, match="ابری"):
        manager.submit("a.pdf", (FIXTURES / "word_justify_both.pdf").read_bytes(), ["policy"], ocr="cloud")


def test_handwritten_manifest_documents_cannot_be_deleted(manager, settings):
    manager.service.settings.manifest.write_text(
        "documents:\n  - {path: fixed.md, domain: policy}\n", encoding="utf-8"
    )
    (manager.service.settings.knowledge_dir / "fixed.md").write_text("# سند\n\nمتن", encoding="utf-8")
    with pytest.raises(UploadError):
        manager.delete("fixed.md")


def test_pdf_upload_reports_pages(manager):
    job = manager.submit("word.pdf", (FIXTURES / "word_justify_both.pdf").read_bytes(), ["policy"], ocr="off")
    done = wait(manager, job)
    assert done.status == "done", done.error
    assert done.result["extraction"]["methods"] == {"text": 1}
