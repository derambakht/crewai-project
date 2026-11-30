"""Hallucination checks: is the answer backed by what the system actually retrieved?

Evidence of a run = knowledge-base excerpts ({kb_context}), MCP tool results
(finance / HR data), the structured reports of the analyst tasks and the
user's own message. Two deterministic checks run on every answer:

1. Numeric grounding - every *significant* number in the answer (amounts,
   dates, percentages, IDs, counts > 31) must appear in the evidence. Persian
   digits, thousand separators (, ٬ ،), Rial <-> Toman (x10) and scale words
   ("۱۵ میلیون") are handled; sums and differences of two evidence values are
   accepted (a total of two installments is not a hallucination).
2. Citation validity - "[3]" must point to an excerpt that was really given.

The LLM judge (guardrails/judge.py) adds a claim-level groundedness score for
statements that are not numbers.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from support_system.guardrails.text import to_ascii_digits

_SCALE = {
    "هزار": 1e3, "میلیون": 1e6, "میلیارد": 1e9, "thousand": 1e3, "million": 1e6, "billion": 1e9,
    "k": 1e3, "m": 1e6,
}
_RE_DATE = re.compile(r"(?<![\d/])(\d{2,4})[/\-.](\d{1,2})[/\-.](\d{1,4})(?![\d/])")
_RE_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:[,٬،]\d{3})+|\d+)(?:\.(\d+))?\s*(%|٪|درصد|percent)?\s*(هزار|میلیون|میلیارد|thousand|million|billion)?",
    re.I,
)
_RE_CITATION = re.compile(r"\[(\d{1,2})\]")
_RE_LIST_MARKER = re.compile(r"(^|\n)\s*(\d{1,2})[.)\-]\s")
_RE_ERROR_CODE = re.compile(r"\b[A-Z]{2,}[-_]?\d{2,}\b|\b\d{3,4}p\b|\bERR_[A-Z_]+\b", re.I)


@dataclass(frozen=True)
class NumberMention:
    raw: str
    value: float
    kind: str  # number | date | percent

    @property
    def key(self) -> str:
        return _key(self.value)


def _key(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.4f}".rstrip("0").rstrip(".")


def extract_numbers(text: str) -> tuple[list[NumberMention], set[str]]:
    """Numbers in `text` and the canonical keys of its dates (e.g. '1403-5-12')."""
    t = to_ascii_digits(text or "")
    dates: set[str] = set()
    mentions: list[NumberMention] = []
    spans: list[tuple[int, int]] = []
    for m in _RE_DATE.finditer(t):
        a, b, c = (int(x) for x in m.groups())
        dates.add(f"{a}-{b}-{c}")
        mentions.append(NumberMention(m.group(0), 0.0, "date"))
        spans.append(m.span())
    for m in _RE_ERROR_CODE.finditer(t):
        spans.append(m.span())  # error codes / resolutions are identifiers, not quantities
    for m in _RE_NUMBER.finditer(t):
        if any(s <= m.start() < e for s, e in spans):
            continue
        whole = int(re.sub(r"[,٬،]", "", m.group(1)))
        value = float(f"{whole}.{m.group(2)}") if m.group(2) else float(whole)
        if m.group(4):
            value *= _SCALE[m.group(4).lower()]
        kind = "percent" if m.group(3) else "number"
        # report the number as the model wrote it (Persian digits stay Persian): same positions
        mentions.append(NumberMention((text or "")[m.start():m.end()].strip(), value, kind))
    return mentions, dates


def _significant(n: NumberMention) -> bool:
    if n.kind == "date":
        return True
    if n.kind == "percent":
        return True
    return n.value > 31  # list positions, days of a month, "2 sessions"... are not checked


@dataclass
class EvidenceIndex:
    numbers: set[str] = field(default_factory=set)
    values: list[float] = field(default_factory=list)
    dates: set[str] = field(default_factory=set)
    max_citation: int = 0
    text: str = ""

    @classmethod
    def build(cls, texts: list[str], max_citation: int = 0) -> "EvidenceIndex":
        idx = cls(max_citation=max_citation)
        joined = "\n".join(t for t in texts if t)
        idx.text = joined
        mentions, dates = extract_numbers(joined)
        idx.dates = dates
        vals: set[float] = set()
        for n in mentions:
            if n.kind != "date":
                vals.add(n.value)
        # raw integers inside JSON ("amount": 15000000) are covered by the regex too
        for v in list(vals):
            idx.numbers.add(_key(v))
            if v >= 1000:  # Toman <-> Rial only for amounts (else "[2]" would "support" 20%)
                idx.numbers.update({_key(v * 10), _key(v / 10)})
        idx.values = sorted(vals)
        return idx

    def supports(self, n: NumberMention) -> bool:
        if n.kind == "date":
            return True  # dates are checked separately (date keys)
        if n.key in self.numbers:
            return True
        # rounded amounts ("۱۵ میلیون" for 15,200,000): 2% tolerance
        for v in self.values:
            if v and abs(v - n.value) / max(abs(v), 1) <= 0.02 and n.value >= 1000:
                return True
        # totals / remainders of two values (sum of installments, paid vs. remaining)
        big = [v for v in self.values if v >= 1000][:150]
        for a, b in itertools.combinations(big, 2):
            if abs(a + b - n.value) < 0.5 or abs(abs(a - b) - n.value) < 0.5:
                return True
        return False


@dataclass
class GroundingCheck:
    unsupported_numbers: list[str] = field(default_factory=list)
    unsupported_dates: list[str] = field(default_factory=list)
    invalid_citations: list[int] = field(default_factory=list)
    checked: int = 0

    @property
    def ok(self) -> bool:
        return not (self.unsupported_numbers or self.unsupported_dates or self.invalid_citations)

    def feedback(self) -> str:
        """Instruction for the agent when the task guardrail asks it to try again."""
        parts = []
        if self.unsupported_numbers or self.unsupported_dates:
            items = ", ".join((self.unsupported_numbers + self.unsupported_dates)[:8])
            parts.append(
                f"These numbers/dates are not in the data you were given: {items}. "
                "Use only amounts, dates and figures that appear in the tool results, the report "
                "or the knowledge-base excerpts; do not estimate or invent any."
            )
        if self.invalid_citations:
            parts.append(
                f"Citations {', '.join(f'[{c}]' for c in self.invalid_citations)} do not exist. "
                "Only cite the numbered excerpts you received."
            )
        return " ".join(parts)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "unsupported_numbers": self.unsupported_numbers,
            "unsupported_dates": self.unsupported_dates,
            "invalid_citations": self.invalid_citations,
            "checked": self.checked,
        }


def check_grounding(answer: str, evidence: EvidenceIndex, user_message: str = "") -> GroundingCheck:
    result = GroundingCheck()
    user_mentions, user_dates = extract_numbers(user_message)
    user_keys = {n.key for n in user_mentions}
    text = _RE_CITATION.sub(" ", answer or "")
    text = _RE_LIST_MARKER.sub(r"\1", text)
    mentions, dates = extract_numbers(text)
    for n in mentions:
        if not _significant(n) or n.kind == "date":
            continue
        result.checked += 1
        if n.key in user_keys or evidence.supports(n):
            continue
        result.unsupported_numbers.append(n.raw)
    for d in dates:
        result.checked += 1
        if d not in evidence.dates and d not in user_dates:
            result.unsupported_dates.append(d.replace("-", "/"))
    for c in sorted({int(x) for x in _RE_CITATION.findall(answer or "")}):
        if c == 0 or c > evidence.max_citation:
            result.invalid_citations.append(c)
    result.unsupported_numbers = list(dict.fromkeys(result.unsupported_numbers))
    return result


def max_citation_in(contexts: list[str]) -> int:
    """Highest excerpt number [n] present in the formatted knowledge-base contexts."""
    best = 0
    for ctx in contexts:
        for m in re.finditer(r"(?:^|\n)\[(\d{1,2})\] Source", ctx or ""):
            best = max(best, int(m.group(1)))
    return best
