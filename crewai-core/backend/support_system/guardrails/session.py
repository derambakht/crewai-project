"""Per-request guardrail state, shared by the Flow steps, tool hooks and LLM hooks.

    with guard_session(run_id=run.id, client_id="1.2.3.4", user_message=msg):
        flow.kickoff(...)

CrewAI copies the context into flow-method threads, tool executions and
event handlers, so `current_session()` returns the same object everywhere in
the run (the mutable session is shared, not copied).

The session holds:
    report     every Finding of the run (saved with the answer, shown in the UI)
    budget     RunBudget (LLM calls / tokens / tool calls / time)
    evidence   what the answer may rely on: knowledge-base excerpts, MCP tool
               results, analyst reports, the user's message (hallucination check)
    grants     RSA-signed tool grants that are active right now (excessive agency)
"""

from __future__ import annotations

import contextvars
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from support_system.guardrails.config import get_settings
from support_system.guardrails.consumption import RunBudget
from support_system.guardrails.detectors.grounding import EvidenceIndex, max_citation_in
from support_system.guardrails.findings import Finding, GuardrailReport


@dataclass
class EvidenceItem:
    kind: str     # rag | tool | report | user
    source: str
    text: str


@dataclass
class GuardrailSession:
    run_id: str
    client_id: str = "local"
    user_message: str = ""
    conversation: str = ""
    report: GuardrailReport = field(default_factory=GuardrailReport)
    budget: RunBudget | None = None
    evidence: list[EvidenceItem] = field(default_factory=list)
    kb_contexts: list[str] = field(default_factory=list)
    grants: list[Any] = field(default_factory=list)          # agency.grants.SignedGrant
    grant_usage: dict[str, int] = field(default_factory=dict)  # grant id -> tool calls
    extra: dict[str, Any] = field(default_factory=dict)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        if self.budget is None:
            s = get_settings()
            self.budget = RunBudget(s.run_max_llm_calls, s.run_max_tokens, s.run_max_tool_calls, s.run_timeout)

    # ---------- evidence ----------
    def add_evidence(self, kind: str, source: str, text: str) -> None:
        if not text:
            return
        with self._lock:
            self.evidence.append(EvidenceItem(kind, source, text[:60000]))
            if kind == "rag":
                self.kb_contexts.append(text)

    def evidence_texts(self) -> list[str]:
        with self._lock:
            return [e.text for e in self.evidence] + ([self.user_message] if self.user_message else [])

    def evidence_index(self) -> EvidenceIndex:
        with self._lock:
            contexts = list(self.kb_contexts)
        return EvidenceIndex.build(self.evidence_texts(), max_citation=max_citation_in(contexts))

    def sources_text(self, limit: int = 12000) -> str:
        with self._lock:
            parts = [f"[{e.kind}: {e.source}]\n{e.text}" for e in self.evidence]
        text = "\n\n".join(parts)
        return text[:limit]

    # ---------- findings ----------
    def record(self, finding: Finding) -> Finding:
        return self.report.add(finding)


_current: contextvars.ContextVar[GuardrailSession | None] = contextvars.ContextVar("guardrail_session", default=None)


def current_session() -> GuardrailSession | None:
    return _current.get()


def ensure_session() -> GuardrailSession:
    """The active session, or a new one bound to the current context (CLI, tests)."""
    session = _current.get()
    if session is None:
        session = GuardrailSession(run_id=uuid.uuid4().hex[:12])
        _current.set(session)
    return session


@contextmanager
def guard_session(
    run_id: str | None = None,
    client_id: str = "local",
    user_message: str = "",
    conversation: str = "",
) -> Iterator[GuardrailSession]:
    session = GuardrailSession(
        run_id=run_id or uuid.uuid4().hex[:12],
        client_id=client_id,
        user_message=user_message,
        conversation=conversation,
    )
    token = _current.set(session)
    try:
        yield session
    finally:
        _current.reset(token)
