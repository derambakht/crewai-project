"""LLM observability with Langfuse (https://langfuse.com), docs/langfuse.md.

One chat run = one Langfuse trace:

    support-chat                        root span (input: the student's message, output: the answer)
     ├─ guardrails.screen_input         guardrail observation (decision, findings)
     ├─ Flow / Crew / Agent / Task      OpenInference CrewAI instrumentor
     │   ├─ ChatCompletion              OpenInference OpenAI instrumentor (model, tokens, cost)
     │   └─ tool calls (MCP, search_knowledge_base)
     ├─ rag.retrieve                    retriever observation (query, domains, excerpts)
     ├─ guardrails.screen_output        guardrail observation
     ├─ events  guardrail:<check>       one per guardrail finding (WARNING when it blocked)
     └─ scores  guardrails_blocked, guardrail_findings, handled_by, category, run_tokens, llm_calls

Turned on when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set (or
LANGFUSE_ENABLED=true); every function here is a cheap no-op otherwise, so the
project runs unchanged without Langfuse.

Privacy: before export, every span attribute passes the PII / secret detector of
the guardrails (support_system/guardrails/detectors/pii.py) - national codes,
card numbers, IBAN, mobile numbers, e-mail addresses, API keys and the server's
own secrets are replaced with masked labels (LANGFUSE_MASK_PII=true). The client
IP is never sent: the user id is a salted hash of it.

OpenTelemetry: Langfuse is built on OpenTelemetry. This module keeps its own
TracerProvider (not the global one), so nothing else in the process exports to
Langfuse by accident. OTEL_SDK_DISABLED=true would turn that provider into one
that records nothing, so it is removed while Langfuse is on; CrewAI's anonymous
telemetry stays off through CREWAI_DISABLE_TELEMETRY.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import Any, Iterator

log = logging.getLogger(__name__)

_lock = threading.Lock()
_client: Any = None          # langfuse.Langfuse
_setup_done = False
_setup_error: str | None = None

# Attributes that never hold free text (ids, model names, counters) - not scanned.
_SKIP_SUFFIXES = (".id", "_id", ".model", ".model_name", ".name", ".role", ".type", ".kind", ".version")
_MAX_SCAN_CHARS = 200_000


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def enabled() -> bool:
    has_keys = bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))
    return _flag("LANGFUSE_ENABLED", has_keys) and has_keys


def base_url() -> str:
    return (os.getenv("LANGFUSE_BASE_URL") or os.getenv("LANGFUSE_HOST") or "https://cloud.langfuse.com").rstrip("/")


def environment() -> str:
    return os.getenv("LANGFUSE_TRACING_ENVIRONMENT") or os.getenv("APP_ENV") or "development"


# ---------------------------------------------------------------------------
# PII / secret masking (export stage)
# ---------------------------------------------------------------------------
def _secret_env_vars() -> tuple[str, ...]:
    try:
        from support_system.guardrails.config import get_settings

        names = tuple(get_settings().secret_env_vars)
    except Exception:  # noqa: BLE001
        names = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MCP_HUB_TOKEN", "FINANCE_MCP_TOKEN")
    return names + ("LANGFUSE_SECRET_KEY",)


def mask_text(text: str) -> str:
    """The text with personal data and secrets replaced by masked labels."""
    if not text or len(text) < 6:
        return text
    from support_system.guardrails.detectors.pii import redact, scan_pii

    scan = scan_pii(text[:_MAX_SCAN_CHARS], secret_env_vars=_secret_env_vars())
    if not scan.matches:
        return text
    return redact(text[:_MAX_SCAN_CHARS], scan) + text[_MAX_SCAN_CHARS:]


def _mask_otel_spans(*, params: Any) -> Any:
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for identifier, span in params.spans.items():
        changed: dict[str, Any] = {}
        for key, value in span.attributes.items():
            if key.endswith(_SKIP_SUFFIXES):
                continue
            if isinstance(value, str):
                masked = mask_text(value)
                if masked != value:
                    changed[key] = masked
            elif isinstance(value, (tuple, list)) and value and all(isinstance(v, str) for v in value):
                masked_seq = [mask_text(v) for v in value]
                if masked_seq != list(value):
                    changed[key] = masked_seq
        if changed:
            patches[identifier] = OtelSpanPatch(set_attributes={**changed, "academy.pii_masked": True})
    return MaskOtelSpansResult(span_patches=patches)


# ---------------------------------------------------------------------------
# setup
# ---------------------------------------------------------------------------
def setup(span_exporter: Any = None, instrument: bool = True) -> Any:
    """Create the Langfuse client and instrument CrewAI + OpenAI. Safe to call many times.

    `span_exporter` / `instrument=False` are for tests (in-memory export, no global patching).
    """
    global _client, _setup_done, _setup_error
    if _setup_done:
        return _client
    with _lock:
        if _setup_done:
            return _client
        _setup_done = True
        if not enabled():
            return None
        try:
            if os.environ.get("OTEL_SDK_DISABLED", "").strip().lower() == "true":
                # read once by TracerProvider.__init__; CrewAI telemetry has its own opt-out
                os.environ.pop("OTEL_SDK_DISABLED")
                os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
                log.info("Langfuse: OTEL_SDK_DISABLED removed for this process (CrewAI telemetry stays off)")

            from langfuse import Langfuse
            from openinference.instrumentation.crewai import CrewAIInstrumentor
            from openinference.instrumentation.openai import OpenAIInstrumentor
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider

            provider = TracerProvider(resource=Resource.create({"service.name": "crewai-support"}))
            sample = os.getenv("LANGFUSE_SAMPLE_RATE")
            _client = Langfuse(
                base_url=base_url(),
                environment=environment(),
                release=os.getenv("LANGFUSE_RELEASE") or None,
                sample_rate=float(sample) if sample else None,
                mask_otel_spans=_mask_otel_spans if _flag("LANGFUSE_MASK_PII", True) else None,
                tracer_provider=provider,
                span_exporter=span_exporter,
                debug=_flag("LANGFUSE_DEBUG", False),
            )
            if instrument:
                CrewAIInstrumentor().instrument(tracer_provider=provider, skip_dep_check=True)
                OpenAIInstrumentor().instrument(tracer_provider=provider)
            log.info("Langfuse tracing on: %s (environment=%s)", base_url(), environment())
        except Exception as e:  # noqa: BLE001 - observability must never break the chatbot
            _client = None
            _setup_error = f"{type(e).__name__}: {e}"
            log.warning("Langfuse setup failed, tracing is off: %s", _setup_error)
        return _client


def client() -> Any:
    return setup()


def _reset() -> None:
    """Forget the client (tests)."""
    global _client, _setup_done, _setup_error
    shutdown()
    _client, _setup_done, _setup_error = None, False, None


def flush() -> None:
    if _client is not None:
        try:
            _client.flush()
        except Exception:  # noqa: BLE001
            log.debug("Langfuse flush failed", exc_info=True)


def shutdown() -> None:
    if _client is not None:
        try:
            _client.shutdown()
        except Exception:  # noqa: BLE001
            log.debug("Langfuse shutdown failed", exc_info=True)


def status(check_auth: bool = False) -> dict[str, Any]:
    """For GET /api/health and scripts/langfuse_check.py (never contains the keys)."""
    info: dict[str, Any] = {
        "enabled": enabled(),
        "base_url": base_url() if enabled() else None,
        "environment": environment(),
        "mask_pii": _flag("LANGFUSE_MASK_PII", True),
        "ready": setup() is not None,
        "error": _setup_error,
    }
    if check_auth and _client is not None:
        try:
            info["auth_ok"] = bool(_client.auth_check())
        except Exception as e:  # noqa: BLE001
            body = getattr(e, "body", None)
            detail = body.get("message") if isinstance(body, dict) else None
            code = getattr(e, "status_code", None)
            info["auth_ok"] = False
            info["error"] = f"{type(e).__name__}{f' {code}' if code else ''}: {detail or str(e)[:200]}"
    return info


def client_hash(client_id: str) -> str:
    """A stable, non-reversible user id for Langfuse (the raw IP is never sent)."""
    salt = os.getenv("LANGFUSE_USER_SALT") or os.getenv("LANGFUSE_PUBLIC_KEY", "")
    return "client-" + hashlib.sha256(f"{salt}:{client_id}".encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# per-run trace
# ---------------------------------------------------------------------------
@dataclass
class RunTrace:
    """Handle of the root observation of one run; every method is a no-op without Langfuse."""

    span: Any = None
    trace_id: str | None = None
    url: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.span is not None

    def finish(self, response: str, handled_by: str, category: str | None, session: Any = None) -> None:
        """Answer, guardrail findings and scores of the run."""
        if not self.active:
            return
        try:
            report = session.report.to_dict() if session is not None else {}
            budget = session.budget.snapshot() if session is not None else {}
            for f in report.get("findings", []):
                blocked = f.get("action") == "block"
                self.span.create_event(
                    name=f"guardrail:{f.get('check')}",
                    input={"stage": f.get("stage"), "validator": f.get("validator")},
                    output={"action": f.get("action"), "message": f.get("message")},
                    metadata={"owasp": f.get("owasp"), "severity": f.get("severity"), "details": f.get("details")},
                    level="WARNING" if blocked or f.get("severity") == "high" else "DEFAULT",
                )
            self.span.update(
                output=response,
                metadata={**self.metadata, "handled_by": handled_by, "category": category,
                          "guardrails": {k: report.get(k) for k in ("blocked", "blocked_by", "max_severity", "count")},
                          "budget": budget},
                level="WARNING" if report.get("blocked") else None,
            )
            self.span.score_trace(name="guardrails_blocked", value=1 if report.get("blocked") else 0,
                                  data_type="BOOLEAN", comment=report.get("blocked_by"))
            self.span.score_trace(name="guardrail_findings", value=float(report.get("count", 0)), data_type="NUMERIC")
            self.span.score_trace(name="handled_by", value=handled_by or "-", data_type="CATEGORICAL")
            if category:
                self.span.score_trace(name="category", value=category, data_type="CATEGORICAL")
            if budget:
                self.span.score_trace(name="run_tokens", value=float(budget.get("tokens", 0) or 0),
                                      data_type="NUMERIC")
                self.span.score_trace(name="llm_calls", value=float(budget.get("llm_calls", 0) or 0),
                                      data_type="NUMERIC")
        except Exception:  # noqa: BLE001
            log.debug("Langfuse: could not record the run result", exc_info=True)

    def fail(self, error: str) -> None:
        if self.active:
            try:
                self.span.update(level="ERROR", status_message=error[:500])
            except Exception:  # noqa: BLE001
                log.debug("Langfuse: could not record the failure", exc_info=True)


@contextmanager
def trace_run(
    message: str,
    *,
    run_id: str,
    session_id: str | None = None,
    client_id: str = "local",
    source: str = "api",
    metadata: dict[str, Any] | None = None,
) -> Iterator[RunTrace]:
    """Root observation of one chat run; CrewAI / OpenAI spans inside it become its children."""
    lf = setup()
    if lf is None:
        yield RunTrace()
        return
    from langfuse import propagate_attributes

    meta = {"run_id": run_id, "source": source, **(metadata or {})}
    try:
        root_cm = lf.start_as_current_observation(as_type="agent", name="support-chat", input=message, metadata=meta)
        attrs_cm = propagate_attributes(
            trace_name="support-chat",
            session_id=session_id,
            user_id=client_hash(client_id),
            tags=[source, environment()],
            metadata={"run_id": run_id},
        )
    except Exception:  # noqa: BLE001
        log.debug("Langfuse: could not start the trace", exc_info=True)
        yield RunTrace()
        return
    with root_cm as span, attrs_cm:
        trace = RunTrace(span=span, trace_id=getattr(span, "trace_id", None), metadata=meta)
        try:
            trace.url = lf.get_trace_url(trace_id=trace.trace_id)
            ui = (os.getenv("LANGFUSE_UI_URL") or "").rstrip("/")  # public address when the SDK uses an internal one
            if ui and trace.url and trace.url.startswith(base_url()):
                trace.url = ui + trace.url[len(base_url()):]
        except Exception:  # noqa: BLE001
            trace.url = None
        try:
            yield trace
        except Exception as e:
            trace.fail(f"{type(e).__name__}: {e}")
            raise


def observe(name: str, as_type: str = "span", input: Any = None, metadata: dict[str, Any] | None = None):
    """Child observation of the current trace (context manager); a null context without Langfuse.

        with observability.observe("rag.retrieve", "retriever", input=query) as obs:
            ...
            if obs: obs.update(output=...)
    """
    lf = _client if _setup_done else setup()
    if lf is None:
        return nullcontext(None)
    try:
        return lf.start_as_current_observation(as_type=as_type, name=name, input=input, metadata=metadata)
    except Exception:  # noqa: BLE001
        return nullcontext(None)


def update(obs: Any, **kwargs: Any) -> None:
    """obs.update(...) that never raises (obs may be None)."""
    if obs is not None:
        try:
            obs.update(**kwargs)
        except Exception:  # noqa: BLE001
            log.debug("Langfuse: update failed", exc_info=True)
