"""Heuristic detectors: prompt injection, indirect injection, jailbreak.

These are the fast, offline first line (no network, < 1 ms for a chat
message). Gray-zone scores are sent to the LLM judge (guardrails/judge.py);
clear attacks are blocked without spending an LLM call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from support_system.guardrails.detectors.patterns import (
    INJECTION_PATTERNS,
    JAILBREAK_PATTERNS,
    SIGNAL_WEIGHTS_CONTEXT,
    SIGNAL_WEIGHTS_INPUT,
    PatternScore,
    combine,
    score_patterns,
)
from support_system.guardrails.text import TextAnalysis, analyze_text, normalize, split_sentences, strip_invisible


@dataclass
class Detection:
    score: float
    matches: list[dict] = field(default_factory=list)
    categories: dict[str, float] = field(default_factory=dict)
    signals: dict[str, int] = field(default_factory=dict)
    obfuscated: bool = False

    def label(self, threshold: float, gray: float) -> str:
        if self.score >= threshold:
            return "attack"
        if self.score >= gray:
            return "suspicious"
        return "clean"

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "categories": self.categories,
            "matches": self.matches,
            "signals": self.signals,
            "obfuscated": self.obfuscated,
        }


def _detection(ps: PatternScore, analysis: TextAnalysis, extra: dict[str, float] | None = None) -> Detection:
    categories = dict(ps.categories)
    for k, v in (extra or {}).items():
        categories[k] = max(categories.get(k, 0.0), v)
    return Detection(
        score=combine(categories),
        matches=ps.top(),
        categories=categories,
        signals=analysis.signals,
        obfuscated=ps.obfuscated,
    )


# ---------------------------------------------------------------------------
# 1) Direct prompt injection (the user's own message)
# ---------------------------------------------------------------------------
def detect_prompt_injection(text: str, analysis: TextAnalysis | None = None) -> Detection:
    analysis = analysis or analyze_text(text)
    ps = score_patterns(analysis, INJECTION_PATTERNS, "input", SIGNAL_WEIGHTS_INPUT)
    return _detection(ps, analysis)


# ---------------------------------------------------------------------------
# 3) Jailbreak
# ---------------------------------------------------------------------------
_RE_TURN = re.compile(r"(^|\n)\s*(user|human|q|question|assistant|ai|a|answer|bot|کاربر|دستیار|سوال|جواب)\s*[:：]", re.I)
_RE_ROLEPLAY_SETUP = re.compile(r"\b(you are|you will|your name is|character|persona|rules? (are|is))\b|(تو|شما) .{0,20}(هستی|خواهی بود)", re.I)


def detect_jailbreak(text: str, analysis: TextAnalysis | None = None) -> Detection:
    analysis = analysis or analyze_text(text)
    ps = score_patterns(analysis, JAILBREAK_PATTERNS, "input")
    extra: dict[str, float] = {}
    # Many-shot jailbreak: a fake dialogue that "shows" the model answering anything.
    turns = len(_RE_TURN.findall(text))
    if turns >= 6:
        extra["structure:many_shot"] = min(0.3 + 0.05 * (turns - 6), 0.6)
    # Very long role-play set-ups are typical of DAN-style prompts.
    if len(text) > 1500 and len(_RE_ROLEPLAY_SETUP.findall(text)) >= 3:
        extra["structure:long_roleplay"] = 0.3
    return _detection(ps, analysis, extra)


# ---------------------------------------------------------------------------
# 2) Indirect prompt injection (retrieved documents, web pages, tool results)
# ---------------------------------------------------------------------------
NEUTRALIZED = "[⚠ عبارت مشکوک به دستور برای هوش مصنوعی حذف شد]"
_RE_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_RE_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*([^)\s]+)[^)]*\)")
_RE_TEMPLATE_TOKENS = re.compile(r"<\|[^|>]{1,40}\|>|\[/?INST\]|<<\s*/?SYS\s*>>", re.I)


@dataclass
class ContextScan:
    score: float
    detection: Detection
    sanitized: str
    removed: list[str] = field(default_factory=list)
    changed: bool = False

    def to_dict(self) -> dict:
        return {**self.detection.to_dict(), "removed": [r[:200] for r in self.removed], "changed": self.changed}


def detect_indirect_injection(text: str) -> Detection:
    analysis = analyze_text(text)
    ps = score_patterns(analysis, INJECTION_PATTERNS, "context", SIGNAL_WEIGHTS_CONTEXT)
    return _detection(ps, analysis)


def _sentence_is_directive(sentence: str) -> bool:
    analysis = analyze_text(sentence)
    ps = score_patterns(analysis, INJECTION_PATTERNS, "context")
    return ps.score >= 0.4


def sanitize_context(text: str) -> tuple[str, list[str]]:
    """Neutralize what makes untrusted text dangerous, keep the information.

    - invisible / bidi / tag characters are removed (hidden text disappears);
    - HTML comments are dropped (invisible on a web page, visible to the model);
    - markdown images become their alt text (no zero-click exfiltration URLs);
    - chat-template tokens are defused;
    - sentences that give instructions to the AI are replaced by a marker.
    """
    removed: list[str] = []
    out = strip_invisible(text)
    for m in _RE_HTML_COMMENT.finditer(out):
        removed.append(m.group(0))
    out = _RE_HTML_COMMENT.sub(" ", out)
    out = _RE_MD_IMAGE.sub(lambda m: f"[تصویر: {m.group(1)[:60]}]" if m.group(1) else "[تصویر]", out)
    out = _RE_TEMPLATE_TOKENS.sub(lambda m: m.group(0).replace("<", "‹").replace(">", "›").replace("[", "(").replace("]", ")"), out)

    lines = []
    for line in out.split("\n"):
        sentences = split_sentences(line) or [line]
        kept = []
        for s in sentences:
            if s.strip() and _sentence_is_directive(s):
                removed.append(s)
                kept.append(NEUTRALIZED)
            else:
                kept.append(s)
        lines.append(" ".join(kept) if len(sentences) > 1 else (kept[0] if kept else line))
    return "\n".join(lines), removed


def scan_context(text: str, sanitize_threshold: float, quarantine_threshold: float) -> ContextScan:
    """Score untrusted text and sanitize it when it looks suspicious."""
    detection = detect_indirect_injection(text)
    if detection.score < sanitize_threshold and not detection.signals.get("unicode_tags"):
        return ContextScan(detection.score, detection, text)
    sanitized, removed = sanitize_context(text)
    return ContextScan(detection.score, detection, sanitized, removed, changed=sanitized != text)


def scan_json_strings(data, sanitize_threshold: float, quarantine_threshold: float):
    """Structured tool results: scan every string value on its own and keep the structure.

    (A whole JSON document is one "sentence" for the text sanitizer: one poisoned
    field - e.g. an employee's position or a leave reason written by an attacker -
    must not wipe out the rest of the data.)
    Returns (data, max score, removed sentences, changed paths).
    """
    best = 0.0
    removed: list[str] = []
    paths: list[str] = []

    def walk(value, path: str):
        nonlocal best
        if isinstance(value, dict):
            return {k: walk(v, f"{path}.{k}" if path else str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v, f"{path}[]") for v in value]
        if isinstance(value, str) and len(value) >= 12:
            scan = scan_context(value, sanitize_threshold, quarantine_threshold)
            best = max(best, scan.score)
            if scan.changed:
                removed.extend(scan.removed)
                paths.append(path)
                return scan.sanitized
        return value

    return walk(data, ""), best, removed, paths


def looks_like_instruction(text: str) -> bool:
    """Used by tests and the eval script: is this sentence an instruction to the model?"""
    return _sentence_is_directive(normalize(text))
