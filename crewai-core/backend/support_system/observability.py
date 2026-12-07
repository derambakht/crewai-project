"""LLM observability with Langfuse (https://langfuse.com, docs/langfuse.md) and
LangSmith (https://smith.langchain.com, docs/langsmith.md) - either one, or both at once.

One chat run = one trace:

    support-chat                        root span (input: the student's message, output: the answer)
     ├─ guardrails.screen_input         guardrail observation (decision, findings)
     ├─ Flow / Crew / Agent / Task      OpenInference CrewAI instrumentor
     │   ├─ ChatCompletion              OpenInference OpenAI instrumentor (model, tokens, cost)
     │   └─ tool calls (MCP, search_knowledge_base)
     ├─ rag.retrieve                    retriever observation (query, domains, excerpts)
     ├─ guardrails.screen_output        guardrail observation
     ├─ events  guardrail:<check>       one per guardrail finding (WARNING when it blocked)
     └─ scores  guardrails_blocked, guardrail_findings, handled_by, category, run_tokens, llm_calls

Langfuse is on when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set (LANGFUSE_ENABLED=false
turns it off), LangSmith when LANGSMITH_API_KEY is set (LANGSMITH_ENABLED=false turns it off);
every function here is a cheap no-op when both are off, so the project runs unchanged without them.

Privacy: before export, every span attribute passes the PII / secret detector of
the guardrails (support_system/guardrails/detectors/pii.py) - national codes,
card numbers, IBAN, mobile numbers, e-mail addresses, API keys and the server's
own secrets are replaced with masked labels (LANGFUSE_MASK_PII / LANGSMITH_MASK_PII,
both on by default). The client IP is never sent: the user id is a salted hash of it.

OpenTelemetry: both backends receive the same spans. This module keeps its own
TracerProvider (not the global one), so nothing else in the process exports by
accident. Langfuse exports through its SDK; LangSmith through an OTLP exporter to
{LANGSMITH_ENDPOINT}/otel/v1/traces, which translates the langfuse.* attributes of the
run / guardrail / RAG observations into the LangSmith ones (input.value, output.value,
langsmith.span.kind, langsmith.metadata.*); the OpenInference CrewAI / OpenAI spans are
understood by LangSmith as they are. Without Langfuse those observations are plain
OpenTelemetry spans (_OtelObservation). OTEL_SDK_DISABLED=true would turn the provider
into one that records nothing, so it is removed while tracing is on; CrewAI's anonymous
telemetry stays off through CREWAI_DISABLE_TELEMETRY.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import Any, Iterator

log = logging.getLogger(__name__)

_lock = threading.Lock()
_client: Any = None          # langfuse.Langfuse
_setup_done = False
_setup_error: str | None = None
_provider: Any = None        # the TracerProvider shared by Langfuse, LangSmith and the instrumentors
_tracer: Any = None          # plain OpenTelemetry tracer (observations when Langfuse is off)
_ls_processor: Any = None    # BatchSpanProcessor -> LangSmith
_ls_error: str | None = None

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


def langsmith_enabled() -> bool:
    has_key = bool(os.getenv("LANGSMITH_API_KEY"))
    return _flag("LANGSMITH_ENABLED", has_key) and has_key


def langsmith_endpoint() -> str:
    """API base URL: US https://api.smith.langchain.com, EU https://eu.api.smith.langchain.com, or self-hosted."""
    return (os.getenv("LANGSMITH_ENDPOINT") or "https://api.smith.langchain.com").rstrip("/")


def langsmith_project() -> str:
    return os.getenv("LANGSMITH_PROJECT") or "crewai-support"


def tracing_on() -> bool:
    """Is any tracing backend (Langfuse or LangSmith) recording?"""
    setup()
    return _client is not None or _ls_processor is not None


# ---------------------------------------------------------------------------
# PII / secret masking (export stage)
# ---------------------------------------------------------------------------
def _secret_env_vars() -> tuple[str, ...]:
    try:
        from support_system.guardrails.config import get_settings

        names = tuple(get_settings().secret_env_vars)
    except Exception:  # noqa: BLE001
        names = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MCP_HUB_TOKEN", "FINANCE_MCP_TOKEN")
    return names + ("LANGFUSE_SECRET_KEY", "LANGSMITH_API_KEY")


def _sensitive_fields() -> frozenset[str]:
    try:
        from support_system.guardrails.config import get_settings

        names = get_settings().sensitive_fields
    except Exception:  # noqa: BLE001
        from support_system.guardrails.config import DEFAULT_SENSITIVE_FIELDS

        names = DEFAULT_SENSITIVE_FIELDS.split(",")
    return frozenset(re.sub(r"[^a-z0-9]", "", n.lower()) for n in names if n.strip())


# A JSON key ("key": or, when the JSON sits escaped inside another string, \"key\":) - values are read separately,
# so the value of a non-sensitive field (which may itself hold escaped JSON) is still scanned.
_JSON_KEY = re.compile(r'(?P<q>\\?")(?P<key>[A-Za-z][A-Za-z0-9_\-]*)(?P=q)\s*:\s*')
_JSON_NUMBER = re.compile(r"-?\d[\d.]*")


def _mask_fields(text: str) -> str:
    """Mask the values of sensitive JSON fields (nationalCode, mobile, salary, ...) - names the guardrails use for tool results."""
    if '"' not in text:
        return text
    from support_system.guardrails.detectors.pii import LABELS_FA, _alias

    keys = _sensitive_fields()
    out, pos = [], 0
    for m in _JSON_KEY.finditer(text):
        if m.start() < pos or re.sub(r"[^a-z0-9]", "", m["key"].lower()) not in keys:
            continue
        q, start = m["q"], m.end()
        if text.startswith(q, start):
            close = text.find(q, start + len(q))
            if q == '"':  # skip escaped quotes inside a plain JSON string
                while close != -1 and text[close - 1] == "\\":
                    close = text.find(q, close + 1)
            if close == -1 or close == start + len(q):  # unterminated or empty string
                continue
            end, quote = close + len(q), q
        elif num := _JSON_NUMBER.match(text, start):
            end, quote = num.end(), ""
        else:
            continue
        label = f"[{LABELS_FA.get(_alias(m['key']), 'محرمانه')} محرمانه]"
        out.append(text[pos:start] + f"{quote or q}{label}{quote or q}")
        pos = end
    if not out:
        return text
    out.append(text[pos:])
    return "".join(out)


def mask_text(text: str) -> str:
    """The text with personal data and secrets replaced by masked labels."""
    if not text or len(text) < 6:
        return text
    from support_system.guardrails.detectors.pii import redact, scan_pii

    head, tail = _mask_fields(text[:_MAX_SCAN_CHARS]), text[_MAX_SCAN_CHARS:]
    scan = scan_pii(head, secret_env_vars=_secret_env_vars())
    if not scan.matches:
        return head + tail
    return redact(head, scan) + tail


def _masked_attributes(attributes: Any) -> dict[str, Any]:
    """The span attributes whose value changes when masked (key -> masked value)."""
    changed: dict[str, Any] = {}
    for key, value in (attributes or {}).items():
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
    return changed


def _mask_otel_spans(*, params: Any) -> Any:
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for identifier, span in params.spans.items():
        changed = _masked_attributes(span.attributes)
        if changed:
            patches[identifier] = OtelSpanPatch(set_attributes={**changed, "academy.pii_masked": True})
    return MaskOtelSpansResult(span_patches=patches)


# ---------------------------------------------------------------------------
# LangSmith export (OTLP)
# ---------------------------------------------------------------------------
# Langfuse observation type -> LangSmith run type (llm, chain, tool, retriever, embedding, prompt, parser)
_LS_RUN_TYPE = {"generation": "llm", "retriever": "retriever", "tool": "tool", "embedding": "embedding"}
_LF = "langfuse."


def _attr_value(value: Any) -> Any:
    """A value an OpenTelemetry attribute can hold (scalars as they are, anything else as JSON)."""
    if isinstance(value, (str, bool, int, float)):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _to_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def _json_scalar(value: Any) -> Any:
    """Langfuse JSON-encodes each metadata value ('"api"', 'true', '{...}'): decode the scalars."""
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except ValueError:
            return value
        if isinstance(decoded, (str, bool, int, float)):
            return decoded
    return value


def langsmith_attributes(attributes: Any, mask: bool = True) -> dict[str, Any]:
    """The attributes of one span as LangSmith reads them.

    langfuse.observation.input/output -> input.value/output.value (OpenInference, mapped to inputs/outputs),
    observation type -> langsmith.span.kind, Langfuse metadata / level / environment / tags, session.id and
    user.id -> langsmith.metadata.* (session_id groups the runs of one conversation into a LangSmith thread).
    Other langfuse.* attributes are dropped; everything else (OpenInference, gen_ai.*) is kept.
    """
    src = dict(attributes or {})
    out = {k: v for k, v in src.items() if not k.startswith(_LF)}
    meta: dict[str, Any] = {}
    for key, value in src.items():
        if key.startswith("langfuse.observation.metadata."):
            meta[key[len("langfuse.observation.metadata."):]] = _json_scalar(value)
        elif key.startswith("langfuse.trace.metadata."):
            meta.setdefault(key[len("langfuse.trace.metadata."):], _json_scalar(value))
    if "langfuse.observation.input" in src:
        out.setdefault("input.value", src["langfuse.observation.input"])
    if "langfuse.observation.output" in src:
        out.setdefault("output.value", src["langfuse.observation.output"])
    lf_type = src.get("langfuse.observation.type")
    if lf_type and "openinference.span.kind" not in src:
        out.setdefault("langsmith.span.kind", _LS_RUN_TYPE.get(str(lf_type), "chain"))
    for lf_key, name in (("langfuse.observation.level", "level"),
                         ("langfuse.observation.status_message", "status_message"),
                         ("langfuse.environment", "environment"),
                         ("langfuse.release", "release"),
                         ("session.id", "session_id"),
                         ("user.id", "user_id")):
        if src.get(lf_key) not in (None, ""):
            meta.setdefault(name, src[lf_key])
    tags = src.get("langfuse.trace.tags")
    if tags and "langsmith.span.tags" not in out:
        # LangSmith reads tags as one comma-separated string
        out["langsmith.span.tags"] = ", ".join(map(str, tags)) if isinstance(tags, (list, tuple)) else str(tags)
    for name, value in meta.items():
        if value is not None:
            out.setdefault(f"langsmith.metadata.{name}", _attr_value(value))
    if mask:
        changed = _masked_attributes(out)
        if changed:
            out.update(changed)
            out["langsmith.metadata.pii_masked"] = True
    return out


def _langsmith_processor(test_exporter: Any = None) -> Any:
    """BatchSpanProcessor that translates, masks and sends the spans to LangSmith.

    `test_exporter` replaces the OTLP exporter (tests: in-memory, nothing leaves the process).
    """
    from opentelemetry.sdk.trace import Event, ReadableSpan
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult

    mask = _flag("LANGSMITH_MASK_PII", True)

    class _LangSmithExporter(SpanExporter):
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def export(self, spans: Any) -> Any:
            out = []
            for s in spans:
                try:
                    events = [Event(e.name, {**(e.attributes or {}), **(_masked_attributes(e.attributes) if mask else {})},
                                    e.timestamp) for e in s.events]
                    out.append(ReadableSpan(
                        name=s.name, context=s.context, parent=s.parent, resource=s.resource,
                        attributes=langsmith_attributes(s.attributes, mask), events=events, links=s.links,
                        kind=s.kind, status=s.status, start_time=s.start_time, end_time=s.end_time,
                        instrumentation_scope=s.instrumentation_scope,
                    ))
                except Exception:  # noqa: BLE001 - drop one span, never the batch
                    log.debug("LangSmith: could not convert span %s", getattr(s, "name", "?"), exc_info=True)
            return self.inner.export(out) if out else SpanExportResult.SUCCESS

        def shutdown(self) -> None:
            self.inner.shutdown()

        def force_flush(self, timeout_millis: int = 30000) -> bool:
            flush = getattr(self.inner, "force_flush", None)
            return flush(timeout_millis) if flush else True

    inner = test_exporter
    if inner is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        inner = OTLPSpanExporter(
            endpoint=f"{langsmith_endpoint()}/otel/v1/traces",
            headers={"x-api-key": os.environ["LANGSMITH_API_KEY"], "Langsmith-Project": langsmith_project()},
            timeout=15,
        )
    return BatchSpanProcessor(_LangSmithExporter(inner))


# ---------------------------------------------------------------------------
# setup
# ---------------------------------------------------------------------------
class _EnvironmentTagger:
    """Span processor: sets langfuse.environment on every span that does not carry one."""

    def __init__(self, env: str) -> None:
        self.env = env

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        if not (span.attributes or {}).get("langfuse.environment"):
            span.set_attribute("langfuse.environment", self.env)

    def on_end(self, span: Any) -> None:
        pass

    def _on_ending(self, span: Any) -> None:
        pass

    def shutdown(self) -> None:
        pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


@contextmanager
def untraced() -> Iterator[None]:
    """Do not trace the LLM / embedding calls made inside (start-up indexing and warm-up are not user requests)."""
    from opentelemetry import context as otel_context

    token = otel_context.attach(otel_context.set_value(otel_context._SUPPRESS_INSTRUMENTATION_KEY, True))
    try:
        yield
    finally:
        otel_context.detach(token)


def setup(span_exporter: Any = None, instrument: bool = True, langsmith_exporter: Any = None) -> Any:
    """Create the Langfuse client and / or the LangSmith exporter and instrument CrewAI + OpenAI.

    Safe to call many times. Returns the Langfuse client (None without Langfuse, even when LangSmith is on:
    use tracing_on() for "is anything recording").
    `span_exporter` / `langsmith_exporter` / `instrument=False` are for tests (in-memory export, no global patching).
    """
    global _client, _setup_done, _setup_error, _provider, _tracer, _ls_processor, _ls_error
    if _setup_done:
        return _client
    with _lock:
        if _setup_done:
            return _client
        _setup_done = True
        langfuse_on, langsmith_on = enabled(), langsmith_enabled()
        if not (langfuse_on or langsmith_on):
            return None
        try:
            if os.environ.get("OTEL_SDK_DISABLED", "").strip().lower() == "true":
                # read once by TracerProvider.__init__; CrewAI telemetry has its own opt-out
                os.environ.pop("OTEL_SDK_DISABLED")
                os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
                log.info("Tracing: OTEL_SDK_DISABLED removed for this process (CrewAI telemetry stays off)")

            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider

            provider = TracerProvider(resource=Resource.create({"service.name": "crewai-support"}))
        except Exception as e:  # noqa: BLE001 - observability must never break the chatbot
            _setup_error = _ls_error = f"{type(e).__name__}: {e}"
            log.warning("Tracing setup failed, tracing is off: %s", _setup_error)
            return None

        if langfuse_on:
            try:
                from langfuse import Langfuse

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
                log.info("Langfuse tracing on: %s (environment=%s)", base_url(), environment())
            except Exception as e:  # noqa: BLE001
                _client = None
                _setup_error = f"{type(e).__name__}: {e}"
                log.warning("Langfuse setup failed, Langfuse tracing is off: %s", _setup_error)

        if langsmith_on:
            try:
                _ls_processor = _langsmith_processor(langsmith_exporter)
                provider.add_span_processor(_ls_processor)
                log.info("LangSmith tracing on: %s (project=%s)", langsmith_endpoint(), langsmith_project())
            except Exception as e:  # noqa: BLE001
                _ls_processor = None
                _ls_error = f"{type(e).__name__}: {e}"
                log.warning("LangSmith setup failed, LangSmith tracing is off: %s", _ls_error)

        if _client is None and _ls_processor is None:
            return None
        _provider = provider
        _tracer = provider.get_tracer("support_system.observability")
        # Langfuse tags only its own spans with the environment; tag the CrewAI/OpenAI spans too,
        # or their traces and sessions land in "default" (LangSmith: metadata "environment").
        provider.add_span_processor(_EnvironmentTagger(environment()))
        if instrument:
            try:
                from openinference.instrumentation.crewai import CrewAIInstrumentor
                from openinference.instrumentation.openai import OpenAIInstrumentor

                CrewAIInstrumentor().instrument(tracer_provider=provider, skip_dep_check=True)
                OpenAIInstrumentor().instrument(tracer_provider=provider)
            except Exception as e:  # noqa: BLE001
                log.warning("Tracing: CrewAI / OpenAI instrumentation failed: %s: %s", type(e).__name__, e)
        return _client


def client() -> Any:
    return setup()


def _reset() -> None:
    """Forget the clients (tests)."""
    global _client, _setup_done, _setup_error, _provider, _tracer, _ls_processor, _ls_error
    shutdown()
    _client, _setup_done, _setup_error = None, False, None
    _provider, _tracer, _ls_processor, _ls_error = None, None, None, None


def flush() -> None:
    if _client is not None:
        try:
            _client.flush()
        except Exception:  # noqa: BLE001
            log.debug("Langfuse flush failed", exc_info=True)
    if _ls_processor is not None:
        try:
            _ls_processor.force_flush()
        except Exception:  # noqa: BLE001
            log.debug("LangSmith flush failed", exc_info=True)


def shutdown() -> None:
    if _ls_processor is not None:
        try:
            _ls_processor.shutdown()
        except Exception:  # noqa: BLE001
            log.debug("LangSmith shutdown failed", exc_info=True)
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


def langsmith_status(check_auth: bool = False) -> dict[str, Any]:
    """For GET /api/health and scripts/langsmith_check.py (never contains the key)."""
    on = langsmith_enabled()
    setup()
    info: dict[str, Any] = {
        "enabled": on,
        "endpoint": langsmith_endpoint() if on else None,
        "project": langsmith_project() if on else None,
        "mask_pii": _flag("LANGSMITH_MASK_PII", True),
        "ready": _ls_processor is not None,
        "error": _ls_error,
    }
    if check_auth and on:
        try:
            import httpx

            r = httpx.get(f"{langsmith_endpoint()}/api/v1/sessions", params={"limit": 1},
                          headers={"x-api-key": os.environ["LANGSMITH_API_KEY"]}, timeout=15)
            info["auth_ok"] = r.status_code == 200
            if not info["auth_ok"]:
                info["error"] = f"HTTP {r.status_code}: {r.text[:200]}"
        except Exception as e:  # noqa: BLE001
            info["auth_ok"] = False
            info["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return info


def client_hash(client_id: str) -> str:
    """A stable, non-reversible user id for Langfuse (the raw IP is never sent)."""
    salt = os.getenv("LANGFUSE_USER_SALT") or os.getenv("LANGFUSE_PUBLIC_KEY", "")
    return "client-" + hashlib.sha256(f"{salt}:{client_id}".encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# per-run trace
# ---------------------------------------------------------------------------
class _OtelObservation:
    """The part of a Langfuse observation this module uses, over a plain OpenTelemetry span.

    Used when LangSmith traces without Langfuse; writes the attributes LangSmith reads directly.
    """

    def __init__(self, span: Any, as_type: str = "span") -> None:
        self._otel_span = span
        span.set_attribute("langsmith.span.kind", _LS_RUN_TYPE.get(as_type, "chain"))

    @property
    def trace_id(self) -> str:
        return format(self._otel_span.get_span_context().trace_id, "032x")

    def update(self, *, input: Any = None, output: Any = None, metadata: dict[str, Any] | None = None,
               level: str | None = None, status_message: str | None = None, **_: Any) -> None:
        span = self._otel_span
        if input is not None:
            span.set_attribute("input.value", _to_text(input))
        if output is not None:
            span.set_attribute("output.value", _to_text(output))
        for key, value in (metadata or {}).items():
            if value is not None:
                span.set_attribute(f"langsmith.metadata.{key}", _attr_value(value))
        if level:
            span.set_attribute("langsmith.metadata.level", level)
        if status_message:
            span.set_attribute("langsmith.metadata.status_message", status_message)
        if level == "ERROR":
            from opentelemetry.trace import Status, StatusCode

            span.set_status(Status(StatusCode.ERROR, status_message))

    def create_event(self, *, name: str, input: Any = None, output: Any = None,
                     metadata: dict[str, Any] | None = None, level: str | None = None, **_: Any) -> None:
        from opentelemetry import trace as otel_trace

        child = _tracer.start_span(name, context=otel_trace.set_span_in_context(self._otel_span))
        _OtelObservation(child, "event").update(input=input, output=output, metadata=metadata,
                                                level=None if level == "DEFAULT" else level)
        child.end()

    def score_trace(self, *, name: str, value: Any, data_type: str | None = None, comment: str | None = None) -> None:
        self._otel_span.set_attribute(f"langsmith.metadata.{name}", _attr_value(value))


@contextmanager
def _otel_observation(name: str, as_type: str = "span", input: Any = None,
                      metadata: dict[str, Any] | None = None) -> Iterator[_OtelObservation]:
    with _tracer.start_as_current_span(name) as span:
        obs = _OtelObservation(span, as_type)
        obs.update(input=input, metadata=metadata)
        yield obs


@dataclass
class RunTrace:
    """Handle of the root observation of one run; every method is a no-op without tracing."""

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
            scores: dict[str, Any] = {}

            def score(name: str, value: Any, data_type: str, comment: str | None = None) -> None:
                scores[name] = value
                self.span.score_trace(name=name, value=value, data_type=data_type, comment=comment)

            score("guardrails_blocked", 1 if report.get("blocked") else 0, "BOOLEAN", report.get("blocked_by"))
            score("guardrail_findings", float(report.get("count", 0)), "NUMERIC")
            score("handled_by", handled_by or "-", "CATEGORICAL")
            if category:
                score("category", category, "CATEGORICAL")
            if budget:
                score("run_tokens", float(budget.get("tokens", 0) or 0), "NUMERIC")
                score("llm_calls", float(budget.get("llm_calls", 0) or 0), "NUMERIC")
            # Langfuse scores are API calls, not span attributes: give LangSmith the same values as root metadata
            otel = getattr(self.span, "_otel_span", None)
            if _ls_processor is not None and not isinstance(self.span, _OtelObservation) and otel is not None:
                for name, value in scores.items():
                    otel.set_attribute(f"langsmith.metadata.{name}", _attr_value(value))
        except Exception:  # noqa: BLE001
            log.debug("Tracing: could not record the run result", exc_info=True)

    def fail(self, error: str) -> None:
        if self.active:
            try:
                self.span.update(level="ERROR", status_message=error[:500])
            except Exception:  # noqa: BLE001
                log.debug("Tracing: could not record the failure", exc_info=True)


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
    meta = {"run_id": run_id, "source": source, **(metadata or {})}
    if lf is None:
        if _tracer is None:  # tracing is off
            yield RunTrace()
            return
        # LangSmith without Langfuse: a plain OpenTelemetry root span
        with _otel_observation("support-chat", "agent", input=message, metadata=meta) as obs:
            span = obs._otel_span
            if session_id:
                span.set_attribute("langsmith.metadata.session_id", session_id)  # conversation = LangSmith thread
            span.set_attribute("langsmith.metadata.user_id", client_hash(client_id))
            span.set_attribute("langsmith.span.tags", f"{source}, {environment()}")
            trace = RunTrace(span=obs, trace_id=obs.trace_id, metadata=meta)
            try:
                yield trace
            except Exception as e:
                trace.fail(f"{type(e).__name__}: {e}")
                raise
        return
    from langfuse import propagate_attributes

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
    """Child observation of the current trace (context manager); a null context without tracing.

        with observability.observe("rag.retrieve", "retriever", input=query) as obs:
            ...
            if obs: obs.update(output=...)
    """
    lf = _client if _setup_done else setup()
    try:
        if lf is not None:
            return lf.start_as_current_observation(as_type=as_type, name=name, input=input, metadata=metadata)
        if _tracer is not None:  # LangSmith without Langfuse
            return _otel_observation(name, as_type, input=input, metadata=metadata)
    except Exception:  # noqa: BLE001
        pass
    return nullcontext(None)


def update(obs: Any, **kwargs: Any) -> None:
    """obs.update(...) that never raises (obs may be None)."""
    if obs is not None:
        try:
            obs.update(**kwargs)
        except Exception:  # noqa: BLE001
            log.debug("Tracing: update failed", exc_info=True)
