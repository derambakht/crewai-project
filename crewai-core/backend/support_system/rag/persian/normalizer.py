"""Persian text normalization (see docs/rag-design.md, section 4).

Three levels, always applied the same way to documents and to queries:

    normalize_display(text)   text shown to agents/users: unified letters, no
                              diacritics/tatweel/invisible marks, fixed ZWNJ.
                              Digits are kept as written.
    normalize_semantic(text)  display + ASCII digits and standard number
                              separators. Input of embeddings and the reranker.
    fold_lexical(word)        aggressive per-word folding for BM25 keys
                              (hamza forms, taa marbuta, madda, ZWNJ removed,
                              Latin lower-cased). Used by tokenizer.lexical_terms.
"""

from __future__ import annotations

import re
import unicodedata

ZWNJ = "‌"

# Letters of the Persian/Arabic block (no digits, punctuation or diacritics).
FA_LETTERS = "ء-غف-يٮٯٱ-ۓەۮۯۺ-ۼۿ"

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"

# ---- applied at every level -------------------------------------------------
_LETTER_MAP = {
    "ي": "ی",  # ي  Arabic yeh        -> ی
    "ى": "ی",  # ى  alef maksura      -> ی
    "ك": "ک",  # ك  Arabic kaf        -> ک
    "¬": ZWNJ,      # ¬  ZWNJ on old Persian keyboard layouts
}
_SPACE_CHARS = "   -   　"
_REMOVE_CHARS = (
    "​‍﻿"            # ZWSP, ZWJ, BOM
    "‎‏"                  # LRM, RLM
    "‪-‮⁦-⁩"    # bidi embeddings / isolates
    "ـ"                        # tatweel (kashida)
    "ً-ٰٟ"           # harakat, tanwin, shadda, sukun, superscript alef
    "ۖ-ۜ۟-۪ۤۧۨ-ۭ"  # Quranic marks
)
_LETTER_TABLE = str.maketrans(_LETTER_MAP)
_RE_SPACES = re.compile(f"[{_SPACE_CHARS}]")
_RE_REMOVE = re.compile(f"[{_REMOVE_CHARS}]")
# Arabic presentation forms (common in text extracted from PDFs) -> base letters.
_RE_PRESENTATION = re.compile("[ﭐ-﷿ﹰ-﻾]+")

# ---- ZWNJ (half-space) fixes ------------------------------------------------
_L = f"[{FA_LETTERS}]"
_RE_MULTI_ZWNJ = re.compile(f"{ZWNJ}{{2,}}")
# ZWNJ is only meaningful between two letters.
_RE_ZWNJ_EDGE = re.compile(f"(?<!{_L}){ZWNJ}|{ZWNJ}(?!{_L})")
# "می شود" -> "می‌شود", "نمی توان" -> "نمی‌توان"
_RE_MI_PREFIX = re.compile(f"(?<!{_L})(ن?می) +(?={_L}{{2,}})")
# "کتاب ها" -> "کتاب‌ها", "بزرگ ترین" -> "بزرگ‌ترین" (only unambiguous suffixes)
_SUFFIXES = "هایشان|هایتان|هایمان|هایش|هایت|هایم|هایی|های|ها|ترین|تری|تر"
_RE_SUFFIX = re.compile(f"({_L}{{2,}}) +({_SUFFIXES})(?!{_L})")

# ---- whitespace -------------------------------------------------------------
_RE_HSPACE = re.compile(r"[ \t\r\f\v]+")
_RE_SPACE_NL = re.compile(r" *\n *")
_RE_MANY_NL = re.compile(r"\n{3,}")

# ---- semantic level ---------------------------------------------------------
_DIGIT_TABLE = str.maketrans(
    {
        **{c: str(i) for i, c in enumerate(PERSIAN_DIGITS)},
        **{c: str(i) for i, c in enumerate(ARABIC_DIGITS)},
        "٫": ".",  # ٫ Arabic decimal separator
        "٬": ",",  # ٬ Arabic thousands separator
        "٪": "%",  # ٪ Arabic percent sign
    }
)

# ---- lexical level (per word) -------------------------------------------------
_FOLD_TABLE = str.maketrans(
    {
        "آ": "ا",  # آ -> ا
        "أ": "ا",  # أ -> ا
        "إ": "ا",  # إ -> ا
        "ٱ": "ا",  # ٱ -> ا
        "ؤ": "و",  # ؤ -> و
        "ئ": "ی",  # ئ -> ی
        "ة": "ه",  # ة -> ه
        "ۀ": "ه",  # ۀ -> ه
        "ء": None,      # ء removed
        "ي": "ی",  # ي (also folded here in case the text was not normalized)
        "ى": "ی",  # ى
        "ك": "ک",  # ك
        ZWNJ: None,          # میشود == می‌شود
    }
)


def _nfkc(match: re.Match[str]) -> str:
    return unicodedata.normalize("NFKC", match.group(0))


def normalize_chars(text: str) -> str:
    """Character-level cleanup shared by every level (no ZWNJ/space fixes)."""
    if not text:
        return ""
    # NFC first so a decomposed madda (ا + ٓ) becomes آ before marks are removed.
    text = unicodedata.normalize("NFC", text)
    text = _RE_PRESENTATION.sub(_nfkc, text)
    text = text.translate(_LETTER_TABLE)
    text = _RE_SPACES.sub(" ", text)
    text = _RE_REMOVE.sub("", text)
    return text


def fix_zwnj(text: str) -> str:
    """Normalize half-spaces: prefixes, safe suffixes, stray/duplicate ZWNJ."""
    text = _RE_MULTI_ZWNJ.sub(ZWNJ, text)
    text = _RE_MI_PREFIX.sub(rf"\1{ZWNJ}", text)
    text = _RE_SUFFIX.sub(rf"\1{ZWNJ}\2", text)
    text = _RE_ZWNJ_EDGE.sub("", text)
    return text


def normalize_whitespace(text: str) -> str:
    text = _RE_HSPACE.sub(" ", text)
    text = _RE_SPACE_NL.sub("\n", text)
    text = _RE_MANY_NL.sub("\n\n", text)
    return text.strip()


def normalize_display(text: str) -> str:
    """Clean text for display; digits are kept as written."""
    return normalize_whitespace(fix_zwnj(normalize_chars(text)))


def to_ascii_digits(text: str) -> str:
    """Persian/Arabic-Indic digits and number separators -> ASCII."""
    return text.translate(_DIGIT_TABLE)


def normalize_semantic(text: str) -> str:
    """Display normalization + ASCII digits (input of embeddings and reranker)."""
    return to_ascii_digits(normalize_display(text))


def fold_lexical(word: str) -> str:
    """Aggressive folding of a single word for keyword (BM25) matching."""
    return word.translate(_FOLD_TABLE).lower()
