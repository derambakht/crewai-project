"""Health of extracted Persian text and repairs for justified PDFs.

docs/rag-upload-design.md, sections 3-1 and 3-5. A page whose text layer is
unhealthy (Word "kashida" justification that maps stretched glyphs to "ج",
scanner OCR garbage, no text at all) is read again with OCR.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from support_system.rag.persian.normalizer import FA_LETTERS, ZWNJ, fold_lexical, normalize_display

# Frequent Persian words (folded: no ZWNJ, آ->ا). Normal prose has 10-40% of them.
COMMON_FA = frozenset(
    fold_lexical(w)
    for w in """
    و در به از که را با این است برای تا یا آن هر هم نیز اگر پس باید بر یک های ها
    شود می‌شود شده کند می‌کند کرد کرده دارد دارند باشد بود بودن خود او ما شما آنها
    دیگر بین روی پیش بعد قبل حداکثر حداقل باشند شوند کنید کنند نمی‌شود نیست هستند
    همه چند اما ولی چون زیرا وقتی طبق توسط مورد صورت دوره روز درصد مبلغ دانشجو
    """.split()
)
_FA_WORD = re.compile(f"[{FA_LETTERS}]+(?:{ZWNJ}[{FA_LETTERS}]+)*")
_LATIN_WORD = re.compile(r"[A-Za-z]+")
_TRIPLE = re.compile(f"([{FA_LETTERS}])\\1\\1")
_INVALID = re.compile("[�-\x00-\x08\x0b\x0c\x0e-\x1f]")
_STANDALONE_SINGLE = {"و"}

MIN_CHARS = 20          # fewer non-space chars: the page has no usable text layer
HEALTHY = 0.45          # below: try OCR


@dataclass
class Health:
    score: float            # 0..1
    chars: int
    script: str             # fa | en | none
    common_ratio: float = 0.0
    single_ratio: float = 0.0
    repeat_ratio: float = 0.0
    invalid_ratio: float = 0.0

    @property
    def healthy(self) -> bool:
        return self.score >= HEALTHY

    def as_dict(self) -> dict:
        return {k: round(v, 3) if isinstance(v, float) else v for k, v in asdict(self).items()}


def text_health(text: str) -> Health:
    """Score how much a text looks like real Persian (or English) prose."""
    raw = text or ""
    chars = len(re.sub(r"\s", "", raw))
    if chars < MIN_CHARS:
        return Health(0.0, chars, "none")
    invalid = len(_INVALID.findall(raw)) / chars
    clean = normalize_display(raw)
    fa = [fold_lexical(w) for w in _FA_WORD.findall(clean)]
    en = _LATIN_WORD.findall(clean)
    if len(fa) < 5 and len(en) >= 5:
        single = sum(1 for w in en if len(w) == 1 and w.lower() not in {"a", "i"}) / len(en)
        score = max(0.0, 1.0 - single * 4) * (0.0 if invalid > 0.02 else 1.0)
        return Health(round(score, 3), chars, "en", 0.0, single, 0.0, invalid)
    if not fa:
        return Health(0.0, chars, "none", invalid_ratio=invalid)
    n = len(fa)
    common = sum(1 for w in fa if w in COMMON_FA) / n
    single = sum(1 for w in fa if len(w) == 1 and w not in _STANDALONE_SINGLE) / n
    repeat = sum(1 for w in fa if _TRIPLE.search(w)) / n
    score = (
        min(1.0, common / 0.12)
        * max(0.0, 1.0 - single * 3)
        * max(0.0, 1.0 - repeat * 6)
        * (0.0 if invalid > 0.02 else 1.0)
    )
    return Health(round(score, 3), chars, "fa", common, single, repeat, invalid)


# ---------------------------------------------------------------------------
# repairs for justified text layers
# ---------------------------------------------------------------------------
_L = f"[{FA_LETTERS}]"
# "کـــ  تاب" / "کـ ـتاب": tatweel used for justification, with spaces around it
_RE_TATWEEL_GAP = re.compile(f"(?<={_L})[ \t]*ـ[ـ \t]*(?={_L})")
# letters that connect to the next letter (a lone one cannot end a word)
_JOINS_NEXT = set("بپتثجچحخسشصضطظعغفقکگلمنهی")
_NON_JOINING = set("ادذرزژ")


def repair_justified(text: str) -> tuple[str, list[str]]:
    """Fix justification artifacts that are recoverable from the text itself.

    - tatweel (kashida) with surrounding spaces between letters is removed;
    - when many words are split into lone letters ("ک تاب"), a lone letter is
      joined to the next word if it connects forward, else to the previous one.
    Returns the text and the list of repairs applied (for the extraction report).
    """
    notes: list[str] = []
    fixed, n = _RE_TATWEEL_GAP.subn("", text)
    if n:
        notes.append(f"{n} کشیده (تطویل) بین حروف حذف شد")
    words = fixed.split(" ")
    fa_words = [w for w in words if _FA_WORD.fullmatch(w)]
    lone = [w for w in fa_words if len(w) == 1 and w not in _STANDALONE_SINGLE]
    if fa_words and len(lone) / len(fa_words) > 0.08:
        out: list[str] = []
        i, joined = 0, 0
        while i < len(words):
            w = words[i]
            if len(w) == 1 and w in _JOINS_NEXT and i + 1 < len(words) and _FA_WORD.match(words[i + 1]):
                words[i + 1] = w + words[i + 1]
                joined += 1
            elif len(w) == 1 and w in _NON_JOINING and out and _FA_WORD.fullmatch(out[-1]):
                out[-1] += w
                joined += 1
            else:
                out.append(w)
            i += 1
        fixed = " ".join(out)
        if joined:
            notes.append(f"{joined} حرف جدا افتاده به کلمه مجاور پیوست")
    return fixed, notes


_RE_ARABIC_COMMA_NUMBER = re.compile(r"(?<=\d)،(?=\d{3}(?!\d))")


def repair_ocr(text: str) -> str:
    """OCR models write the thousands separator as the Arabic comma: ٤٠٠،٠٠٠."""
    return _RE_ARABIC_COMMA_NUMBER.sub("٬", text)
