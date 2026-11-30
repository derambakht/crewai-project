"""API surface of the guardrails (read-only endpoints and the 429 path; nothing is written)."""

from __future__ import annotations

import pytest


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RAG_ENABLED", "false")
    from fastapi.testclient import TestClient

    from api import app as app_module

    return app_module, TestClient(app_module.app)


def test_status_exposes_settings_and_public_key_only(client):
    _, c = client
    data = c.get("/api/guardrails").json()
    assert data["enabled"] is True and data["mode"] == "enforce"
    key = data["signing_key"]
    assert key["algorithm"] == "RSA-2048 / PS256" and key["public_key"].startswith("-----BEGIN PUBLIC KEY-----")
    assert "PRIVATE" not in str(data)
    assert set(data["checks"]) >= {"prompt_injection", "indirect_injection", "jailbreak", "hallucination",
                                   "sensitive_info", "harmful_content", "scope", "excessive_agency",
                                   "output_handling", "unbounded_consumption"}
    assert c.get("/api/health").json()["guardrails"]["enabled"] is True


def test_chat_refused_with_429_and_retry_after(client, monkeypatch):
    app_module, c = client
    from support_system.guardrails.consumption import LimitDecision

    monkeypatch.setattr(app_module.runs, "admit", lambda cid: LimitDecision(False, "rate_per_minute", 42, 10))
    r = c.post("/api/chat", json={"message": "سلام"})
    assert r.status_code == 429
    assert r.headers["retry-after"] == "42"
    assert r.json()["detail"]["reason"] == "rate_per_minute" and "دقیقه" in r.json()["detail"]["message"]


def test_audit_verify_endpoint_is_local_only(client):
    _, c = client
    r = c.get("/api/guardrails/audit/verify")   # TestClient host is "testclient", not localhost
    assert r.status_code == 403
