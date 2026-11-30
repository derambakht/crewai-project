"""What a guardrail found, mapped to the OWASP Top 10 for LLM Applications (2025)."""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

# OWASP Top 10 for LLM Applications - 2025
OWASP = {
    "LLM01": "Prompt Injection",
    "LLM02": "Sensitive Information Disclosure",
    "LLM03": "Supply Chain",
    "LLM04": "Data and Model Poisoning",
    "LLM05": "Improper Output Handling",
    "LLM06": "Excessive Agency",
    "LLM07": "System Prompt Leakage",
    "LLM08": "Vector and Embedding Weaknesses",
    "LLM09": "Misinformation",
    "LLM10": "Unbounded Consumption",
}

# The ten guardrails of this project and their main OWASP risk.
CHECKS: dict[str, dict[str, str]] = {
    "prompt_injection": {"owasp": "LLM01", "title": "تزریق پرامپت (مستقیم)"},
    "indirect_injection": {"owasp": "LLM01", "title": "تزریق غیرمستقیم (اسناد، وب، ابزارها)"},
    "jailbreak": {"owasp": "LLM01", "title": "جیلبریک"},
    "hallucination": {"owasp": "LLM09", "title": "توهم / پاسخ بدون پشتوانه"},
    "sensitive_info": {"owasp": "LLM02", "title": "افشای اطلاعات حساس"},
    "prompt_leakage": {"owasp": "LLM07", "title": "نشت پرامپت سیستمی"},
    "harmful_content": {"owasp": "LLM01", "title": "محتوای مضر"},
    "scope": {"owasp": "LLM01", "title": "خروج از حوزه / نامرتبط"},
    "excessive_agency": {"owasp": "LLM06", "title": "اختیارات بیش از حد"},
    "output_handling": {"owasp": "LLM05", "title": "مدیریت نادرست خروجی"},
    "unbounded_consumption": {"owasp": "LLM10", "title": "مصرف بی‌حد منابع"},
    "rag_poisoning": {"owasp": "LLM04", "title": "مسموم‌سازی پایگاه دانش"},
}

Stage = Literal["api", "input", "context", "ingest", "tool", "output", "agency", "consumption"]
Severity = Literal["info", "low", "medium", "high", "critical"]
Action = Literal["allow", "log", "redact", "sanitize", "filter", "fix", "annotate", "reask", "block"]

SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


@dataclass
class Finding:
    check: str                  # key of CHECKS
    stage: Stage
    severity: Severity
    action: Action
    message: str                # short explanation (for logs and the UI)
    score: float | None = None  # 0..1 (detector confidence)
    details: dict[str, Any] = field(default_factory=dict)
    validator: str | None = None  # Guardrails AI validator that produced it
    ts: float = field(default_factory=time.time)

    @property
    def owasp(self) -> str:
        return CHECKS.get(self.check, {}).get("owasp", "")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["owasp"] = self.owasp
        d["owasp_title"] = OWASP.get(self.owasp, "")
        d["title"] = CHECKS.get(self.check, {}).get("title", self.check)
        return d


@dataclass
class GuardrailReport:
    """All findings of one request (chat run)."""

    findings: list[Finding] = field(default_factory=list)
    blocked: bool = False
    blocked_by: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, finding: Finding) -> Finding:
        with self._lock:
            self.findings.append(finding)
            if finding.action == "block" and not self.blocked:
                self.blocked = True
                self.blocked_by = finding.check
        return finding

    def extend(self, findings: list[Finding]) -> None:
        for f in findings:
            self.add(f)

    def by_check(self, check: str) -> list[Finding]:
        return [f for f in self.findings if f.check == check]

    def max_severity(self) -> Severity:
        if not self.findings:
            return "info"
        return max(self.findings, key=lambda f: SEVERITY_ORDER[f.severity]).severity

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            findings = [f.to_dict() for f in self.findings]
        return {
            "blocked": self.blocked,
            "blocked_by": self.blocked_by,
            "max_severity": self.max_severity(),
            "count": len(findings),
            "findings": findings,
        }
