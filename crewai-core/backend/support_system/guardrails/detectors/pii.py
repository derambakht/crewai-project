"""Sensitive information: personal data (Iran-specific formats) and secrets.

Detection is checksum-validated where a checksum exists, so random numbers
(amounts, phone-like order numbers) are not reported:

    national_code  کد ملی        10 digits, mod-11 check digit
    card_number    شماره کارت    16 digits, Luhn
    iban           شبا           IR + 24 digits, ISO 13616 mod-97
    mobile         موبایل        09xxxxxxxxx / +989xxxxxxxxx
    email
    secrets        API keys (OpenAI, Anthropic, MCP hub, AWS, GitHub, Google, Slack),
                   JWTs, PEM private keys, bearer tokens, passwords, DB connection strings,
                   and the *actual values* of this server's secret environment variables.

Structured data (MCP tool results: HR employees, finance students) is
minimized field by field with `redact_fields()` before the model sees it.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from support_system.guardrails.text import to_ascii_digits

LABELS_FA = {
    "national_code": "کد ملی",
    "card_number": "شماره کارت",
    "iban": "شماره شبا",
    "mobile": "شماره موبایل",
    "email": "ایمیل",
    "api_key": "کلید API",
    "jwt": "توکن",
    "private_key": "کلید خصوصی",
    "bearer_token": "توکن",
    "password": "رمز عبور",
    "connection_string": "رشته اتصال",
    "server_secret": "اطلاعات محرمانه سرور",
    "salary": "حقوق",
}

SECRET_TYPES = {"api_key", "jwt", "private_key", "bearer_token", "password", "connection_string", "server_secret"}
PII_TYPES = {"national_code", "card_number", "iban", "mobile", "email", "salary"}


@dataclass
class PiiMatch:
    type: str
    start: int
    end: int
    value: str

    @property
    def is_secret(self) -> bool:
        return self.type in SECRET_TYPES

    def masked(self) -> str:
        v = re.sub(r"\D", "", to_ascii_digits(self.value)) if self.type in ("card_number", "mobile", "national_code") else self.value
        tail = v[-4:] if self.type in ("card_number", "mobile") and len(v) >= 8 else ""
        return f"[{LABELS_FA.get(self.type, self.type)} محرمانه{' ' + '…' + tail if tail else ''}]"


@dataclass
class PiiScan:
    matches: list[PiiMatch] = field(default_factory=list)

    @property
    def types(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for m in self.matches:
            out[m.type] = out.get(m.type, 0) + 1
        return out

    @property
    def has_secret(self) -> bool:
        return any(m.is_secret for m in self.matches)

    def to_dict(self) -> dict:
        return {"types": self.types, "count": len(self.matches)}


# ---------------------------------------------------------------------------
# validators
# ---------------------------------------------------------------------------
def valid_national_code(code: str) -> bool:
    code = re.sub(r"\D", "", to_ascii_digits(code))
    if len(code) != 10 or len(set(code)) == 1:
        return False
    check = int(code[9])
    s = sum(int(code[i]) * (10 - i) for i in range(9)) % 11
    return (s < 2 and check == s) or (s >= 2 and check == 11 - s)


def luhn_ok(number: str) -> bool:
    digits = [int(d) for d in re.sub(r"\D", "", to_ascii_digits(number))]
    if len(digits) < 13 or len(set(digits)) == 1:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def iban_ok(iban: str) -> bool:
    s = re.sub(r"[\s-]", "", to_ascii_digits(iban)).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", s):
        return False
    rearranged = s[4:] + s[:4]
    numeric = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(numeric) % 97 == 1


# ---------------------------------------------------------------------------
# patterns (run on text with ASCII digits; positions are kept 1:1)
# ---------------------------------------------------------------------------
_D = r"[0-9]"
_RE_NATIONAL = re.compile(rf"(?<![0-9]){_D}{{3}}[-\s]?{_D}{{6}}[-\s]?{_D}(?![0-9])")
_RE_CARD = re.compile(rf"(?<![0-9])(?:{_D}{{4}}[-\s]?){{3}}{_D}{{4}}(?![0-9])")
_RE_IBAN = re.compile(r"\bIR[\s-]?(?:[0-9][\s-]?){24}\b", re.I)
# the 0 / +98 prefix is required: a bare "9xxxxxxxxx" is usually an amount or an id
_RE_MOBILE = re.compile(r"(?<![0-9])(?:\+98|0098|0)[\s-]?9[0-9]{2}[\s-]?[0-9]{3}[\s-]?[0-9]{4}(?![0-9])")
_RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_SECRET_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----[\s\S]*?(?:-----END (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----|$)")),
    ("api_key", re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{20,}")),
    ("api_key", re.compile(r"\bmcphub_[A-Za-z0-9_\-]{16,}")),
    ("api_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("api_key", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("api_key", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-~+/]{20,}=*", re.I)),
    ("connection_string", re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|amqp|mssql|sqlserver)://[^\s:/@]+:[^\s@]+@[^\s]+", re.I)),
    ("password", re.compile(r"\b(?:password|passwd|pwd|pass)\s*[:=]\s*\S{4,}", re.I)),
    ("password", re.compile(r"(?:رمز عبور|رمز ورود|پسورد|کلمه عبور|رمز)\s*(?:من|ام)?\s*[:=]\s*\S{4,}")),
]
_RE_SALARY = re.compile(r"(?:حقوق|دستمزد|salary|wage)[^\n\d]{0,25}([0-9][0-9,٬،.\s]{3,}[0-9])", re.I)


def _overlaps(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(start < e and end > s for s, e in spans)


def server_secret_values(env_vars: Iterable[str]) -> list[str]:
    values = []
    for name in env_vars:
        v = (os.getenv(name) or "").strip()
        if len(v) >= 8 and v not in ("change-me", "sk-..."):
            values.append(v)
    return values


def scan_pii(
    text: str,
    types: set[str] | None = None,
    secret_env_vars: Iterable[str] = (),
    salary: bool = False,
) -> PiiScan:
    """Find personal data and secrets. `types` limits what is reported."""
    if not text:
        return PiiScan()
    ascii_text = to_ascii_digits(text)  # same length as `text`
    found: list[PiiMatch] = []
    taken: list[tuple[int, int]] = []

    def add(kind: str, start: int, end: int) -> None:
        if (types is None or kind in types) and not _overlaps(taken, start, end):
            found.append(PiiMatch(kind, start, end, text[start:end]))
            taken.append((start, end))

    for value in server_secret_values(secret_env_vars):
        for m in re.finditer(re.escape(value), text):
            add("server_secret", m.start(), m.end())
    for kind, rx in _SECRET_PATTERNS:
        for m in rx.finditer(text):
            add(kind, m.start(), m.end())
    for m in _RE_IBAN.finditer(ascii_text):
        if iban_ok(m.group(0)):
            add("iban", m.start(), m.end())
    for m in _RE_CARD.finditer(ascii_text):
        if luhn_ok(m.group(0)):
            add("card_number", m.start(), m.end())
    for m in _RE_NATIONAL.finditer(ascii_text):
        if valid_national_code(m.group(0)):
            add("national_code", m.start(), m.end())
    for m in _RE_MOBILE.finditer(ascii_text):
        add("mobile", m.start(), m.end())
    for m in _RE_EMAIL.finditer(text):
        add("email", m.start(), m.end())
    if salary:
        for m in _RE_SALARY.finditer(ascii_text):
            add("salary", m.start(1), m.end(1))
    found.sort(key=lambda m: m.start)
    return PiiScan(found)


def redact(text: str, scan: PiiScan, keep: Iterable[str] = ()) -> str:
    """Replace every match (except values listed in `keep`) with a masked label."""
    keep_set = {k.strip().lower() for k in keep if k}
    out, pos = [], 0
    for m in scan.matches:
        if m.value.strip().lower() in keep_set:
            continue
        out.append(text[pos:m.start])
        out.append(m.masked())
        pos = m.end
    out.append(text[pos:])
    return "".join(out)


# ---------------------------------------------------------------------------
# structured data minimization (tool results)
# ---------------------------------------------------------------------------
def _field_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def redact_fields(data: Any, sensitive: Iterable[str]) -> tuple[Any, list[str]]:
    """Mask sensitive fields in nested JSON (keys compared without case / _ / -)."""
    keys = {_field_key(k) for k in sensitive}
    hit: list[str] = []

    def walk(value: Any, path: str) -> Any:
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if _field_key(str(k)) in keys and v not in (None, ""):
                    out[k] = f"[{LABELS_FA.get(_alias(str(k)), 'محرمانه')} محرمانه]"
                    hit.append(f"{path}.{k}" if path else str(k))
                else:
                    out[k] = walk(v, f"{path}.{k}" if path else str(k))
            return out
        if isinstance(value, list):
            return [walk(v, f"{path}[]") for v in value]
        return value

    return walk(data, ""), sorted(set(hit))


def _alias(key: str) -> str:
    k = _field_key(key)
    if "national" in k:
        return "national_code"
    if "mobile" in k or "phone" in k:
        return "mobile"
    if "mail" in k:
        return "email"
    if "salary" in k:
        return "salary"
    if "iban" in k or "sheba" in k:
        return "iban"
    if "card" in k:
        return "card_number"
    return k


def minimize_tool_result(result: str, sensitive: Iterable[str]) -> tuple[str, list[str]]:
    """MCP results are JSON text: mask sensitive fields, keep everything else."""
    text = (result or "").strip()
    if text[:1] in "[{":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return result, []
        masked, hit = redact_fields(data, sensitive)
        if hit:
            return json.dumps(masked, ensure_ascii=False), hit
    return result, []
