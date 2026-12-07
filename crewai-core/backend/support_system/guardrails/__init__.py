"""Guardrails of the academy support system (Guardrails AI + CrewAI hooks).

Ten guardrails, mapped to the OWASP Top 10 for LLM Applications (2025) -
see docs/guardrails.md at the root of the repository:

     1  prompt injection          validators.PromptInjection      input guard
     2  indirect injection        validators.IndirectInjection    RAG ingest + retrieval, tool results, web pages
     3  jailbreak                 validators.Jailbreak            input guard
     4  hallucination             validators.Grounded             task guardrail (reask) + output guard
     5  sensitive information     validators.SensitiveInfo        input (redact), tool results (fields), output
     6  harmful content           validators.HarmfulContent       input + output
     7  scope / off-topic         validators.Scope                input guard
     8  excessive agency          agency/ (RSA-2048 signed grants, argument policy, signed audit, signed decisions)
     9  improper output handling  validators.SafeMarkdown         output guard + task guardrail
    10  unbounded consumption     consumption.py (rate limits, quotas, run budget) + agent limits

Typical use (api/runs.py, main.py):

    from support_system import guardrails
    guardrails.install()                      # CrewAI hooks, once per process
    with guardrails.guard_session(run_id, client_id, user_message=msg) as session:
        flow.kickoff(...)                      # the Flow calls screen_input / screen_output
    session.report.to_dict()
"""

from __future__ import annotations

from support_system.guardrails.config import GuardrailSettings, get_settings, reload_settings  # noqa: F401
from support_system.guardrails.consumption import (  # noqa: F401
    BudgetExceeded,
    ConcurrencyLimiter,
    RateLimiter,
    TokenQuota,
    budget_message,
)
from support_system.guardrails.findings import CHECKS, OWASP, Finding, GuardrailReport  # noqa: F401
from support_system.guardrails.session import (  # noqa: F401
    GuardrailSession,
    current_session,
    ensure_session,
    guard_session,
)


def install() -> None:
    """Register the CrewAI hooks (tool grants, run budget). Safe to call many times."""
    from support_system.guardrails.hooks import install as _install

    _install()


def _findings(findings) -> list[dict]:
    return [{"check": f.check, "action": f.action, "severity": f.severity, "owasp": f.owasp} for f in findings]


def screen_input(message: str, conversation: str = ""):
    from support_system import observability
    from support_system.guardrails.guards import screen_input as _screen

    # a "guardrail" observation in Langfuse (no-op without it); text is PII-masked on export
    with observability.observe("guardrails.screen_input", "guardrail", input=message) as obs:
        decision = _screen(message, conversation)
        observability.update(
            obs,
            output={"allowed": decision.allowed, "reason": decision.reason, "redacted": decision.message != message,
                    "findings": _findings(decision.findings)},
            level=None if decision.allowed else "WARNING",
        )
        return decision


def screen_output(answer: str, branch: str):
    from support_system import observability
    from support_system.guardrails.guards import screen_output as _screen

    with observability.observe("guardrails.screen_output", "guardrail", input=answer,
                               metadata={"branch": branch}) as obs:
        decision = _screen(answer, branch)
        observability.update(
            obs,
            output={"blocked": decision.blocked, "changed": decision.text != answer,
                    "findings": _findings(decision.findings)},
            level="WARNING" if decision.blocked else None,
        )
        return decision


def screen_context(text: str, source: str, stage: str = "context", record: bool = True):
    from support_system.guardrails.guards import screen_context as _screen

    return _screen(text, source, stage, record)


def status() -> dict:
    """Public configuration summary (GET /api/guardrails)."""
    from support_system.guardrails.agency.keys import get_keys
    from support_system.guardrails.guards import settings_snapshot

    s = get_settings()
    info = settings_snapshot(s)
    try:
        keys = get_keys()
        info["signing_key"] = {"algorithm": "RSA-2048 / PS256", "kid": keys.kid, "public_key": keys.public_pem(),
                               "can_sign": keys.private_key is not None}
    except Exception as e:  # noqa: BLE001
        info["signing_key"] = {"error": str(e)}
    info["limits"] = {
        "max_input_chars": s.max_input_chars, "rate_per_minute": s.rate_per_minute, "rate_per_day": s.rate_per_day,
        "max_concurrent_runs": s.max_concurrent_runs, "max_concurrent_per_client": s.max_concurrent_per_client,
        "client_daily_tokens": s.client_daily_tokens, "run_max_llm_calls": s.run_max_llm_calls,
        "run_max_tokens": s.run_max_tokens, "run_max_tool_calls": s.run_max_tool_calls, "run_timeout": s.run_timeout,
        "agent_max_iter": s.agent_max_iter, "max_output_chars": s.max_output_chars,
    }
    info["checks"] = CHECKS
    return info
