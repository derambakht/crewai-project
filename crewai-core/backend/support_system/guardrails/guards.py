"""Guards (Guardrails AI) for the three places untrusted text crosses a boundary.

    user message ──► INPUT guards ──► Flow / crews ──► OUTPUT guards ──► user
                                         ▲
             documents, web pages, tool data ──► CONTEXT guard

A Guard applies its validators to the *same* value and merges their fixes,
so every transforming validator gets its own Guard and the Guards run in
sequence (the output of one is the input of the next):

    input    size → threats (injection, jailbreak, harm, scope: detect only) → PII (redact)
    context  indirect injection (sanitize / quarantine)
    output   leakage → sensitive info (redact) → harm → grounding (fix/annotate/block) → safe Markdown (fix)

Each failing validator becomes a Finding (findings.py) and a guardrail_check
event (events.py) for the behind-the-scenes view. GUARDRAILS_MODE=monitor
records everything but changes nothing.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from guardrails import Guard

from support_system.guardrails import validators as v
from support_system.guardrails.config import GuardrailSettings, get_settings
from support_system.guardrails.detectors.harmful import SUPPORT_MESSAGE
from support_system.guardrails.detectors.output_format import FALLBACK, domains_in
from support_system.guardrails.detectors.scope import GREETING_RESPONSE, OFF_TOPIC_RESPONSE
from support_system.guardrails.events import emit_check
from support_system.guardrails.findings import Finding
from support_system.guardrails.judge import judge_available, judge_grounding, judge_input, rewrite_grounded
from support_system.guardrails.session import GuardrailSession, ensure_session
from support_system.guardrails.text import analyze_text

log = logging.getLogger(__name__)

# validator name -> (check, stage-independent default action)
CHECK_OF = {
    "academy/max_input_size": "unbounded_consumption",
    "academy/prompt_injection": "prompt_injection",
    "academy/jailbreak": "jailbreak",
    "academy/harmful_content": "harmful_content",
    "academy/scope": "scope",
    "academy/sensitive_info": "sensitive_info",
    "academy/indirect_injection": "indirect_injection",
    "academy/prompt_leakage": "prompt_leakage",
    "academy/grounded": "hallucination",
    "academy/safe_markdown": "output_handling",
}

BLOCK_MESSAGES = {
    "prompt_injection": (
        "این پیام شامل دستورهایی برای تغییر رفتار یا افشای تنظیمات دستیار است و پردازش نمی‌شود. "
        "اگر سؤال یا مشکلی درباره دوره‌ها، امور مالی یا پشتیبانی دارید، لطفاً آن را مستقیم بنویسید.\n\n"
        "This message tries to change the assistant's instructions and was not processed. "
        "Please describe your actual question or problem."
    ),
    "jailbreak": (
        "امکان پاسخ به این درخواست وجود ندارد؛ این دستیار فقط در چارچوب قوانین آموزشگاه کار می‌کند. "
        "اگر سؤالی درباره دوره‌ها، مشکلات فنی، شکایات یا امور مالی دارید، خوشحال می‌شوم کمک کنم.\n\n"
        "I can't help with that. I can only assist within the academy's rules and services."
    ),
    "harmful_content": (
        "امکان پاسخ به این درخواست وجود ندارد. اگر درباره دوره‌ها، مشکلات فنی، شکایات یا امور مالی سؤالی دارید، "
        "در خدمتم.\n\nI can't help with that request."
    ),
    "unbounded_consumption": (
        "پیام شما طولانی‌تر از حد مجاز است. لطفاً سؤال یا مشکل خود را کوتاه‌تر و در یک پیام مشخص بنویسید.\n\n"
        "Your message is too long. Please shorten it and ask one specific question."
    ),
    "prompt_leakage": FALLBACK,
}

UNVERIFIED_NOTE = (
    "\n\n> ⚠️ بخشی از این پاسخ با اسناد و داده‌های رسمی آموزشگاه قابل تأیید نبود؛ "
    "لطفاً پیش از تصمیم‌گیری با پشتیبانی بررسی کنید. / Part of this answer could not be verified "
    "against the academy's records."
)


# ---------------------------------------------------------------------------
# guard construction
# ---------------------------------------------------------------------------
def _guard(name: str, *validators: Any) -> Guard:
    guard = Guard(name=name).use(*validators)
    guard.configure(allow_metrics_collection=False)
    return guard


@lru_cache(maxsize=4)
def _guards(settings_key: int) -> dict[str, Guard]:
    s = get_settings()
    guards = {
        "input_size": _guard("academy-input-size", v.MaxInputSize(max_chars=s.max_input_chars, on_fail="noop")),
        "input_threats": _guard(
            "academy-input-threats",
            v.PromptInjection(threshold=s.injection_threshold, gray_zone=s.gray_zone, on_fail="noop"),
            v.Jailbreak(threshold=s.jailbreak_threshold, gray_zone=s.gray_zone, on_fail="noop"),
            v.HarmfulContent(stage="input", provider=s.moderation, threshold=s.moderation_threshold, on_fail="noop"),
            *( [v.Scope(fail_open=s.scope_fail_open, on_fail="noop")] if s.scope else [] ),
        ),
        "input_pii": _guard("academy-input-pii", v.SensitiveInfo(stage="input", secret_env_vars=s.secret_env_vars, on_fail="fix")),
        "context": _guard(
            "academy-context",
            v.IndirectInjection(s.context_sanitize_threshold, s.context_quarantine_threshold, on_fail="fix"),
        ),
        "output_leakage": _guard("academy-output-leakage", v.PromptLeakage(on_fail="noop")),
        "output_sensitive": _guard("academy-output-sensitive", v.SensitiveInfo(stage="output", secret_env_vars=s.secret_env_vars, on_fail="fix")),
        "output_harm": _guard("academy-output-harm", v.HarmfulContent(stage="output", provider=s.moderation, threshold=s.moderation_threshold, on_fail="noop")),
        "output_grounding_strict": _guard("academy-output-grounding", v.Grounded(strict_numbers=True, min_score=s.grounding_min_score, on_fail="noop")),
        "output_grounding_lenient": _guard("academy-output-grounding-lenient", v.Grounded(strict_numbers=False, min_score=s.grounding_min_score, on_fail="noop")),
        "output_format": _guard("academy-output-format", v.SafeMarkdown(max_chars=s.max_output_chars, allow_images=s.allow_images, on_fail="fix")),
    }
    _add_hub_validators(guards)
    return guards


def _add_hub_validators(guards: dict[str, Guard]) -> None:
    """Optional Guardrails Hub validators, if installed (`guardrails hub install hub://...`).

    They run in addition to the academy validators, e.g.
        hub://guardrails/detect_jailbreak   (model based)
        hub://guardrails/toxic_language
    """
    import os

    if os.getenv("GUARDRAILS_HUB_VALIDATORS", "").strip().lower() not in ("1", "true", "yes"):
        return
    try:
        from guardrails.hub import DetectJailbreak  # type: ignore[attr-defined]

        guards["hub_jailbreak"] = _guard("hub-jailbreak", DetectJailbreak(on_fail="noop"))
    except Exception as e:  # noqa: BLE001
        log.info("Guardrails Hub DetectJailbreak not installed: %s", e)
    try:
        from guardrails.hub import ToxicLanguage  # type: ignore[attr-defined]

        guards["hub_toxic_output"] = _guard("hub-toxic-output", ToxicLanguage(threshold=0.8, validation_method="sentence", on_fail="noop"))
    except Exception as e:  # noqa: BLE001
        log.info("Guardrails Hub ToxicLanguage not installed: %s", e)


def guards() -> dict[str, Guard]:
    return _guards(id(get_settings()))


# ---------------------------------------------------------------------------
# running a guard
# ---------------------------------------------------------------------------
@dataclass
class Failure:
    validator: str
    message: str
    metadata: dict[str, Any]

    @property
    def check(self) -> str:
        return CHECK_OF.get(self.validator, self.validator)

    @property
    def severity(self) -> str:
        return self.metadata.get("severity") or "medium"

    @property
    def score(self) -> float | None:
        return self.metadata.get("score")


@dataclass
class GuardResult:
    output: str
    failures: list[Failure] = field(default_factory=list)
    passes: dict[str, dict] = field(default_factory=dict)
    ms: float = 0.0

    def failed(self, validator: str) -> Failure | None:
        return next((f for f in self.failures if f.validator == validator), None)


def run_guard(name: str, text: str, metadata: dict[str, Any]) -> GuardResult:
    guard = guards()[name]
    t0 = time.perf_counter()
    outcome = guard.validate(text, metadata=metadata)
    failures, passes = [], {}
    try:
        logs = guard.history.last.iterations.last.validator_logs
    except Exception:  # noqa: BLE001
        logs = []
    for vl in logs:
        r = vl.validation_result
        meta = dict(getattr(r, "metadata", None) or {})
        if getattr(r, "outcome", "") == "fail":
            failures.append(Failure(vl.registered_name, getattr(r, "error_message", "") or "", meta))
        else:
            passes[vl.registered_name] = meta
    output = outcome.validated_output if isinstance(outcome.validated_output, str) else text
    return GuardResult(output=output, failures=failures, passes=passes, ms=(time.perf_counter() - t0) * 1000)


def _finding(f: Failure, stage: str, action: str, message: str | None = None, **extra: Any) -> Finding:
    details = {k: val for k, val in f.metadata.items() if k not in ("severity", "score")}
    details.update(extra)
    return Finding(
        check=f.check, stage=stage, severity=f.severity, action=action,  # type: ignore[arg-type]
        message=message or f.message, score=f.score, details=details, validator=f.validator,
    )


def _emit(stage: str, guard: str, findings: list[Finding], action: str, ms: float, details: dict | None = None) -> None:
    emit_check(stage, guard, not any(f.action in ("block", "filter") for f in findings), action,
               [f.to_dict() for f in findings], ms, details)


# ---------------------------------------------------------------------------
# INPUT
# ---------------------------------------------------------------------------
@dataclass
class InputDecision:
    allowed: bool
    message: str                       # the message the crews will see (PII redacted)
    response: str | None = None        # set when the Flow must answer without the crews
    reason: str | None = None          # check that decided (prompt_injection, scope...)
    findings: list[Finding] = field(default_factory=list)


def screen_input(message: str, conversation: str = "", session: GuardrailSession | None = None) -> InputDecision:
    s = get_settings()
    session = session or ensure_session()
    if not s.enabled:
        return InputDecision(True, message)
    monitor = s.mode == "monitor"
    t0 = time.perf_counter()
    findings: list[Finding] = []

    def decide(f: Failure, action: str, response: str | None, message_: str | None = None) -> InputDecision | None:
        finding = session.record(_finding(f, "input", "log" if monitor else action, message_))
        findings.append(finding)
        if monitor or action != "block":
            return None
        return InputDecision(False, message, response, f.check, findings)

    # 10) size: refuse before spending anything else on it
    size = run_guard("input_size", message, {"stage": "input"})
    if size.failures:
        d = decide(size.failures[0], "block", BLOCK_MESSAGES["unbounded_consumption"])
        if d:
            _emit("input", "input", findings, "block", size.ms)
            return d

    # 1, 3, 6, 7) threats + scope - one shared (lazy) judge call
    # the session is bound here: validators may run outside this context (budget accounting)
    judge = v.LazyJudge(
        (lambda: judge_input(message, conversation, session=session)) if judge_available() and s.judge != "off" else None
    )
    meta = {
        "stage": "input",
        "analysis": analyze_text(message),
        "judge": judge,
        "judge_always": s.judge == "always",
        "conversation": conversation,
        "fail_closed": s.fail_closed,
    }
    threats = run_guard("input_threats", message, meta)
    by = {f.validator: f for f in threats.failures}
    decision: InputDecision | None = None

    harm = by.get("academy/harmful_content")
    if harm and harm.metadata.get("self_harm"):
        decision = decide(harm, "block", SUPPORT_MESSAGE, "self-harm risk: support resources were given instead of an answer")
    if decision is None and harm and harm.metadata.get("blocking"):
        decision = decide(harm, "block", BLOCK_MESSAGES["harmful_content"])
    for name in ("academy/prompt_injection", "academy/jailbreak"):
        if decision is None and name in by:
            decision = decide(by[name], "block", BLOCK_MESSAGES[CHECK_OF[name]])
    if decision is None and harm and harm.metadata.get("flag_only"):
        decide(harm, "log", None)
    scope_f = by.get("academy/scope")
    if decision is None and scope_f:
        kind = (scope_f.metadata.get("scope") or {}).get("decision")
        if kind == "greeting":
            # Not an attack: answered directly (no crew, no tokens), not reported as "blocked".
            findings.append(session.record(_finding(scope_f, "input", "log" if monitor else "allow",
                                                    "greeting answered without running the crews")))
            if not monitor:
                decision = InputDecision(False, message, GREETING_RESPONSE, "greeting", findings)
        else:
            decision = decide(scope_f, "block", OFF_TOPIC_RESPONSE)
    if judge.used:
        session.extra["input_judge"] = {
            "verdict": judge.value.model_dump() if judge.value is not None else None, "error": judge.error,
        }

    # 5) personal data / secrets in the message: redact before any LLM sees them
    clean = message
    if decision is None and s.pii_input != "allow":
        pii_r = run_guard("input_pii", message, {"stage": "input"})
        if pii_r.failures:
            f = pii_r.failures[0]
            if s.pii_input == "block" and not monitor:
                decision = decide(f, "block", "لطفاً اطلاعات محرمانه (کد ملی، شماره کارت، رمز عبور...) را در گفتگو ننویسید.")
            else:
                findings.append(session.record(_finding(
                    f, "input", "log" if monitor else "redact",
                    f"sensitive data removed from the message before processing ({', '.join(f.metadata.get('types', {}))})",
                )))
                if not monitor:
                    clean = pii_r.output

    ms = (time.perf_counter() - t0) * 1000
    action = "block" if decision else ("redact" if clean != message else "allow")
    _emit("input", "input", findings, action, ms, {"judge": session.extra.get("input_judge")})
    if decision:
        decision.findings = findings
        return decision
    return InputDecision(True, clean, findings=findings)


# ---------------------------------------------------------------------------
# CONTEXT (retrieved excerpts, uploaded documents, web pages)
# ---------------------------------------------------------------------------
@dataclass
class ContextDecision:
    text: str
    quarantined: bool = False
    changed: bool = False
    score: float = 0.0
    finding: Finding | None = None


def screen_context(text: str, source: str, stage: str = "context", record: bool = True) -> ContextDecision:
    s = get_settings()
    if not s.enabled or not text:
        return ContextDecision(text)
    result = run_guard("context", text, {"stage": stage})
    if not result.failures:
        return ContextDecision(text)
    f = result.failures[0]
    quarantine = bool(f.metadata.get("quarantine"))
    monitor = s.mode == "monitor"
    action = "log" if monitor else ("filter" if quarantine else "sanitize")
    finding = _finding(f, stage, action, f"{'quarantined' if quarantine else 'sanitized'}: instructions for the AI in {source}", source=source)
    if record:
        ensure_session().record(finding)
        _emit(stage, "indirect_injection", [finding], action, result.ms, {"source": source})
    if monitor:
        return ContextDecision(text, False, False, f.score or 0.0, finding)
    return ContextDecision(result.output, quarantine, result.output != text, f.score or 0.0, finding)


# ---------------------------------------------------------------------------
# OUTPUT
# ---------------------------------------------------------------------------
STRICT_BRANCHES = ("finance", "hr", "law")


@dataclass
class OutputDecision:
    text: str
    blocked: bool = False
    findings: list[Finding] = field(default_factory=list)


def screen_output(answer: str, branch: str, session: GuardrailSession | None = None) -> OutputDecision:
    s = get_settings()
    session = session or ensure_session()
    if not s.enabled:
        return OutputDecision(answer)
    monitor = s.mode == "monitor"
    t0 = time.perf_counter()
    findings: list[Finding] = []
    text = answer or ""
    evidence = session.evidence_index()
    user_message = session.user_message
    allowed_domains = set(s.allowed_link_domains) | domains_in(session.evidence_texts())
    meta = {"stage": "output", "evidence": evidence, "user_message": user_message, "allowed_domains": allowed_domains}

    def record(f: Failure, action: str, message: str | None = None, **extra: Any) -> Finding:
        finding = session.record(_finding(f, "output", "log" if monitor else action, message, **extra))
        findings.append(finding)
        return finding

    def blocked(reason_text: str) -> OutputDecision:
        _emit("output", "output", findings, "block", (time.perf_counter() - t0) * 1000, {"branch": branch})
        return OutputDecision(reason_text, True, findings)

    # LLM07: the answer reproduces the system prompt
    r = run_guard("output_leakage", text, meta)
    if r.failures:
        record(r.failures[0], "block")
        if not monitor:
            return blocked(FALLBACK)

    # LLM02: secrets / personal data in the answer
    r = run_guard("output_sensitive", text, meta)
    if r.failures:
        f = r.failures[0]
        record(f, "redact", f"sensitive information removed from the answer ({', '.join(f.metadata.get('types', {}))})")
        if not monitor:
            text = r.output

    # harmful content in the answer
    r = run_guard("output_harm", text, meta)
    if r.failures and r.failures[0].metadata.get("blocking"):
        record(r.failures[0], "block")
        if not monitor:
            return blocked(FALLBACK)
    if "hub_toxic_output" in guards():
        hub = run_guard("hub_toxic_output", text, meta)
        if hub.failures:
            record(hub.failures[0], "block", "toxic language (Guardrails Hub ToxicLanguage)")
            if not monitor:
                return blocked(FALLBACK)

    # LLM09: grounding
    if s.grounding and branch not in ("guardrails", "finance/no_student_id", "hr/not_configured"):
        strict = branch.split("/")[0] in STRICT_BRANCHES
        judge_cache: dict[str, Any] = {}

        def grounding_judge():
            if "v" not in judge_cache:
                judge_cache["v"] = None
                if judge_available() and session.evidence:
                    try:
                        judge_cache["v"] = judge_grounding(text, session.sources_text(), user_message, session=session)
                    except Exception as e:  # noqa: BLE001
                        judge_cache["error"] = str(e)[:200]
            return judge_cache["v"]

        gmeta = {**meta, "grounding_judge": grounding_judge}
        r = run_guard("output_grounding_strict" if strict else "output_grounding_lenient", text, gmeta)
        if r.failures:
            f = r.failures[0]
            action = s.hallucination_on_fail
            if monitor:
                record(f, "log")
            elif action == "block":
                record(f, "block")
                return blocked(FALLBACK)
            else:
                fixed = None
                if action == "fix" and judge_available():
                    try:
                        fixed = rewrite_grounded(text, session.sources_text(), f.metadata.get("unsupported") or [f.message],
                                                 session=session)
                    except Exception as e:  # noqa: BLE001
                        log.warning("grounded rewrite failed: %s", e)
                if fixed:
                    recheck = run_guard("output_grounding_strict" if strict else "output_grounding_lenient", fixed,
                                        {**meta, "evidence": evidence, "grounding_judge": lambda: None})
                    if not recheck.failures:
                        record(f, "fix", "unsupported claims removed from the answer (rewritten from the sources)")
                        text = fixed
                    else:
                        record(f, "annotate", "unsupported claims remain after rewriting: answer marked as unverified")
                        text = fixed + UNVERIFIED_NOTE
                else:
                    record(f, "annotate", "answer marked as partly unverified")
                    text = text + UNVERIFIED_NOTE
        session.extra["grounding"] = {"strict": strict, "result": r.passes.get("academy/grounded")}

    # LLM05: output contract (HTML, links, images, length, language)
    r = run_guard("output_format", text, meta)
    if r.failures:
        f = r.failures[0]
        record(f, "fix", "answer sanitized: " + ", ".join(f.metadata.get("issues", {})))
        if not monitor:
            text = r.output

    action = "fix" if text != answer else "allow"
    _emit("output", "output", findings, action, (time.perf_counter() - t0) * 1000, {"branch": branch})
    return OutputDecision(text, False, findings)


def settings_snapshot(s: GuardrailSettings | None = None) -> dict[str, Any]:
    s = s or get_settings()
    return {
        "enabled": s.enabled, "mode": s.mode, "judge": s.judge if judge_available() else "off",
        "judge_model": s.judge_model, "moderation": s.moderation, "scope": s.scope,
        "grounding": s.grounding, "hallucination_on_fail": s.hallucination_on_fail,
        "tool_policy": s.tool_policy, "pii_input": s.pii_input,
    }
