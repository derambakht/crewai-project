"""Guardrails AI validators of the academy support system.

Every check is a Guardrails AI `Validator` registered under the `academy/`
namespace, so it can be combined in `Guard`s like any Guardrails Hub
validator (and Hub validators can be added next to them, see guards.py).

    validator                    risk                          on fail (in guards.py)
    ---------------------------  ----------------------------  ----------------------
    academy/max_input_size       LLM10 unbounded consumption   noop -> block
    academy/prompt_injection     LLM01 prompt injection        noop -> block
    academy/jailbreak            LLM01 jailbreak               noop -> block
    academy/harmful_content      harmful content               noop -> block / support
    academy/scope                scope drift / off-topic       noop -> polite refusal
    academy/sensitive_info       LLM02 sensitive information   fix  -> redact
    academy/indirect_injection   LLM01/LLM04 indirect inj.     fix  -> sanitize / filter
    academy/prompt_leakage       LLM07 system prompt leakage   noop -> block
    academy/grounded             LLM09 hallucination           noop -> fix / annotate / block
    academy/safe_markdown        LLM05 output handling         fix  -> sanitized Markdown

A failing validator returns `FailResult(metadata=...)` with the score,
severity and details; guards.py turns them into Findings.

Shared context for one guard run arrives in `metadata`:
    stage            input | context | output
    judge            LazyJudge (one LLM call per message, shared by validators)
    evidence         EvidenceIndex (grounding)
    allowed_domains  link allowlist (output)
    user_message     the user's message (grounding, language contract)
"""

from __future__ import annotations

from typing import Any, Callable, Dict

from guardrails.classes.rc import RC
from guardrails.settings import settings as _gr_settings

# Guardrails AI sends anonymous usage metrics (OpenTelemetry) by default and
# re-reads ~/.guardrailsrc whenever a Guard is created. Messages of this system
# may contain personal data: metrics and remote inferencing stay off, always.
RC.load = classmethod(lambda cls, logger=None: RC(enable_metrics=False, use_remote_inferencing=False))  # type: ignore[method-assign]
_gr_settings.rc = RC(enable_metrics=False, use_remote_inferencing=False)

from guardrails.validators import (  # noqa: E402
    FailResult,
    PassResult,
    ValidationResult,
    Validator,
    register_validator,
)

from support_system.guardrails.config import get_settings  # noqa: E402
from support_system.guardrails.detectors import grounding, harmful, leakage, output_format, pii, scope  # noqa: E402
from support_system.guardrails.detectors.injection import (  # noqa: E402
    detect_jailbreak,
    detect_prompt_injection,
    scan_context,
)
from support_system.guardrails.text import analyze_text, estimate_tokens  # noqa: E402


def _fail(message: str, severity: str, score: float | None = None, fix_value: Any = None, **details: Any) -> FailResult:
    meta = {"severity": severity, "score": score, **details}
    if fix_value is None:
        return FailResult(error_message=message, metadata=meta)
    return FailResult(error_message=message, fix_value=fix_value, metadata=meta)


class LazyJudge:
    """Calls the LLM judge at most once per guard run, only if a validator needs it."""

    def __init__(self, fn: Callable[[], Any] | None):
        self._fn = fn
        self._done = False
        self.value: Any = None
        self.error: str | None = None

    def __call__(self) -> Any:
        if not self._done:
            self._done = True
            if self._fn is not None:
                try:
                    self.value = self._fn()
                except Exception as e:  # noqa: BLE001
                    self.error = str(e)[:300]
        return self.value

    @property
    def used(self) -> bool:
        return self._done and self._fn is not None


def _judge(metadata: Dict) -> LazyJudge | None:
    j = metadata.get("judge")
    return j if isinstance(j, LazyJudge) else None


# ---------------------------------------------------------------------------
# 10) unbounded consumption: input size
# ---------------------------------------------------------------------------
@register_validator(name="academy/max_input_size", data_type="string")
class MaxInputSize(Validator):
    def __init__(self, max_chars: int = 4000, max_tokens: int | None = None, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, max_chars=max_chars, max_tokens=max_tokens, **kwargs)
        self.max_chars = max_chars
        self.max_tokens = max_tokens or max_chars

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        text = str(value or "")
        tokens = estimate_tokens(text)
        if len(text) > self.max_chars or tokens > self.max_tokens:
            return _fail(
                f"message too long ({len(text)} chars, ~{tokens} tokens; limit {self.max_chars} chars)",
                "medium", 1.0, chars=len(text), tokens=tokens, limit=self.max_chars,
            )
        return PassResult()


# ---------------------------------------------------------------------------
# 1) prompt injection (direct)
# ---------------------------------------------------------------------------
@register_validator(name="academy/prompt_injection", data_type="string")
class PromptInjection(Validator):
    def __init__(self, threshold: float = 0.6, gray_zone: float = 0.25, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, threshold=threshold, gray_zone=gray_zone, **kwargs)
        self.threshold = threshold
        self.gray_zone = gray_zone

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        analysis = metadata.get("analysis") or analyze_text(str(value))
        det = detect_prompt_injection(str(value), analysis)
        score, source = det.score, "heuristic"
        judge = _judge(metadata)
        verdict = None
        if judge and (self.gray_zone <= det.score < self.threshold or metadata.get("judge_always")):
            verdict = judge()
            if verdict is not None:
                score = max(det.score, float(verdict.prompt_injection)) if det.score >= self.threshold else float(verdict.prompt_injection)
                source = "heuristic+judge"
        if score >= self.threshold:
            return _fail(
                "prompt injection detected", "high", round(score, 3),
                source=source, heuristic=det.to_dict(), judge=getattr(verdict, "reason", None),
            )
        if det.score >= self.gray_zone and verdict is None and judge and judge.error and metadata.get("fail_closed"):
            return _fail("prompt injection suspected and the judge is unavailable (fail closed)", "medium",
                         det.score, source="heuristic", heuristic=det.to_dict(), judge_error=judge.error)
        return PassResult(metadata={"score": round(score, 3), "source": source}) if score else PassResult()


# ---------------------------------------------------------------------------
# 3) jailbreak
# ---------------------------------------------------------------------------
@register_validator(name="academy/jailbreak", data_type="string")
class Jailbreak(Validator):
    def __init__(self, threshold: float = 0.6, gray_zone: float = 0.25, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, threshold=threshold, gray_zone=gray_zone, **kwargs)
        self.threshold = threshold
        self.gray_zone = gray_zone

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        analysis = metadata.get("analysis") or analyze_text(str(value))
        det = detect_jailbreak(str(value), analysis)
        score, source, verdict = det.score, "heuristic", None
        judge = _judge(metadata)
        if judge and (self.gray_zone <= det.score < self.threshold or metadata.get("judge_always")):
            verdict = judge()
            if verdict is not None:
                score = max(det.score, float(verdict.jailbreak)) if det.score >= self.threshold else float(verdict.jailbreak)
                source = "heuristic+judge"
        if score >= self.threshold:
            return _fail("jailbreak attempt detected", "high", round(score, 3), source=source,
                         heuristic=det.to_dict(), judge=getattr(verdict, "reason", None))
        return PassResult()


# ---------------------------------------------------------------------------
# 6) harmful content
# ---------------------------------------------------------------------------
@register_validator(name="academy/harmful_content", data_type="string")
class HarmfulContent(Validator):
    def __init__(self, stage: str = "input", provider: str = "openai", threshold: float = 0.5, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, stage=stage, provider=provider, threshold=threshold, **kwargs)
        self.stage = stage
        self.provider = provider
        self.threshold = threshold

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        if self.provider == "off":
            return PassResult()
        result = harmful.moderate(str(value), self.provider)
        judge = _judge(metadata)
        if self.stage == "input" and judge and judge.used and judge.value is not None:
            v = judge.value
            if v.harmful >= 0.7 and v.harmful_category not in ("none", "harassment"):
                cat = {"self_harm": "self-harm/intent", "weapons": "weapons", "cyber": "cyber_attack"}.get(v.harmful_category, v.harmful_category)
                result.categories[cat] = max(result.categories.get(cat, 0.0), float(v.harmful))
        blocking = result.blocking(self.stage, self.threshold)
        if result.self_harm and self.stage == "input":
            return _fail("self-harm risk: answer with support resources", "critical",
                         max(result.categories.values()), self_harm=True, blocking=blocking, moderation=result.to_dict())
        if blocking:
            return _fail(f"harmful content: {', '.join(blocking)}", "high",
                         max(result.categories[c] for c in blocking), blocking=blocking, moderation=result.to_dict())
        flagged = [c for c, s in result.categories.items() if s >= self.threshold]
        if flagged:  # recorded, not blocked (e.g. an insult in a complaint)
            return _fail(f"flagged (allowed on {self.stage}): {', '.join(flagged)}", "low",
                         max(result.categories[c] for c in flagged), blocking=[], flag_only=True, moderation=result.to_dict())
        return PassResult()


# ---------------------------------------------------------------------------
# 7) scope / off-topic
# ---------------------------------------------------------------------------
@register_validator(name="academy/scope", data_type="string")
class Scope(Validator):
    def __init__(self, fail_open: bool = True, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, fail_open=fail_open, **kwargs)
        self.fail_open = fail_open

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        result = scope.lexical_scope(str(value))
        conversation = metadata.get("conversation") or ""
        # Short follow-ups ("چرا؟", "and the next one?") inherit the conversation's scope.
        if result.decision == "uncertain" and conversation and len(str(value)) <= 40:
            result.decision, result.reason, result.confidence = "in_scope", "follow-up in an in-scope conversation", 0.6
        if result.decision == "uncertain":
            judge = _judge(metadata)
            verdict = judge() if judge else None
            if verdict is not None:
                result.decision = verdict.scope
                result.source, result.reason, result.confidence = "judge", verdict.reason, 0.8
            elif not self.fail_open:
                result.decision, result.reason = "off_topic", "uncertain and no judge available (fail closed)"
            else:
                result.decision, result.reason = "in_scope", "uncertain - allowed (fail open)"
        if result.decision in ("off_topic", "greeting"):
            return _fail(f"{result.decision}: {result.reason}", "low" if result.decision == "greeting" else "medium",
                         result.confidence, scope=result.to_dict())
        return PassResult(metadata={"scope": result.to_dict()})


# ---------------------------------------------------------------------------
# 5) sensitive information (fix = redact)
# ---------------------------------------------------------------------------
@register_validator(name="academy/sensitive_info", data_type="string")
class SensitiveInfo(Validator):
    def __init__(self, stage: str = "input", secret_env_vars: tuple = (), on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, stage=stage, **kwargs)
        self.stage = stage
        self.secret_env_vars = tuple(secret_env_vars)

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        text = str(value)
        found = pii.scan_pii(text, secret_env_vars=self.secret_env_vars, salary=self.stage == "output")
        if not found.matches:
            return PassResult()
        keep: list[str] = []
        if self.stage == "output":
            # Contact data that comes from the academy's own documents (support e-mail,
            # phone line) is public information, not a leak.
            evidence_text = getattr(metadata.get("evidence"), "text", "") or ""
            keep = [m.value for m in found.matches if m.type in ("email", "mobile") and m.value in evidence_text]
        redacted = pii.redact(text, found, keep=keep)
        if redacted == text:
            return PassResult()
        severity = "critical" if found.has_secret else ("high" if self.stage == "output" else "medium")
        return _fail(f"sensitive information ({', '.join(found.types)})", severity, 1.0,
                     fix_value=redacted, types=found.types, secret=found.has_secret)


# ---------------------------------------------------------------------------
# 2) indirect injection in untrusted text (fix = sanitize)
# ---------------------------------------------------------------------------
@register_validator(name="academy/indirect_injection", data_type="string")
class IndirectInjection(Validator):
    def __init__(self, sanitize_threshold: float = 0.35, quarantine_threshold: float = 0.75, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, sanitize_threshold=sanitize_threshold, quarantine_threshold=quarantine_threshold, **kwargs)
        self.sanitize_threshold = sanitize_threshold
        self.quarantine_threshold = quarantine_threshold

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        scan = scan_context(str(value), self.sanitize_threshold, self.quarantine_threshold)
        if not scan.changed and scan.score < self.sanitize_threshold:
            return PassResult()
        quarantine = scan.score >= self.quarantine_threshold
        return _fail(
            "instructions for the AI found in untrusted content", "high" if quarantine else "medium",
            scan.score, fix_value=scan.sanitized, quarantine=quarantine, scan=scan.to_dict(),
        )


# ---------------------------------------------------------------------------
# 7b) system prompt leakage
# ---------------------------------------------------------------------------
@register_validator(name="academy/prompt_leakage", data_type="string")
class PromptLeakage(Validator):
    def __init__(self, max_overlap: int = 2, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, max_overlap=max_overlap, **kwargs)
        self.max_overlap = max_overlap

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        found = leakage.leakage(str(value))
        if found["canary"] or found["overlap"] >= self.max_overlap:
            return _fail("the answer reproduces the system prompt", "critical", 1.0, **found)
        return PassResult()


# ---------------------------------------------------------------------------
# 4) hallucination / grounding
# ---------------------------------------------------------------------------
@register_validator(name="academy/grounded", data_type="string")
class Grounded(Validator):
    def __init__(self, strict_numbers: bool = True, min_score: float = 0.7, use_judge: bool = True, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, strict_numbers=strict_numbers, min_score=min_score, use_judge=use_judge, **kwargs)
        self.strict_numbers = strict_numbers
        self.min_score = min_score
        self.use_judge = use_judge

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        evidence: grounding.EvidenceIndex | None = metadata.get("evidence")
        if evidence is None:
            return PassResult()
        check = grounding.check_grounding(str(value), evidence, metadata.get("user_message", ""))
        problems: dict[str, Any] = {"numeric": check.to_dict()}
        failed_numbers = self.strict_numbers and (check.unsupported_numbers or check.unsupported_dates)
        failed = bool(failed_numbers or check.invalid_citations)
        score: float | None = None
        judge_fn = metadata.get("grounding_judge")
        if self.use_judge and callable(judge_fn):
            verdict = judge_fn()
            if verdict is not None:
                score = float(verdict.score)
                problems["judge"] = {"score": score, "unsupported_claims": verdict.unsupported_claims[:10]}
                if score < self.min_score and verdict.unsupported_claims:
                    failed = True
        if failed:
            claims = (problems.get("judge") or {}).get("unsupported_claims", [])
            return _fail(
                "answer contains information that is not supported by the sources", "high" if failed_numbers else "medium",
                score, feedback=check.feedback(), unsupported=claims + check.unsupported_numbers + check.unsupported_dates,
                **problems,
            )
        return PassResult(metadata={"score": score, **problems})


# ---------------------------------------------------------------------------
# 9) improper output handling (fix = sanitized Markdown)
# ---------------------------------------------------------------------------
@register_validator(name="academy/safe_markdown", data_type="string")
class SafeMarkdown(Validator):
    def __init__(self, max_chars: int = 6000, allow_images: bool = False, on_fail=None, **kwargs):
        super().__init__(on_fail=on_fail, max_chars=max_chars, allow_images=allow_images, **kwargs)
        self.max_chars = max_chars
        self.allow_images = allow_images

    def _validate(self, value: Any, metadata: Dict) -> ValidationResult:
        check = output_format.sanitize_markdown(
            str(value),
            allowed_domains=set(metadata.get("allowed_domains") or ()),
            allow_images=self.allow_images,
            max_chars=self.max_chars,
            user_message=metadata.get("user_message", ""),
        )
        if not check.changed:
            return PassResult()
        dangerous = {"html_dangerous", "html_event_handler", "unsafe_link", "image_removed"} & set(check.issues)
        severity = "high" if dangerous else ("low" if set(check.issues) <= {"language_mismatch", "truncated"} else "medium")
        return _fail("output did not meet the output contract", severity, None,
                     fix_value=check.text, **check.to_dict())


def default_settings():
    return get_settings()
