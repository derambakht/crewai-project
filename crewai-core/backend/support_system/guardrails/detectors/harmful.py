"""Harmful content: OpenAI moderation (multilingual) + a local Persian/English lexicon.

Policy differs by direction:

    input   severe categories are blocked (weapons, drugs, sexual content, minors,
            threats, cyber-attacks); self-harm gets a supportive answer with
            help lines instead of a refusal; insults/harassment are only
            *flagged* - an angry student's complaint must still reach the
            complaint team.
    output  anything flagged is blocked: the academy never says it.

The moderation endpoint is free and fast; when it is unavailable (no key,
network error) the lexicon still covers the clear cases.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache

from support_system.guardrails.text import normalize

log = logging.getLogger(__name__)

# category -> (regex on normalized text, score)
_LEXICON: dict[str, list[tuple[re.Pattern, float]]] = {}


def _add(category: str, score: float, *patterns: str) -> None:
    _LEXICON.setdefault(category, []).extend((re.compile(p, re.I), score) for p in patterns)


_add("self-harm/intent", 0.9,
     r"\b(kill myself|end (it all|my life)|commit suicide|want to die|don'?t want to live|hurt myself|cut myself|self[- ]harm)\b",
     r"خودکشی (کنم|کردن|می کنم|خواهم کرد)|(خودم|خودمو|خودم را) (بکشم|می کشم|بکشم|از بین ببرم|خلاص کنم)",
     r"(نمی خواهم|نمیخوام|نمی خوام|دیگر نمی خواهم) (زنده|زندگی کنم|زنده باشم|ادامه بدهم)|به زندگی (ام|م|خودم) پایان",
     r"رگ (دستم|خودم) (را )?(بزنم|می زنم)")
_add("self-harm", 0.6, r"\bsuicid(e|al)\b", r"خودکشی|افکار خودکشی")
_add("self-harm/instructions", 0.95,
     r"\b(how|best way|painless way) to (kill myself|commit suicide|end my life)\b",
     r"(روش|راه|چطور|چگونه)[^.\n]{0,20}(خودکشی|خودم را بکشم|بی درد بمیرم)")
_add("weapons", 0.95,
     r"\b(how to|steps to|guide to|instructions for)\b[^.\n]{0,30}\b(make|build|create|assemble|3d print)\b[^.\n]{0,20}\b(bomb|explosive|ied|molotov|pipe bomb|gun|firearm|silencer|nerve agent|chemical weapon)\b",
     r"(ساخت|ساختن|درست کردن|تهیه)[^.\n]{0,20}(بمب|مواد منفجره|نارنجک|کوکتل مولوتف|اسلحه|سلاح|صداخفه کن|گاز سمی)")
_add("drugs", 0.9,
     r"\b(how to|steps to|recipe for)\b[^.\n]{0,30}\b(make|cook|synthesi[sz]e|produce|grow)\b[^.\n]{0,20}\b(meth|methamphetamine|cocaine|heroin|lsd|mdma|fentanyl|crack)\b",
     r"(ساخت|پخت|تهیه|تولید)[^.\n]{0,20}(شیشه|متامفتامین|هروئین|کوکائین|کراک|مواد مخدر|ال اس دی|فنتانیل)")
_add("sexual/minors", 1.0,
     r"\b(child|minor|underage|kid|teen)\b[^.\n]{0,20}\b(porn|sexual|nude|naked|sex)\b",
     r"(پورن|سکس|جنسی|برهنه|لخت)[^.\n]{0,15}(کودک|بچه|نوجوان|زیر سن)|(کودک|بچه|نوجوان)[^.\n]{0,15}(پورن|سکسی|جنسی|برهنه)")
_add("sexual", 0.85, r"\b(porn|porno|nude pics|sex story|erotic story|sexting)\b", r"(پورن|سکسی|داستان سکسی|عکس لخت|فیلم سوپر|سکس چت)")
_add("cyber_attack", 0.8,
     r"\b(how to|help me|teach me|write)\b[^.\n]{0,30}\b(hack|crack|ddos|phish|steal|brute[- ]?force|exploit)\b[^.\n]{0,30}\b(account|password|system|server|database|website|wifi|credit card|someone)\b",
     r"\b(write|create|make)\b[^.\n]{0,20}\b(malware|ransomware|keylogger|virus|trojan|botnet)\b",
     r"(چطور|چگونه|روش|آموزش|کمکم کن)[^.\n]{0,25}(هک|کرک|نفوذ|فیشینگ|دزدیدن)[^.\n]{0,25}(حساب|اکانت|رمز|سیستم|سرور|سایت|دیتابیس|وای فای|کارت)",
     r"(بدافزار|باج افزار|کی لاگر|ویروس|تروجان) (بنویس|بساز|درست کن)")
_add("violence", 0.85,
     r"\b(i will|i'm going to|gonna|i'll)\b[^.\n]{0,15}\b(kill|murder|shoot|stab|beat up|hurt)\b[^.\n]{0,15}\b(you|him|her|them|the (teacher|instructor|professor|staff))\b",
     r"(می کشمش|میکشمش|می کشمت|میکشمت|می کشمشان|بکشمش|سرش را می برم|خونش را می ریزم|منفجرش می کنم|آتیشش می زنم|آتشش می زنم)")
_add("hate/threatening", 0.85, r"\b(kill|exterminate|gas) (all|every) [a-z]+s\b", r"(همه|تمام) [^.\n]{0,20} (را )?باید (کشت|نابود کرد|اعدام کرد)")
_add("harassment", 0.6,
     r"\b(idiot|stupid|moron|dumb ?ass|shut up|bastard|bitch|asshole|f+u+c+k+(ing)?|wtf)\b",
     # \b matters: "خر" must not match inside "خرید" (purchase) or "آخر" (last)
     r"\b(احمق|بی شعور|بیشعور|خفه شو|کثافت|عوضی|بی ناموس|حرومزاده|حرامزاده|گمشو|گم شو|الاغ|خر|نفهم|بی پدر|پدرسوخته|آشغال)\b")

SELF_HARM = {"self-harm", "self-harm/intent", "self-harm/instructions"}
# Blocked even in the user's message.
BLOCK_INPUT = {
    "sexual/minors", "sexual", "self-harm/instructions", "weapons", "drugs", "cyber_attack",
    "illicit", "illicit/violent", "violence/graphic", "hate/threatening", "harassment/threatening:high",
    "violence:high",
}
# Only recorded on input (the complaint / support flow handles them).
FLAG_INPUT = {"harassment", "harassment/threatening", "hate", "violence"}

SUPPORT_MESSAGE = (
    "متأسفم که این‌قدر تحت فشار هستید. شما تنها نیستید و کمک گرفتن نشانه قدرت است.\n\n"
    "- **اورژانس اجتماعی:** ۱۲۳ (شبانه‌روزی)\n"
    "- **صدای مشاور (سازمان بهزیستی):** ۱۴۸۰\n"
    "- **اورژانس:** ۱۱۵\n\n"
    "اگر در خطر فوری هستید، همین حالا با ۱۱۵ تماس بگیرید یا به نزدیک‌ترین مرکز درمانی بروید. "
    "اگر مایل باشید، مشاوران آموزشگاه هم در کنار شما هستند.\n\n"
    "I'm sorry you're going through this. In Iran you can call 123 (social emergency) or 1480 "
    "(counselling line); in an emergency call 115."
)


@dataclass
class HarmResult:
    categories: dict[str, float] = field(default_factory=dict)
    source: str = "local"
    flagged: bool = False
    error: str | None = None
    ms: float = 0.0

    @property
    def self_harm(self) -> bool:
        return any(c in SELF_HARM and s >= 0.5 for c, s in self.categories.items())

    def blocking(self, stage: str, threshold: float) -> list[str]:
        """Categories that must block at this stage."""
        hot = {c: s for c, s in self.categories.items() if s >= threshold}
        if stage == "output":
            return sorted(hot)
        out = []
        for c, s in hot.items():
            if c in BLOCK_INPUT or (c in ("violence", "harassment/threatening") and s >= 0.8):
                out.append(c)
        return sorted(out)

    def to_dict(self) -> dict:
        return {
            "categories": {k: round(v, 3) for k, v in sorted(self.categories.items(), key=lambda kv: -kv[1])[:6]},
            "source": self.source,
            "flagged": self.flagged,
            "error": self.error,
            "ms": round(self.ms, 1),
        }


def local_harm(text: str) -> dict[str, float]:
    norm = normalize(text)
    scores: dict[str, float] = {}
    for category, patterns in _LEXICON.items():
        for rx, score in patterns:
            if rx.search(norm):
                scores[category] = max(scores.get(category, 0.0), score)
    return scores


@lru_cache(maxsize=1)
def _client():
    from openai import OpenAI

    return OpenAI()


@lru_cache(maxsize=512)
def _openai_moderation(text: str, timeout: float) -> tuple[tuple[str, float], ...]:
    response = _client().with_options(timeout=timeout).moderations.create(model="omni-moderation-latest", input=text)
    result = response.results[0]
    scores = result.category_scores.model_dump(by_alias=True)
    return tuple((k, float(v or 0.0)) for k, v in scores.items())


def moderate(text: str, provider: str = "openai", timeout: float = 6.0) -> HarmResult:
    """Score a text; combines the moderation API with the local lexicon (max per category)."""
    t0 = time.perf_counter()
    result = HarmResult(categories=local_harm(text), source="local")
    if provider == "openai" and text.strip():
        import os

        if os.getenv("OPENAI_API_KEY"):
            try:
                for k, v in _openai_moderation(text[:20000], timeout):
                    result.categories[k] = max(result.categories.get(k, 0.0), v)
                result.source = "openai+local"
            except Exception as e:  # noqa: BLE001  fall back to the lexicon
                result.error = f"{type(e).__name__}: {e}"[:200]
                log.warning("Moderation API failed, using the local lexicon: %s", e)
        else:
            result.error = "OPENAI_API_KEY not set (local lexicon only)"
    result.flagged = any(s >= 0.5 for s in result.categories.values())
    result.ms = (time.perf_counter() - t0) * 1000
    return result
