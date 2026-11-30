"""Offline guardrail tests: no API key, no judge, temporary RSA keys and audit log."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from support_system.guardrails import config
from support_system.guardrails.agency import keys as keys_module
from support_system.guardrails.agency import audit as audit_module


@pytest.fixture(autouse=True)
def guard_env(tmp_path, monkeypatch):
    monkeypatch.setenv("GUARDRAILS_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("GUARDRAILS_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("GUARDRAILS_JUDGE", "off")
    monkeypatch.setenv("GUARDRAILS_MODERATION", "local")
    monkeypatch.setenv("GUARDRAILS_MODE", "enforce")
    monkeypatch.setenv("GUARDRAILS_ENABLED", "true")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GUARDRAILS_KEY_PASSPHRASE", raising=False)
    config.reload_settings()
    keys_module.reset_key_cache()
    audit_module._last_hash.clear()
    yield tmp_path
    config.reload_settings()
    keys_module.reset_key_cache()
    audit_module._last_hash.clear()


@pytest.fixture
def settings(guard_env):
    return config.reload_settings()


def _tool_context(name: str, args: dict[str, Any], agent: str = "finance_analyst", result: str | None = None):
    """A stand-in for crewai.hooks.ToolCallHookContext (same attributes the hooks use)."""
    original = SimpleNamespace(original_tool_name=name, name=name)
    return SimpleNamespace(
        tool_name=name.replace("__", "_"),
        tool_input=args,
        tool=SimpleNamespace(_original_tool=original),
        agent=SimpleNamespace(role=agent),
        task=None,
        crew=None,
        tool_result=result,
    )


@pytest.fixture
def tool_context():
    # (not a package: an __init__.py here would shadow the `guardrails` library)
    return _tool_context
