"""Guardrail settings (all from environment variables, see backend/.env.example).

Every check can be switched off on its own, and GUARDRAILS_MODE=monitor runs
all checks but only records the findings (nothing is blocked or changed) -
useful to measure false positives before enforcing a new rule.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _list(name: str, default: str = "") -> list[str]:
    return [p.strip().lower() for p in _env(name, default).split(",") if p.strip()]


DEFAULT_SENSITIVE_FIELDS = (
    "salary,nationalcode,national_code,nationalid,national_id,mobile,phone,phonenumber,"
    "email,birthdate,birth_date,address,iban,sheba,cardnumber,card_number,password,token,secret"
)


@dataclass(frozen=True)
class GuardrailSettings:
    enabled: bool
    mode: str                          # enforce | monitor
    fail_closed: bool                  # judge/moderation errors -> block (True) or rely on heuristics (False)

    # LLM judge (guard model) used for gray-zone decisions
    judge: str                         # auto | always | off
    judge_model: str
    judge_timeout: float

    # 1-3) prompt injection / indirect injection / jailbreak
    injection_threshold: float
    jailbreak_threshold: float
    gray_zone: float                   # heuristic score above which the judge is asked
    context_sanitize_threshold: float  # retrieved text: neutralize suspicious sentences
    context_quarantine_threshold: float  # retrieved text: drop the chunk / do not index it

    # 4) hallucination
    grounding: bool
    grounding_min_score: float
    hallucination_on_fail: str         # fix | annotate | block
    task_guardrail_retries: int

    # 5) sensitive information
    pii_input: str                     # redact | block | allow
    sensitive_fields: tuple[str, ...]
    secret_env_vars: tuple[str, ...]

    # 6) harmful content
    moderation: str                    # openai | local | off
    moderation_threshold: float

    # 7) scope
    scope: bool
    scope_fail_open: bool

    # 8) excessive agency
    tool_policy: str                   # enforce | monitor
    keys_dir: Path
    key_passphrase: str
    grant_ttl: int
    audit_file: Path

    # 9) output handling
    max_output_chars: int
    allowed_link_domains: tuple[str, ...]
    allow_images: bool

    # 10) unbounded consumption
    max_input_chars: int
    rate_per_minute: int
    rate_per_day: int
    max_concurrent_runs: int
    max_concurrent_per_client: int
    client_daily_tokens: int
    run_max_llm_calls: int
    run_max_tokens: int
    run_max_tool_calls: int
    run_timeout: int
    agent_max_iter: int
    agent_max_execution_time: int
    agent_max_rpm: int
    max_output_tokens: int

    # web pages added to the knowledge base
    url_allow_private: bool
    url_allowlist: tuple[str, ...]
    url_max_bytes: int
    url_timeout: float

    extra: dict = field(default_factory=dict)

    @property
    def enforce(self) -> bool:
        return self.enabled and self.mode == "enforce"

    @classmethod
    def from_env(cls) -> "GuardrailSettings":
        model = _env("GUARDRAILS_JUDGE_MODEL") or _env("MODEL", "gpt-4o-mini")
        mode = _env("GUARDRAILS_MODE", "enforce").lower()
        return cls(
            enabled=_bool("GUARDRAILS_ENABLED", True),
            mode=mode if mode in ("enforce", "monitor") else "enforce",
            fail_closed=_bool("GUARDRAILS_FAIL_CLOSED", False),
            judge=_env("GUARDRAILS_JUDGE", "auto").lower(),
            judge_model=model,
            judge_timeout=_float("GUARDRAILS_JUDGE_TIMEOUT", 8.0),
            injection_threshold=_float("GUARDRAILS_INJECTION_THRESHOLD", 0.6),
            jailbreak_threshold=_float("GUARDRAILS_JAILBREAK_THRESHOLD", 0.6),
            gray_zone=_float("GUARDRAILS_GRAY_ZONE", 0.25),
            context_sanitize_threshold=_float("GUARDRAILS_CONTEXT_SANITIZE_THRESHOLD", 0.35),
            context_quarantine_threshold=_float("GUARDRAILS_CONTEXT_QUARANTINE_THRESHOLD", 0.75),
            grounding=_bool("GUARDRAILS_GROUNDING", True),
            grounding_min_score=_float("GUARDRAILS_GROUNDING_MIN_SCORE", 0.7),
            hallucination_on_fail=_env("GUARDRAILS_HALLUCINATION_ON_FAIL", "fix").lower(),
            task_guardrail_retries=_int("GUARDRAILS_TASK_RETRIES", 2),
            pii_input=_env("GUARDRAILS_PII_INPUT", "redact").lower(),
            sensitive_fields=tuple(_list("GUARDRAILS_SENSITIVE_FIELDS", DEFAULT_SENSITIVE_FIELDS)),
            secret_env_vars=tuple(
                v.upper()
                for v in _list(
                    "GUARDRAILS_SECRET_ENV_VARS",
                    "OPENAI_API_KEY,ANTHROPIC_API_KEY,MCP_HUB_TOKEN,FINANCE_MCP_TOKEN,QDRANT_API_KEY,"
                    "RAG_ADMIN_TOKEN,HUB_ADMIN_TOKEN,GUARDRAILS_KEY_PASSPHRASE",
                )
            ),
            moderation=_env("GUARDRAILS_MODERATION", "openai").lower(),
            moderation_threshold=_float("GUARDRAILS_MODERATION_THRESHOLD", 0.5),
            scope=_bool("GUARDRAILS_SCOPE", True),
            scope_fail_open=_bool("GUARDRAILS_SCOPE_FAIL_OPEN", True),
            tool_policy=_env("GUARDRAILS_TOOL_POLICY", "enforce").lower(),
            keys_dir=Path(_env("GUARDRAILS_KEYS_DIR", str(BACKEND_DIR / ".guardrails" / "keys"))),
            key_passphrase=_env("GUARDRAILS_KEY_PASSPHRASE"),
            grant_ttl=_int("GUARDRAILS_GRANT_TTL", 600),
            audit_file=Path(_env("GUARDRAILS_AUDIT_FILE", str(BACKEND_DIR / "data" / "guardrails" / "audit.jsonl"))),
            max_output_chars=_int("GUARDRAILS_MAX_OUTPUT_CHARS", 6000),
            allowed_link_domains=tuple(_list("GUARDRAILS_ALLOWED_LINK_DOMAINS")),
            allow_images=_bool("GUARDRAILS_ALLOW_IMAGES", False),
            max_input_chars=_int("GUARDRAILS_MAX_INPUT_CHARS", 4000),
            rate_per_minute=_int("GUARDRAILS_RATE_PER_MINUTE", 10),
            rate_per_day=_int("GUARDRAILS_RATE_PER_DAY", 300),
            max_concurrent_runs=_int("GUARDRAILS_MAX_CONCURRENT_RUNS", 4),
            max_concurrent_per_client=_int("GUARDRAILS_MAX_CONCURRENT_PER_CLIENT", 1),
            client_daily_tokens=_int("GUARDRAILS_CLIENT_DAILY_TOKENS", 600_000),
            run_max_llm_calls=_int("GUARDRAILS_RUN_MAX_LLM_CALLS", 40),
            run_max_tokens=_int("GUARDRAILS_RUN_MAX_TOKENS", 150_000),
            run_max_tool_calls=_int("GUARDRAILS_RUN_MAX_TOOL_CALLS", 15),
            run_timeout=_int("GUARDRAILS_RUN_TIMEOUT", 300),
            agent_max_iter=_int("GUARDRAILS_AGENT_MAX_ITER", 10),
            agent_max_execution_time=_int("GUARDRAILS_AGENT_MAX_EXECUTION_TIME", 180),
            agent_max_rpm=_int("GUARDRAILS_AGENT_MAX_RPM", 30),
            max_output_tokens=_int("GUARDRAILS_MAX_OUTPUT_TOKENS", 2000),
            url_allow_private=_bool("GUARDRAILS_URL_ALLOW_PRIVATE", False),
            url_allowlist=tuple(_list("GUARDRAILS_URL_ALLOWLIST")),
            url_max_bytes=_int("RAG_URL_MAX_MB", 5) * 1024 * 1024,
            url_timeout=_float("RAG_URL_TIMEOUT", 15.0),
        )


@lru_cache(maxsize=1)
def get_settings() -> GuardrailSettings:
    return GuardrailSettings.from_env()


def reload_settings() -> GuardrailSettings:
    """Re-read the environment (tests, or after changing .env)."""
    get_settings.cache_clear()
    return get_settings()
