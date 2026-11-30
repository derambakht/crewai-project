"""Excessive agency (OWASP LLM06): agents act only with a signed, scoped, short-lived grant.

    Flow step (trusted code)                         Tool hook (verifier)
    ───────────────────────                          ────────────────────
    with tool_grant("FinanceCrew",                   before every tool call:
                    tools=finance tools,               1. canonical tool name (MCP original name)
                    constraints={"studentId": 3},      2. run budget (tool calls)
                    max_calls=6):                      3. a grant that covers the tool
        FinanceCrew().crew().kickoff(...)              4. RSA-PSS signature, exp, run_id, audience
                                                       5. tool risk <= grant risk ("read")
          ▲ RSA private key signs                      6. grant call budget (max_calls)
                                                       7. argument rules (types, ranges, enums)
                                                       8. pinned values (studentId = verified id)
                                                       9. signed audit entry
                                                     after every tool call:
                                                       - sensitive fields masked (salary, national code...)
                                                       - indirect injection in tool data neutralized
                                                       - result kept as evidence (hallucination check)

The LLM never sees or produces a grant: a prompt injection can make an agent
*ask* for another tool or another student's data, but the call is refused
because no valid signature covers it. Blocked calls return
"Tool execution blocked by hook" to the agent, which then answers without them.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterable, Iterator

from support_system.guardrails.agency.audit import audit
from support_system.guardrails.agency.grants import (
    GrantError,
    SignedGrant,
    canonical_json,
    sign_grant,
    sign_record,
    verify_grant,
    verify_record,
)
from support_system.guardrails.agency.keys import get_keys, trusted_public_keys
from support_system.guardrails.agency.policy import risk_allowed, short_name, spec_for, validate_arguments
from support_system.guardrails.config import get_settings
from support_system.guardrails.consumption import BudgetExceeded
from support_system.guardrails.detectors.injection import scan_context, scan_json_strings
from support_system.guardrails.detectors.pii import minimize_tool_result
from support_system.guardrails.events import emit_check
from support_system.guardrails.findings import Finding
from support_system.guardrails.session import current_session, ensure_session
from support_system.mcp_hub import split_tool_name

_installed = False
_install_lock = threading.Lock()


def _public_keys():
    keys = get_keys()
    return trusted_public_keys(get_settings().keys_dir, keys)


# ---------------------------------------------------------------------------
# issuing grants (trusted Flow code only)
# ---------------------------------------------------------------------------
def issue_grant(
    crew: str,
    tools: Iterable[str],
    agent: str | None = None,
    constraints: dict[str, dict[str, Any]] | None = None,
    max_calls: int | None = None,
    risk: str = "read",
    run_id: str | None = None,
) -> SignedGrant:
    session = ensure_session()
    tools = sorted(set(tools))
    claims = {
        "run_id": run_id or session.run_id,
        "crew": crew,
        "agent": agent,
        "tools": tools,
        "constraints": constraints or {},
        "max_calls": max_calls if max_calls is not None else sum(spec_for(t).max_calls for t in tools),
        "risk": risk,
    }
    grant = sign_grant(get_keys(), claims, get_settings().grant_ttl)
    audit("grant_issued", run_id=claims["run_id"], grant=grant.id, crew=crew, agent=agent, tools=tools,
          constraints=constraints or {}, max_calls=claims["max_calls"], risk=risk, exp=grant.claims["exp"])
    emit_check("agency", "grant_issued", True, "allow", [],
               details={"grant": grant.summary(), "token_preview": grant.token[:40] + "…"})
    return grant


@contextmanager
def tool_grant(crew: str, tools: Iterable[str], **kwargs: Any) -> Iterator[SignedGrant]:
    """Grant tools for the duration of a crew run; revoked when the block ends."""
    session = ensure_session()
    grant = issue_grant(crew, tools, **kwargs)
    session.grants.append(grant)
    try:
        yield grant
    finally:
        if grant in session.grants:
            session.grants.remove(grant)
        audit("grant_revoked", run_id=session.run_id, grant=grant.id, calls=session.grant_usage.get(grant.id, 0))


# ---------------------------------------------------------------------------
# tool hooks
# ---------------------------------------------------------------------------
def canonical_tool_name(context: Any) -> str:
    """The tool's real name: MCP original name (e.g. 'hr-system__list_employees_employees_get')."""
    original = getattr(getattr(context, "tool", None), "_original_tool", None)
    for obj in (original, getattr(context, "tool", None)):
        name = getattr(obj, "original_tool_name", None)
        if name:
            return str(name)
    if original is not None and getattr(original, "name", None):
        return str(original.name)
    return str(getattr(context, "tool_name", "") or "")


def _covers(grant_tool: str, tool: str) -> bool:
    g_service, g_short = split_tool_name(grant_tool)
    t_service, t_short = split_tool_name(tool)
    if g_short != t_short:
        return False
    return not (g_service and t_service and g_service != t_service)


def _redacted_args(args: dict[str, Any]) -> dict[str, Any]:
    return {k: (v if isinstance(v, (int, float, bool)) or v is None else str(v)[:80]) for k, v in args.items()}


def _decide(context: Any) -> tuple[bool, str, dict[str, Any]]:
    """(allowed, reason, details) - may modify context.tool_input in place (pinning, coercion)."""
    session = ensure_session()
    tool = canonical_tool_name(context)
    agent = getattr(getattr(context, "agent", None), "role", None)
    details: dict[str, Any] = {"tool": tool, "agent": agent, "args": _redacted_args(dict(context.tool_input or {}))}

    # run budget
    try:
        session.budget.charge_tool_call()
    except BudgetExceeded as e:
        details["budget"] = e.detail
        return False, f"run budget exceeded ({e.reason})", details

    spec = spec_for(tool)
    details["risk"] = spec.risk
    public = _public_keys()
    candidates = [g for g in session.grants if any(_covers(t, tool) for t in g.tools)]
    if not candidates:
        return False, "no grant covers this tool", details

    errors: list[str] = []
    for grant in reversed(candidates):  # most recent first
        try:
            claims = verify_grant(grant.token, public, run_id=session.run_id)
        except GrantError as e:
            errors.append(f"grant {grant.id}: {e}")
            continue
        details["grant"] = claims["jti"]
        if not risk_allowed(spec.risk, claims.get("risk", "read")):
            return False, f"tool risk '{spec.risk}' exceeds the grant ('{claims.get('risk')}')", details
        used = session.grant_usage.get(claims["jti"], 0)
        if used >= int(claims.get("max_calls", 0)):
            return False, f"grant call budget used up ({used}/{claims.get('max_calls')})", details
        session.grant_usage[claims["jti"]] = used + 1

        # argument rules (LLM output used as input of another system)
        args = dict(context.tool_input or {})
        constraints = {**(claims.get("constraints") or {}).get("*", {}), **(claims.get("constraints") or {}).get(short_name(tool), {})}
        pinned: list[str] = []
        for param, rule in constraints.items():
            if "equals" in rule and (param in args or param in spec.params):
                if args.get(param) != rule["equals"]:
                    if param in args:
                        pinned.append(f"{param}: {args.get(param)!r} -> {rule['equals']!r}")
                    args[param] = rule["equals"]
        clean, arg_errors, dropped = validate_arguments(spec, args)
        if arg_errors:
            details["argument_errors"] = arg_errors
            return False, "invalid arguments: " + "; ".join(arg_errors), details
        # modify in place (CrewAI requirement: never replace the dict)
        context.tool_input.clear()
        context.tool_input.update(clean)
        if pinned:
            details["pinned"] = pinned
        if dropped:
            details["dropped_arguments"] = dropped
        details["calls"] = f"{used + 1}/{claims.get('max_calls')}"
        return True, "granted", details
    details["grant_errors"] = errors
    return False, "no valid grant: " + "; ".join(errors), details


def before_tool_call(context: Any) -> bool | None:
    s = get_settings()
    if not s.enabled:
        return None
    t0 = time.perf_counter()
    try:
        allowed, reason, details = _decide(context)
    except Exception as e:  # noqa: BLE001  a broken check must fail closed
        allowed, reason, details = False, f"authorization error: {type(e).__name__}: {e}", {"tool": getattr(context, "tool_name", "?")}
    session = ensure_session()
    monitor = s.tool_policy == "monitor" or s.mode == "monitor"
    findings = []
    if not allowed:
        f = session.record(Finding(
            "unbounded_consumption" if "budget" in reason else "excessive_agency",
            "agency", "high", "log" if monitor else "filter",
            f"tool call {'would be ' if monitor else ''}blocked: {reason}", details=details, validator="academy/tool_grant",
        ))
        findings.append(f.to_dict())
    elif details.get("pinned") or details.get("dropped_arguments"):
        f = session.record(Finding(
            "excessive_agency", "agency", "medium", "fix",
            "tool arguments corrected by the grant: " + ", ".join(details.get("pinned", []) + details.get("dropped_arguments", [])),
            details=details, validator="academy/tool_grant",
        ))
        findings.append(f.to_dict())
    audit("tool_call", run_id=session.run_id, decision="allow" if allowed or monitor else "deny",
          reason=reason, **{k: v for k, v in details.items() if k in ("tool", "agent", "args", "grant", "risk", "pinned", "calls")})
    emit_check("agency", "tool_authorization", allowed, "allow" if allowed else ("log" if monitor else "block"),
               findings, (time.perf_counter() - t0) * 1000, details)
    if allowed or monitor:
        return None
    return False


def after_tool_call(context: Any) -> str | None:
    """Minimize and sanitize what the tool returned before the agent reads it."""
    s = get_settings()
    session = current_session()
    result = getattr(context, "tool_result", None)
    if not s.enabled or not isinstance(result, str) or not result:
        return None
    tool = canonical_tool_name(context)
    t0 = time.perf_counter()
    findings: list[dict] = []
    text, masked = minimize_tool_result(result, s.sensitive_fields)
    if masked and session:
        findings.append(session.record(Finding(
            "sensitive_info", "tool", "medium", "redact",
            f"{len(masked)} sensitive field(s) removed from the {short_name(tool)} result before the model saw it",
            details={"tool": tool, "fields": masked[:20]}, validator="academy/sensitive_fields",
        )).to_dict())
    score, removed, paths, sanitized = _scan_tool_text(text, s)
    if sanitized is not None and session:
        findings.append(session.record(Finding(
            "indirect_injection", "tool", "high" if score >= s.context_quarantine_threshold else "medium", "sanitize",
            f"instructions hidden in {short_name(tool)} data were neutralized",
            score=score, details={"tool": tool, "fields": paths[:20], "removed": [r[:200] for r in removed[:10]]},
            validator="academy/indirect_injection",
        )).to_dict())
        text = sanitized
    if session:
        session.add_evidence("tool", tool, text)
    emit_check("tool", "tool_result", not findings, "redact" if findings else "allow", findings,
               (time.perf_counter() - t0) * 1000, {"tool": tool})
    return text if text != result else None


def _scan_tool_text(text: str, s) -> tuple[float, list[str], list[str], str | None]:  # noqa: ANN001
    """(score, removed sentences, changed fields, sanitized text or None if unchanged)."""
    stripped = text.strip()
    if stripped[:1] in "[{":
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            data = None
        if data is not None:
            clean, score, removed, paths = scan_json_strings(data, s.context_sanitize_threshold, s.context_quarantine_threshold)
            return score, removed, paths, (json.dumps(clean, ensure_ascii=False) if paths else None)
    scan = scan_context(text, s.context_sanitize_threshold, s.context_quarantine_threshold)
    return scan.score, scan.removed, [], (scan.sanitized if scan.changed else None)


def install_tool_hooks() -> None:
    """Register the hooks once per process (they are global in CrewAI)."""
    global _installed
    with _install_lock:
        if _installed:
            return
        from crewai.hooks import register_after_tool_call_hook, register_before_tool_call_hook

        register_before_tool_call_hook(before_tool_call)
        register_after_tool_call_hook(after_tool_call)
        _installed = True


# ---------------------------------------------------------------------------
# human decisions (signed approvals)
# ---------------------------------------------------------------------------
def _decision_record(run_id: str, decision: dict[str, Any], subject: Any) -> dict[str, Any]:
    return {
        "type": "human_review",
        "run_id": run_id,
        "decision": decision.get("decision"),
        "reviewer": decision.get("reviewer"),
        "notes": decision.get("notes", ""),
        "subject_sha256": hashlib.sha256(canonical_json(subject)).hexdigest(),
    }


def sign_decision(run_id: str, decision: dict[str, Any], subject: Any) -> str:
    record = _decision_record(run_id, decision, subject)
    signature = sign_record(get_keys(), record)
    audit("human_decision", run_id=run_id, decision=record["decision"], reviewer=record["reviewer"],
          subject=record["subject_sha256"][:16])
    return signature


def verify_decision(run_id: str, decision: dict[str, Any], subject: Any, signature: str) -> bool:
    return verify_record(_public_keys(), _decision_record(run_id, decision, subject), signature)
