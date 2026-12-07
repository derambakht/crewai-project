"""Offline tests of the LangSmith integration (support_system/observability.py).

No LangSmith server is needed: the translated spans go to an in-memory exporter in place of the
OTLP exporter, so what is checked is exactly what would be sent to {LANGSMITH_ENDPOINT}/otel/v1/traces.
"""

from __future__ import annotations

import uuid

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from support_system import observability
from support_system.guardrails import config

_ENV = ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_ENABLED", "LANGFUSE_BASE_URL", "LANGFUSE_HOST",
        "LANGFUSE_SAMPLE_RATE", "LANGFUSE_MASK_PII", "OPENAI_API_KEY",
        "LANGSMITH_API_KEY", "LANGSMITH_ENABLED", "LANGSMITH_MASK_PII", "LANGSMITH_PROJECT", "LANGSMITH_ENDPOINT")


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GUARDRAILS_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("GUARDRAILS_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("GUARDRAILS_JUDGE", "off")
    monkeypatch.setenv("GUARDRAILS_MODERATION", "local")
    monkeypatch.setenv("GUARDRAILS_ENABLED", "true")
    monkeypatch.setenv("GUARDRAILS_MODE", "enforce")
    config.reload_settings()
    observability._reset()
    yield
    observability._reset()
    config.reload_settings()


def _langsmith_on(monkeypatch) -> InMemorySpanExporter:
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_pt_test_0000000000000000")
    exp = InMemorySpanExporter()
    observability.setup(instrument=False, langsmith_exporter=exp)
    assert observability.tracing_on()
    return exp


def _langfuse_on(monkeypatch) -> InMemorySpanExporter:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", f"pk-lf-test-{uuid.uuid4().hex[:8]}")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:9")
    return InMemorySpanExporter()


def _spans(exp: InMemorySpanExporter) -> dict[str, dict]:
    observability.flush()
    return {s.name: {"attrs": dict(s.attributes), "span": s} for s in exp.get_finished_spans()}


# ---------------------------------------------------------------- configuration
def test_off_without_key_and_enabled_false(monkeypatch):
    assert observability.langsmith_enabled() is False
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_pt_x")
    assert observability.langsmith_enabled() is True
    monkeypatch.setenv("LANGSMITH_ENABLED", "false")
    assert observability.langsmith_enabled() is False
    assert observability.langsmith_status()["enabled"] is False


def test_defaults(monkeypatch):
    assert observability.langsmith_endpoint() == "https://api.smith.langchain.com"
    assert observability.langsmith_project() == "crewai-support"
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "https://eu.api.smith.langchain.com/")
    assert observability.langsmith_endpoint() == "https://eu.api.smith.langchain.com"


def test_api_key_is_a_masked_secret(monkeypatch):
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_pt_SECRETVALUE1234567890abcdef")
    config.reload_settings()
    assert "SECRETVALUE1234567890" not in observability.mask_text("key lsv2_pt_SECRETVALUE1234567890abcdef")
    status = observability.langsmith_status()
    assert "SECRETVALUE" not in str(status)


# ---------------------------------------------------------------- attribute translation
def test_langfuse_attributes_are_translated():
    out = observability.langsmith_attributes({
        "langfuse.observation.type": "retriever",
        "langfuse.observation.input": "ورود به حساب",
        "langfuse.observation.output": '{"excerpts": 3}',
        "langfuse.observation.metadata.source": '"api"',
        "langfuse.observation.metadata.count": "3",
        "langfuse.observation.level": "WARNING",
        "langfuse.environment": "development",
        "langfuse.trace.tags": ("api", "development"),
        "session.id": "conv7",
        "user.id": "client-abc",
        "langfuse.internal.as_root": True,
    }, mask=False)
    assert out["input.value"] == "ورود به حساب"
    assert out["output.value"] == '{"excerpts": 3}'
    assert out["langsmith.span.kind"] == "retriever"
    assert out["langsmith.metadata.source"] == "api" and out["langsmith.metadata.count"] == 3
    assert out["langsmith.metadata.level"] == "WARNING"
    assert out["langsmith.metadata.environment"] == "development"
    assert out["langsmith.metadata.session_id"] == "conv7"
    assert out["langsmith.metadata.user_id"] == "client-abc"
    assert out["langsmith.span.tags"] == "api, development"
    assert not any(k.startswith("langfuse.") for k in out)


def test_openinference_spans_keep_their_attributes():
    attrs = {"openinference.span.kind": "LLM", "input.value": "hi", "llm.model_name": "gpt-4o-mini",
             "langfuse.observation.type": "span"}
    out = observability.langsmith_attributes(attrs, mask=False)
    assert out["input.value"] == "hi" and out["llm.model_name"] == "gpt-4o-mini"
    assert "langsmith.span.kind" not in out  # LangSmith reads openinference.span.kind itself


# ---------------------------------------------------------------- LangSmith alone
def test_langsmith_only_trace_tree_and_masking(monkeypatch):
    from support_system import guardrails

    exp = _langsmith_on(monkeypatch)
    assert observability.setup() is None  # no Langfuse client
    message = "سلام، کد ملی من 0012345679 است و نمی‌توانم وارد حساب کاربری‌ام شوم"
    with guardrails.guard_session(client_id="10.0.0.7", user_message=message):
        with observability.trace_run(message, run_id="run42", session_id="conv7", client_id="10.0.0.7") as trace:
            assert trace.active and len(trace.trace_id) == 32
            guardrails.screen_input(message)
            with observability.observe("rag.retrieve", "retriever", input="ورود 09121234567") as obs:
                observability.update(obs, output="excerpt")
            trace.finish("پاسخ", "technical/account", "technical", None)

    spans = _spans(exp)
    root, guard, rag = spans["support-chat"], spans["guardrails.screen_input"], spans["rag.retrieve"]
    assert root["span"].parent is None
    assert guard["span"].parent.span_id == root["span"].context.span_id
    assert rag["span"].parent.span_id == root["span"].context.span_id

    attrs = root["attrs"]
    assert attrs["langsmith.span.kind"] == "chain"
    assert attrs["output.value"] == "پاسخ"
    assert attrs["langsmith.metadata.session_id"] == "conv7"
    assert attrs["langsmith.metadata.user_id"] == observability.client_hash("10.0.0.7")
    assert attrs["langsmith.metadata.handled_by"] == "technical/account"
    assert attrs["langsmith.metadata.guardrails_blocked"] == 0
    assert attrs["langsmith.metadata.environment"] == observability.environment()
    assert rag["attrs"]["langsmith.span.kind"] == "retriever"

    exported = str([s["attrs"] for s in spans.values()])
    assert "0012345679" not in exported and "09121234567" not in exported and "10.0.0.7" not in exported
    assert attrs["langsmith.metadata.pii_masked"] is True


def test_langsmith_only_error(monkeypatch):
    exp = _langsmith_on(monkeypatch)
    with pytest.raises(RuntimeError):
        with observability.trace_run("x", run_id="r3"):
            raise RuntimeError("boom")
    root = _spans(exp)["support-chat"]
    assert root["attrs"]["langsmith.metadata.level"] == "ERROR"
    assert root["span"].status.is_ok is False


# ---------------------------------------------------------------- both at once
def test_langfuse_and_langsmith_receive_the_same_run(monkeypatch):
    lf_exp = _langfuse_on(monkeypatch)
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_pt_test_0000000000000000")
    ls_exp = InMemorySpanExporter()
    assert observability.setup(span_exporter=lf_exp, instrument=False, langsmith_exporter=ls_exp) is not None

    with observability.trace_run("موبایل من 09121234567", run_id="r9", session_id="conv9") as trace:
        with observability.observe("rag.retrieve", "retriever", input="q") as obs:
            observability.update(obs, output="excerpt")
        trace.finish("پاسخ", "technical/network", "technical", None)

    lf, ls = _spans(lf_exp), _spans(ls_exp)
    assert {"support-chat", "rag.retrieve"} <= set(lf) and {"support-chat", "rag.retrieve"} <= set(ls)
    assert lf["support-chat"]["attrs"]["langfuse.observation.type"] == "agent"  # Langfuse export unchanged

    root = ls["support-chat"]["attrs"]
    assert root["langsmith.span.kind"] == "chain"
    assert root["output.value"] == "پاسخ"
    assert "09121234567" not in root["input.value"]
    assert root["langsmith.metadata.session_id"] == "conv9"
    assert root["langsmith.metadata.run_id"] == "r9"
    assert root["langsmith.metadata.handled_by"] == "technical/network"
    assert root["langsmith.metadata.category"] == "technical"
    assert ls["rag.retrieve"]["attrs"]["langsmith.span.kind"] == "retriever"
    assert not any(k.startswith("langfuse.") for s in ls.values() for k in s["attrs"])
