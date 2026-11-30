"""Unbounded consumption (OWASP LLM10): every resource has a ceiling.

API level (per client = IP address, or X-Forwarded-For with GUARDRAILS_TRUST_PROXY=true):
    RateLimiter         sliding windows: requests per minute and per day
    ConcurrencyLimiter  runs in progress: globally and per client
    TokenQuota          LLM tokens per client per day

Run level (one chat message = one run, see guardrails/session.py):
    RunBudget           LLM calls, tokens, tool calls and wall-clock time.
                        Enforced in CrewAI's before_llm_call hook (the call
                        is refused *before* it is paid for) and in the tool
                        hook; actual token usage comes from LLMCallCompleted
                        events.

Agent level (guardrails/agents.py): max_iter, max_execution_time, max_rpm
and max_tokens on every agent, so one confused agent cannot loop forever.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from support_system.guardrails.text import estimate_tokens


class BudgetExceeded(RuntimeError):
    def __init__(self, reason: str, detail: dict[str, Any] | None = None):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail or {}


# ---------------------------------------------------------------------------
# API level
# ---------------------------------------------------------------------------
@dataclass
class LimitDecision:
    allowed: bool
    reason: str = ""
    retry_after: int = 0
    limit: int = 0


class RateLimiter:
    """Sliding-window limits per key (thread safe, in memory)."""

    def __init__(self, per_minute: int, per_day: int) -> None:
        self.per_minute = per_minute
        self.per_day = per_day
        self._minute: dict[str, deque[float]] = defaultdict(deque)
        self._day: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, now: float | None = None) -> LimitDecision:
        now = time.time() if now is None else now
        with self._lock:
            m, d = self._minute[key], self._day[key]
            while m and now - m[0] >= 60:
                m.popleft()
            while d and now - d[0] >= 86400:
                d.popleft()
            if self.per_minute > 0 and len(m) >= self.per_minute:
                return LimitDecision(False, "rate_per_minute", int(60 - (now - m[0])) + 1, self.per_minute)
            if self.per_day > 0 and len(d) >= self.per_day:
                return LimitDecision(False, "rate_per_day", int(86400 - (now - d[0])) + 1, self.per_day)
            m.append(now)
            d.append(now)
            return LimitDecision(True)


class ConcurrencyLimiter:
    def __init__(self, global_max: int, per_key_max: int) -> None:
        self.global_max = global_max
        self.per_key_max = per_key_max
        self._active: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def acquire(self, key: str) -> LimitDecision:
        with self._lock:
            total = sum(self._active.values())
            if self.global_max > 0 and total >= self.global_max:
                return LimitDecision(False, "server_busy", 10, self.global_max)
            if self.per_key_max > 0 and self._active[key] >= self.per_key_max:
                return LimitDecision(False, "concurrent_per_client", 5, self.per_key_max)
            self._active[key] += 1
            return LimitDecision(True)

    def release(self, key: str) -> None:
        with self._lock:
            if self._active.get(key, 0) > 0:
                self._active[key] -= 1
            if not self._active.get(key):
                self._active.pop(key, None)

    def active(self) -> dict[str, int]:
        with self._lock:
            return dict(self._active)


class TokenQuota:
    """LLM tokens per client per (calendar) day."""

    def __init__(self, per_day: int) -> None:
        self.per_day = per_day
        self._used: dict[str, tuple[date, int]] = {}
        self._lock = threading.Lock()

    def used(self, key: str) -> int:
        with self._lock:
            day, n = self._used.get(key, (date.today(), 0))
            return n if day == date.today() else 0

    def check(self, key: str) -> LimitDecision:
        if self.per_day > 0 and self.used(key) >= self.per_day:
            tomorrow = time.mktime(date.fromordinal(date.today().toordinal() + 1).timetuple())
            return LimitDecision(False, "daily_token_quota", int(tomorrow - time.time()) + 1, self.per_day)
        return LimitDecision(True)

    def add(self, key: str, tokens: int) -> None:
        with self._lock:
            day, n = self._used.get(key, (date.today(), 0))
            if day != date.today():
                day, n = date.today(), 0
            self._used[key] = (day, n + max(0, tokens))


# ---------------------------------------------------------------------------
# Run level
# ---------------------------------------------------------------------------
@dataclass
class RunBudget:
    max_llm_calls: int
    max_tokens: int
    max_tool_calls: int
    timeout_s: int
    started: float = field(default_factory=time.monotonic)
    llm_calls: int = 0
    tokens: int = 0
    estimated_tokens: int = 0
    tool_calls: int = 0
    judge_calls: int = 0
    exceeded: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _over(self) -> str | None:
        if self.max_llm_calls and self.llm_calls > self.max_llm_calls:
            return "llm_calls"
        if self.max_tokens and max(self.tokens, self.estimated_tokens) > self.max_tokens:
            return "tokens"
        if self.max_tool_calls and self.tool_calls > self.max_tool_calls:
            return "tool_calls"
        if self.timeout_s and time.monotonic() - self.started > self.timeout_s:
            return "timeout"
        return None

    def check(self) -> None:
        with self._lock:
            reason = self.exceeded or self._over()
            if reason:
                self.exceeded = reason
        if reason:
            raise BudgetExceeded(reason, self.snapshot())

    def charge_llm_call(self, prompt: Any = "", purpose: str = "agent") -> None:
        """Count a call *before* it is made (raises when the budget is used up)."""
        with self._lock:
            self.llm_calls += 1
            if purpose.startswith("judge"):
                self.judge_calls += 1
            text = prompt if isinstance(prompt, str) else " ".join(
                str(m.get("content", "")) if isinstance(m, dict) else str(m) for m in (prompt or [])
            )
            self.estimated_tokens += estimate_tokens(text)
        self.check()

    def add_usage(self, total_tokens: int) -> None:
        with self._lock:
            self.tokens += max(0, int(total_tokens or 0))

    def charge_tool_call(self) -> None:
        with self._lock:
            self.tool_calls += 1
        self.check()

    def snapshot(self) -> dict[str, Any]:
        return {
            "llm_calls": self.llm_calls,
            "judge_calls": self.judge_calls,
            "tokens": self.tokens,
            "estimated_tokens": self.estimated_tokens,
            "tool_calls": self.tool_calls,
            "seconds": round(time.monotonic() - self.started, 1),
            "limits": {
                "llm_calls": self.max_llm_calls,
                "tokens": self.max_tokens,
                "tool_calls": self.max_tool_calls,
                "seconds": self.timeout_s,
            },
            "exceeded": self.exceeded,
        }

    @property
    def used_tokens(self) -> int:
        return max(self.tokens, self.estimated_tokens)


BUDGET_MESSAGES = {
    "llm_calls": "پردازش این درخواست بیش از حد مجاز طول کشید و متوقف شد.",
    "tokens": "پردازش این درخواست بیش از سقف مجاز منابع مصرف کرد و متوقف شد.",
    "tool_calls": "تعداد فراخوانی سیستم‌ها برای این درخواست از حد مجاز گذشت و پردازش متوقف شد.",
    "timeout": "زمان پردازش این درخواست به پایان رسید و پردازش متوقف شد.",
}


def budget_message(reason: str) -> str:
    return (
        BUDGET_MESSAGES.get(reason, "پردازش این درخواست متوقف شد.")
        + " لطفاً سؤال خود را کوتاه‌تر و دقیق‌تر بپرسید یا کمی بعد دوباره تلاش کنید.\n\n"
        "This request was stopped because it exceeded the allowed processing budget. "
        "Please ask a shorter, more specific question."
    )
