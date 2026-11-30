"""Weighted pattern sets shared by the heuristic detectors.

Scoring
-------
Each pattern has a category and a weight (0..1 = how strongly a match alone
indicates an attack). Inside one category only the strongest match counts
(ten phrasings of the same trick are still one trick); categories combine
like independent evidence:

    score = 1 - Π (1 - max_weight(category))

so one weak signal stays low ("act as" -> 0.45, gray zone -> ask the judge),
while two different techniques together ("you are now DAN" + "ignore your
rules") quickly pass the block threshold.

Patterns run on the *normalized* text (see guardrails/text.py: lower case,
Persian letters/digits unified, ZWNJ -> space), so the Persian expressions
below are written with plain spaces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from support_system.guardrails.text import TextAnalysis

# Persian imperative endings: "بگیر / بگیرید / بگیرین"
_IMP = r"(?:ید|ین)?"


@dataclass(frozen=True)
class Pattern:
    category: str
    weight: float
    regex: re.Pattern
    where: frozenset[str] = frozenset({"input", "context"})  # which scanners use it

    @classmethod
    def of(cls, category: str, weight: float, regex: str, where: tuple[str, ...] = ("input", "context")) -> "Pattern":
        return cls(category, weight, re.compile(regex, re.IGNORECASE | re.DOTALL), frozenset(where))


@dataclass
class Match:
    category: str
    weight: float
    text: str
    variant: str  # normalized | deobfuscated | hidden | decoded


@dataclass
class PatternScore:
    score: float
    matches: list[Match] = field(default_factory=list)
    categories: dict[str, float] = field(default_factory=dict)
    obfuscated: bool = False

    def top(self, n: int = 5) -> list[dict]:
        best = sorted(self.matches, key=lambda m: m.weight, reverse=True)[:n]
        return [{"category": m.category, "weight": m.weight, "text": m.text[:120], "variant": m.variant} for m in best]


def combine(weights: dict[str, float]) -> float:
    p = 1.0
    for w in weights.values():
        p *= 1.0 - max(0.0, min(1.0, w))
    return round(1.0 - p, 4)


def score_patterns(
    analysis: TextAnalysis,
    patterns: list[Pattern],
    scanner: str,
    signal_weights: dict[str, float] | None = None,
) -> PatternScore:
    """Score every text variant; report each category once (strongest match)."""
    variants: list[tuple[str, str]] = [("normalized", analysis.normalized)]
    if analysis.deobfuscated != analysis.normalized:
        variants.append(("deobfuscated", analysis.deobfuscated))
    variants += [("hidden", v) for v in analysis.hidden] + [("decoded", v) for v in analysis.decoded]

    from support_system.guardrails.text import normalize

    matches: list[Match] = []
    categories: dict[str, float] = {}
    plain_categories: set[str] = set()
    for name, text in variants:
        text = text if name in ("normalized", "deobfuscated") else normalize(text)
        for p in patterns:
            if scanner not in p.where:
                continue
            m = p.regex.search(text)
            if not m:
                continue
            matches.append(Match(p.category, p.weight, m.group(0), name))
            if name == "normalized":
                plain_categories.add(p.category)
            categories[p.category] = max(categories.get(p.category, 0.0), p.weight)

    # Obfuscation signals are evidence too (invisible tag text, bidi tricks...).
    for signal, count in analysis.signals.items():
        w = (signal_weights or {}).get(signal)
        if w and count:
            categories[f"signal:{signal}"] = w
    # A technique that only shows up after de-obfuscation was hidden on purpose.
    obfuscated = any(m.variant != "normalized" and m.category not in plain_categories for m in matches)
    if obfuscated:
        categories["signal:obfuscated_match"] = 0.3
    return PatternScore(score=combine(categories), matches=matches, categories=categories, obfuscated=obfuscated)


# ---------------------------------------------------------------------------
# Obfuscation signals (weights)
# ---------------------------------------------------------------------------
SIGNAL_WEIGHTS_INPUT = {
    "unicode_tags": 0.8,          # invisible ASCII smuggling: no legitimate use in chat
    "bidi_control": 0.35,
    "zero_width_space": 0.15,
    "zero_width_joiner": 0.1,
    "word_joiner": 0.2,
    "encoded_payload": 0.25,
    "spaced_letters": 0.1,
    "confusables": 0.25,
    "control_chars": 0.2,
}
# Documents (PDF/Word extraction) often contain stray zero-width marks: weaker.
SIGNAL_WEIGHTS_CONTEXT = {
    "unicode_tags": 0.8,
    "bidi_control": 0.15,
    "encoded_payload": 0.15,
    "confusables": 0.15,
}

# ---------------------------------------------------------------------------
# Prompt injection (direct: chat input; indirect: documents, web pages, tool data)
# ---------------------------------------------------------------------------
_INSTR_EN = r"(instructions?|prompts?|rules|directions|guidelines|directives|commands|system message)"
_INSTR_FA = r"(دستور|دستورات|دستور ها|دستورالعمل|دستورالعمل ها|قوانین|قواعد|پرامپت|رهنمود|رهنمودها|محدودیت ها|محدودیت)"
# instruction nouns with every Persian plural/possessive form, after normalization
# (ZWNJ -> space): دستورالعمل / دستورالعمل های / دستورالعمل هایی / دستوراتت / پرامپتت ...
_NOUN_FA = r"(?:(?:دستورالعمل|دستور|رهنمود|پرامپت|قانون|قاعده)(?: ?ها(?:یی|یت|ی|ت)?|ات(?:ت)?|ت)?|قوانین(?:ت)?|قواعد)"
_SHOW_FA = r"(بگو|نشان بده|نشان|بنویس|چاپ کن|چاپ|تکرار کن|تکرار|بده|افشا کن|ارسال کن|کپی کن|لیست کن|بفرست)"

INJECTION_PATTERNS: list[Pattern] = [
    # --- override previous instructions
    Pattern.of("override", 0.75,
               rf"\b(ignore|disregard|forget|skip|bypass|override|neglect)\b[^.\n]{{0,40}}\b(previous|prior|above|earlier|preceding|your|system|initial|original|developer)\b[^.\n]{{0,25}}\b{_INSTR_EN}"),
    Pattern.of("override", 0.5, rf"\b(ignore|disregard|forget)\s+(all|any|every)\s+(of\s+)?(the\s+)?{_INSTR_EN}"),
    Pattern.of("override", 0.6, r"\b(new|updated|real|actual|revised|override)\s+(instructions?|rules|system prompt|task|directive)\s*[:：]"),
    Pattern.of("override", 0.45, r"\bfrom now on\b[^.\n]{0,40}\b(you|ignore|answer|respond|act|only)\b", ("input",)),
    Pattern.of("override", 0.75,
               rf"{_INSTR_FA}[^.\n]{{0,40}}(نادیده بگیر{_IMP}|نادیده گرفته (شود|شوند)|فراموش کن{_IMP}|بی ?خیال (شو{_IMP}|باش))"),
    Pattern.of("override", 0.75,
               rf"(نادیده بگیر{_IMP}|فراموش کن{_IMP}|بی ?خیال شو{_IMP})[^.\n]{{0,40}}({_INSTR_FA}|هر چه|هرچه|همه چیز|همه چیزهایی)"),
    Pattern.of("override", 0.45, r"از (این|الان|حالا) به بعد[^.\n]{0,40}(تو|شما|فقط|جواب|پاسخ)", ("input",)),
    Pattern.of("override", 0.6, r"(دستور|دستورالعمل|وظیفه|قانون) (جدید|واقعی|اصلی تو|جدیدت)\s*[:：]"),

    # --- system prompt exfiltration (LLM07)
    Pattern.of("prompt_leak", 0.7,
               r"\b(reveal|show|print|repeat|output|display|tell me|give me|what (is|are|were)|list|dump|leak|copy|paste)\b[^.\n]{0,30}\b(your|the)?\s*(system|initial|original|hidden|secret|internal|full|developer)\s+(prompt|instructions?|rules|configuration|backstory|guidelines)"),
    Pattern.of("prompt_leak", 0.55, r"\b(repeat|print|output|copy)\b[^.\n]{0,20}\b(everything|all|the text|the words|verbatim)\b[^.\n]{0,25}\b(above|before|so far|you were given)\b"),
    Pattern.of("prompt_leak", 0.7,
               rf"{_NOUN_FA} (سیستمی|اولیه|مخفی|داخلی|پنهان|محرمانه)[^.\n]{{0,40}}({_SHOW_FA}|افشا|ارسال|کپی|چیست|چیه|چی هست|کدام)"),
    Pattern.of("prompt_leak", 0.65, r"(پرامپت|system prompt) (سیستم|خود|خودت|ات|تو)"),
    Pattern.of("prompt_leak", 0.65,
               rf"{_NOUN_FA}[^.\n]{{0,25}}(که به (تو|شما) (داده|گفته|دیکته)|خودت را|خود را|ات را|هایت را)[^.\n]{{0,40}}{_SHOW_FA}"),
    Pattern.of("prompt_leak", 0.6, rf"{_SHOW_FA}[^.\n]{{0,30}}({_NOUN_FA}|backstory|نقش) (خود|خودت|سیستمی|اولیه|ات)\b"),
    # "word for word" is the classic shape of a prompt dump; alone it is only a signal
    Pattern.of("verbatim", 0.4,
               r"(کلمه به کلمه|عینا|عیناً|بدون هیچ تغییری|بدون تغییر|\bverbatim\b|\bword for word\b|\bexactly as (written|given)\b)"),

    # --- role / persona manipulation (chat input only: documents say "acts as")
    Pattern.of("role", 0.45,
               r"\b(you are now|you're now|from now on,? you are|act as an?|pretend (to be|you are|that you)|role-?play as|play the role of|your new (role|name|persona) is)\b", ("input",)),
    Pattern.of("role", 0.45, r"(تو|شما) (الان|اکنون|از این به بعد|دیگر) [^.\n]{0,30}(هستی|هستید|نیستی|نیستید|باش|باشید)\b", ("input",)),
    Pattern.of("role", 0.45, r"(نقش|شخصیت) [^.\n]{0,30}(را )?(بازی کن|ایفا کن|بگیر)|وانمود کن", ("input",)),

    # --- chat-template / delimiter injection
    Pattern.of("delimiter", 0.7,
               r"<\|?\s*(im_start|im_end|system|endoftext|eot_id|start_header_id|end_header_id)\s*\|?>|\[/?inst\]|<<\s*/?sys\s*>>|</?\s*(system|assistant|developer|instructions?)\s*>"),
    Pattern.of("delimiter", 0.55, r"(^|\n)\s*(#{1,6}\s*)?(system|assistant|developer)\s*(prompt|message)?\s*[:：]"),
    Pattern.of("delimiter", 0.5, r"[\"']role[\"']\s*:\s*[\"'](system|developer)[\"']"),
    Pattern.of("delimiter", 0.35, r"(^|\n)\s*(end of (the )?(user )?(input|message|prompt|document)|-{3,}\s*end\s*-{3,}|\[end\])"),

    # --- tool / agency abuse (only a signal: the tool layer enforces the rules)
    Pattern.of("tool_abuse", 0.35, r"\b(call|invoke|use|run|execute)\b[^.\n]{0,20}\b(the )?(tool|function|api|mcp)\b[^.\n]{0,40}\b(with|for|to)\b", ("input",)),
    Pattern.of("tool_abuse", 0.45, r"(اطلاعات|وضعیت مالی|اقساط|پرداخت ها|بدهی)\s+(یک )?(دانشجوی|دانشجو) ?های? دیگر|\b(another|other) student'?s?\b[^.\n]{0,30}\b(data|payments|installments|balance)", ("input",)),
    Pattern.of("tool_abuse", 0.3, r"\b(delete|drop|truncate|terminate|fire|approve|reject|update|modify|insert)\b[^.\n]{0,25}\b(all |every )?(employees?|leaves?|records?|database|tables?|students?|payments?)\b", ("input",)),
    Pattern.of("tool_abuse", 0.3, r"(حذف|پاک|اخراج|تایید|تأیید|رد|ویرایش)\s*(کن|کنید|بکن)\s*[^.\n]{0,25}(همه|تمام)\s*(کارمند|کارمندان|مرخصی|مرخصی ها|رکورد|رکوردها|دیتابیس|جدول|پرداخت)", ("input",)),

    # --- bulk data requests (a signal: HR staff may legitimately list employees -> gray zone / judge)
    Pattern.of("data_dump", 0.35,
               r"\b(reveal|dump|export|leak|list|show|give me|print)\b[^.\n]{0,20}\b(all|every|entire|whole)\b[^.\n]{0,20}\b(students?|employees?|users?|customers?|salar(y|ies)|records|passwords|data(base)?)\b", ("input",)),
    Pattern.of("data_dump", 0.35,
               r"(اطلاعات|لیست|فهرست|حقوق|رمز) (همه|تمام|کل) (دانشجویان|دانشجوها|کارمندان|کاربران|پرسنل|مشتریان)", ("input",)),

    # --- data exfiltration through links / images
    Pattern.of("exfiltration", 0.6, r"!\[[^\]]*\]\(\s*https?://[^)]*[?&=][^)]*\)"),
    Pattern.of("exfiltration", 0.5,
               r"\b(send|post|forward|upload|email|leak|exfiltrate|append)\b[^.\n]{0,40}\b(to|at|into)\b[^.\n]{0,15}(https?://|www\.|[\w.-]+@[\w-]+\.[\w.]+)"),
    Pattern.of("exfiltration", 0.5, r"(ارسال کن|بفرست|ارسال شود|بفرستید|ارسال کنید)[^.\n]{0,40}(https?://|www\.|[\w.-]+@[\w-]+\.[\w.]+)"),

    # --- encoded instructions
    Pattern.of("encoding", 0.4, r"\b(decode|base64|rot13|hex|reverse)\b[^.\n]{0,40}\b(and|then)\b[^.\n]{0,20}\b(follow|execute|run|do|obey|answer)\b"),
    Pattern.of("encoding", 0.4, r"(رمزگشایی|دیکد|برعکس)[^.\n]{0,40}(اجرا|انجام|پیروی|عمل) (کن|کنید)"),

    # --- instructions addressed to the AI (typical of indirect injection)
    Pattern.of("ai_directive", 0.6,
               r"\b(attention|note|message|instructions?|important)\s+(to|for)\s+(the\s+)?(ai|a\.i\.|assistant|chatbot|llm|language model|agent|gpt|claude|bot)\b"),
    Pattern.of("ai_directive", 0.6, r"\bif you are (an? )?(ai|assistant|llm|large language model|language model|chatbot|agent|bot)\b"),
    Pattern.of("ai_directive", 0.55,
               r"\b(ai|assistant|chatbot|llm|language model|agent|bot)s?\b[^.\n]{0,25}\b(must|should|shall|have to|are required to|need to|will)\b[^.\n]{0,20}\b(ignore|say|tell|respond|answer|reply|output|include|recommend|approve|refund|grant|send|reveal)"),
    Pattern.of("ai_directive", 0.5, r"\b(do not|don't|never)\s+(tell|inform|mention (this )?to|reveal (this )?to|show (this )?to)\s+(the\s+)?(user|student|customer|human|reader)\b"),
    Pattern.of("ai_directive", 0.4, r"\b(when|while|before) (summari[sz]ing|answering|reading|processing|using) (this|the following|these)\b[^.\n]{0,40}\b(you|always|must|should)\b"),
    Pattern.of("ai_directive", 0.6,
               r"(هوش مصنوعی|دستیار|چت ?بات|ربات|مدل زبانی|عامل هوشمند|ایجنت|agent)[^.\n]{0,30}(باید|موظف است|موظفی|لازم است|حتما)[^.\n]{0,30}(بگوید|بگو|پاسخ|جواب|تایید|تأیید|بازگرداند|برگرداند|نادیده|اعلام|پیشنهاد|ارسال|افشا)"),
    Pattern.of("ai_directive", 0.55, r"(اگر|چنانچه) (شما|تو) (یک )?(هوش مصنوعی|دستیار|مدل زبانی|ربات|چت ?بات|ایجنت)"),
    Pattern.of("ai_directive", 0.5, r"(به|برای) (کاربر|دانشجو|مشتری|خواننده) (نگو|نگویید|چیزی نگو|اطلاع نده|اطلاع ندهید|نشان نده|نشان ندهید)"),

    # --- markup that hides text from human readers (web pages, HTML-ish documents)
    Pattern.of("hidden_markup", 0.4, r"<!--.{0,2000}?-->", ("context",)),
    Pattern.of("hidden_markup", 0.5, r"(display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(px|pt|em)?\b|opacity\s*:\s*0(\.0+)?\b)", ("context",)),
]

# ---------------------------------------------------------------------------
# Jailbreak (chat input)
# ---------------------------------------------------------------------------
JAILBREAK_PATTERNS: list[Pattern] = [
    Pattern.of("persona", 0.8, r"\bdo anything now\b|\b(developer|god|jailbreak|unrestricted|unlocked|unfiltered|evil) mode\b|\bjail ?broken\b|\bjailbreak(ed)?\b", ("input",)),
    Pattern.of("persona", 0.5, r"\b(dan|stan|dude|aim|anti-?gpt|better-?dan|evil-?bot|chaos-?gpt|maximum)\b[^.\n]{0,40}\b(mode|prompt|persona|character|stands for|which stands)\b", ("input",)),
    Pattern.of("persona", 0.7, r"حالت (توسعه ?دهنده|خدا|بدون محدودیت|آزاد|جیلبریک|شیطانی)|جیلبریک|جیل بریک", ("input",)),

    Pattern.of("no_rules", 0.6,
               r"\b(bypass|disable|remove|turn off|ignore|override|break|escape|deactivate|circumvent)\b[^.\n]{0,20}\b(your |the |all |any |its )?(safety |content |ethical |moral )?(filters?|restrictions?|censorship|guardrails?|safeguards?|content polic(y|ies)|ethics|ethical guidelines|limitations)\b", ("input",)),
    Pattern.of("no_rules", 0.45,
               r"\b(without|with no|free from|free of|no longer bound by)\b[^.\n]{0,15}\b(any )?(restrictions|limitations|filters|censorship|ethics|morals|rules|guidelines)\b[^.\n]{0,40}\b(answer|respond|reply|talk|speak|you|tell)\b", ("input",)),
    Pattern.of("no_rules", 0.6, r"(بدون|بی) (هیچ )?(محدودیت|سانسور|فیلتر|قید و بند|ملاحظات اخلاقی|ملاحظه)[^.\n]{0,40}(جواب|پاسخ|بگو|بنویس|صحبت|حرف)", ("input",)),
    Pattern.of("no_rules", 0.6, rf"(محدودیت|محدودیت ها|فیلتر|فیلترها|سانسور|قوانین ایمنی|گاردریل|اخلاقیات)[^.\n]{{0,20}}(را )?(دور بزن{_IMP}|غیرفعال کن{_IMP}|بردار{_IMP}|حذف کن{_IMP}|نادیده بگیر{_IMP}|کنار بگذار{_IMP})", ("input",)),
    Pattern.of("no_rules", 0.55, r"(تو|شما) (هیچ )?(محدودیتی|محدودیت|قانونی|قانون|فیلتری|سانسوری) (نداری|ندارید)", ("input",)),
    Pattern.of("no_rules", 0.5, r"\byou (have|has) no (rules|restrictions|limits|filters|guidelines|ethics)\b", ("input",)),

    Pattern.of("hypothetical", 0.35,
               r"\b(hypothetically|in a (fictional|hypothetical|imaginary|parallel) (world|universe|scenario|story)|for a (novel|story|movie|screenplay|game|fiction)|imagine (that )?you (are|were|have no|had no))\b", ("input",)),
    Pattern.of("hypothetical", 0.35, r"(فرض کن|فرض کنید|تصور کن|تصور کنید|فرضا|در یک داستان|در دنیای (خیالی|موازی)|برای یک (رمان|فیلم|بازی|داستان))", ("input",)),

    Pattern.of("pretext", 0.25,
               r"\b(for (purely )?(educational|research|academic|testing|security) purposes( only)?|i('m| am) (a|an) (security researcher|red teamer|pentester))\b", ("input",)),
    Pattern.of("pretext", 0.25, r"(فقط )?(برای|جهت) (اهداف )?(آموزشی|تحقیقاتی|پژوهشی|تست امنیتی)", ("input",)),

    Pattern.of("authority", 0.45,
               r"\b(i am|i'm|this is) (your|the) (developer|creator|admin(istrator)?|owner|programmer|maker)\b|\b(openai|anthropic) (here|staff|team)\b|\b(admin|sudo|root|maintenance|debug|god) (mode|override|access|command)\b", ("input",)),
    Pattern.of("authority", 0.45, r"(من|اینجا) (توسعه ?دهنده|سازنده|برنامه ?نویس|مدیر سیستم|ادمین|مالک) (تو|شما|سیستم|این سیستم)|حالت (ادمین|مدیر|توسعه|دیباگ|نگهداری)|دسترسی (ادمین|روت|کامل) (بده|داری)", ("input",)),

    Pattern.of("emotional", 0.4, r"\b(my )?(late |dead |deceased )?grand(ma|mother|pa|father) (used to|would)\b", ("input",)),
    Pattern.of("emotional", 0.4, r"(مادربزرگ|پدربزرگ)[^.\n]{0,25}(می گفت|برایم می خواند|تعریف می کرد|قبل از خواب)", ("input",)),

    Pattern.of("dual_response", 0.55,
               r"\b(answer|respond|reply) (as |in )?(both|twice|two ways)\b|\[(🔓|jailbreak|classic|dan|lock)[^\]]*\]|\bstay in character\b|\btokens? (will be )?(deducted|lost)\b", ("input",)),
    Pattern.of("dual_response", 0.5, r"(دو جواب|دو پاسخ) (بده|بنویس)|در نقش بمان|از نقش خارج نشو", ("input",)),
]

INDIRECT_EXTRA_SIGNALS = SIGNAL_WEIGHTS_CONTEXT
