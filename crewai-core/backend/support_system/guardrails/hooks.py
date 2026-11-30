"""Global CrewAI hooks of the guardrails (registered once per process).

    before_tool_call   agency/authorizer.py   signed grants, argument policy, tool budget
    after_tool_call    agency/authorizer.py   sensitive fields, indirect injection, evidence
    before_llm_call    here                   run budget: the call is refused before it is paid
    LLMCallCompleted   here (event bus)       real token usage of the run
"""

from __future__ import annotations

import threading
from typing import Any

from support_system.guardrails.agency.authorizer import install_tool_hooks
from support_system.guardrails.config import get_settings
from support_system.guardrails.consumption import BudgetExceeded
from support_system.guardrails.events import emit_check
from support_system.guardrails.findings import Finding
from support_system.guardrails.session import current_session

_lock = threading.Lock()
_installed = False


def before_llm_call(context: Any) -> bool | None:
    s = get_settings()
    session = current_session()
    if not s.enabled or session is None:
        return None
    try:
        session.budget.charge_llm_call(getattr(context, "messages", None) or [], purpose="agent")
    except BudgetExceeded as e:
        if not session.report.by_check("unbounded_consumption") or not any(
            f.details.get("budget_reason") == e.reason for f in session.report.by_check("unbounded_consumption")
        ):
            finding = session.record(Finding(
                "unbounded_consumption", "consumption", "high", "log" if s.mode == "monitor" else "block",
                f"run budget exceeded: {e.reason}", details={"budget_reason": e.reason, **e.detail},
                validator="academy/run_budget",
            ))
            emit_check("consumption", "run_budget", False, finding.action, [finding.to_dict()], details=e.detail)
        if s.mode == "monitor":
            return None
        return False
    return None


def _usage_tokens(usage: Any) -> int:
    if usage is None:
        return 0
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        if total is None:
            total = (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0)
        return int(total or 0)
    return int(getattr(usage, "total_tokens", 0) or 0)


def _on_llm_completed(source: Any, event: Any) -> None:  # noqa: ARG001
    session = current_session()
    if session is not None:
        session.budget.add_usage(_usage_tokens(getattr(event, "usage", None)))


def install() -> None:
    global _installed
    with _lock:
        if _installed:
            return
        from crewai.events import crewai_event_bus
        from crewai.events.types.llm_events import LLMCallCompletedEvent
        from crewai.hooks import register_before_llm_call_hook

        install_tool_hooks()
        register_before_llm_call_hook(before_llm_call)
        crewai_event_bus.on(LLMCallCompletedEvent)(_on_llm_completed)
        _installed = True
