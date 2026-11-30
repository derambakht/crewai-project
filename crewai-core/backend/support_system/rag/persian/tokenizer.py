"""Tokenizer, sentence splitter and keyword terms for Persian/English text.

Special tokens (URLs, e-mails, IPs, dates, versions, times, numbers and codes
such as ERR-504) are recognised before plain words, so they are never split.
Works on display text (Persian digits) and semantic text (ASCII digits):
Python's ``\\d`` matches every Unicode decimal digit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from support_system.rag.persian.normalizer import (
    FA_LETTERS,
    ZWNJ,
    fold_lexical,
    to_ascii_digits,
)
from support_system.rag.persian.stopwords import ENGLISH_STOPWORDS, PERSIAN_STOPWORDS

_DEC = r"[.٫]"      # decimal separator: . or ٫
_THOU = r"[,٬]"     # thousands separator: , or ٬
_PCT = r"[%٪]"      # % or ٪

_TOKEN_RE = re.compile(
    rf"""
     (?P<url>(?:https?://|www\.)[^\s<>()«»"'،]+[^\s<>()«»"'،.,;:!?؟])
    |(?P<email>[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{{2,}})
    |(?P<ip>(?<![\d.])\d{{1,3}}(?:\.\d{{1,3}}){{3}}(?::\d{{1,5}})?(?![\d.]))
    |(?P<date>(?<![\d/])\d{{1,4}}[/\-.]\d{{1,2}}[/\-.]\d{{1,4}}(?![\d/]))
    |(?P<version>\bv\d+(?:\.\d+)+\b)
    |(?P<time>(?<!\d)\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?!\d))
    |(?P<number>\d{{1,3}}(?:{_THOU}\d{{3}})+(?:{_DEC}\d+)?{_PCT}?|\d+(?:{_DEC}\d+)?{_PCT}?)
    |(?P<code>[A-Za-z][A-Za-z0-9]*(?:[_\-][A-Za-z0-9]+)+|[A-Za-z]+\d[A-Za-z0-9]*)
    |(?P<latin>[A-Za-z]+(?:'[A-Za-z]+)?)
    |(?P<fa>[{FA_LETTERS}]+(?:{ZWNJ}[{FA_LETTERS}]+)*)
    """,
    re.VERBOSE,
)

# Tokens that must never be cut (sentence splitter and chunker respect them).
PROTECTED_KINDS = frozenset({"url", "email", "ip", "date", "version", "time", "number", "code"})


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    kind: str  # url | email | ip | date | version | time | number | code | latin | fa
    start: int
    end: int


def tokenize(text: str) -> list[Token]:
    """Split text into tokens with their character spans."""
    return [
        Token(m.group(0), m.lastgroup or "", m.start(), m.end())
        for m in _TOKEN_RE.finditer(text)
    ]


# ---------------------------------------------------------------------------
# keyword (BM25) terms
# ---------------------------------------------------------------------------
# Only unambiguous plural / comparative suffixes; ZWNJ is already removed.
_FA_SUFFIXES = ("هایشان", "هایتان", "هایمان", "هایی", "های", "ها", "ترین", "تر")
_MIN_STEM = 3


def stem_persian(word: str) -> str:
    """Light stemmer: strip one safe suffix if a stem of >= 3 letters remains."""
    for suffix in _FA_SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= _MIN_STEM:
            return word[: -len(suffix)]
    return word


@lru_cache(maxsize=1)
def _english_stemmer():
    try:  # installed with fastembed
        from py_rust_stemmers import SnowballStemmer

        return SnowballStemmer("english")
    except Exception:  # pragma: no cover - optional dependency
        return None


def _stem_english(word: str) -> str:
    stemmer = _english_stemmer()
    return stemmer.stem_word(word) if stemmer else word


def _number_key(text: str) -> str:
    text = to_ascii_digits(text).replace("%", "").replace(",", "")
    if "." in text:
        text = text.rstrip("0").rstrip(".") or "0"
    return text


def _date_key(text: str) -> str:
    parts = re.split(r"[/\-.]", to_ascii_digits(text))
    return "/".join(str(int(p)) for p in parts)


def lexical_terms(text: str) -> list[str]:
    """Keyword terms of a text (document chunk or query), in order, with repeats.

    - Persian words: folded (ي/ك/آ/ئ/ة/ZWNJ...), stop words removed, light stem.
    - English words: lower-cased, stop words removed, Snowball stem.
    - Numbers: ASCII digits, no thousands separators or percent sign
      ("۱٬۲۵۰٬۰۰۰" -> "1250000", "۲۰٪" -> "20").
    - Dates: "۱۴۰۳/۰۲/۱۵" and "1403-2-15" -> "1403/2/15".
    - Codes: the whole code plus its parts ("ERR-504" -> "err-504", "err", "504").
    """
    terms: list[str] = []
    for tok in tokenize(text):
        kind = tok.kind
        if kind == "fa":
            word = fold_lexical(tok.text)
            if len(word) < 2 or word in PERSIAN_STOPWORDS:
                continue
            terms.append(stem_persian(word))
        elif kind == "latin":
            word = tok.text.lower()
            if len(word) < 2 or word in ENGLISH_STOPWORDS:
                continue
            terms.append(_stem_english(word))
        elif kind == "number":
            terms.append(_number_key(tok.text))
        elif kind == "date":
            terms.append(_date_key(tok.text))
        elif kind == "code":
            code = to_ascii_digits(tok.text).lower()
            terms.append(code)
            parts = [p for p in re.split(r"[_\-]", code) if p]
            if len(parts) > 1:
                for part in parts:
                    if part.isdigit():
                        terms.append(_number_key(part))
                    elif part not in ENGLISH_STOPWORDS and len(part) > 1:
                        terms.append(_stem_english(part))
        else:  # url, email, ip, version, time
            terms.append(to_ascii_digits(tok.text).lower())
    return terms


# ---------------------------------------------------------------------------
# sentence splitting
# ---------------------------------------------------------------------------
_TERMINATORS = re.compile(r"(?:\.{3}|…|[.!?؟؛])+|\n")
_ABBREVIATIONS = frozenset(
    {"e.g", "i.e", "etc", "vs", "dr", "mr", "mrs", "ms", "prof", "no", "fig", "approx", "inc", "ltd"}
)
# Persian abbreviations written with dots: ه.ش  ق.م  ق.ظ  ب.ظ  ه.ق
_FA_ABBR = re.compile(r"[؀-ۿ](?:\.[؀-ۿ])+")
# A list marker alone at the start of a sentence: "1." "۱." "a."
_LIST_MARKER = re.compile(r"\s*(?:\d{1,3}|[a-zA-Z])")


def split_sentences(text: str) -> list[str]:
    """Split a block of text into sentences.

    Boundaries: . ! ? ؟ ؛ … and newlines. A dot is NOT a boundary inside a
    protected token (12.5, ۱۲٫۵, 1403.02.15, 192.168.1.1, v2.3.1, URLs,
    e-mails), after an abbreviation (e.g., Dr., ه.ش) or after a list marker
    at the start of a line ("1.", "۱.").
    """
    if not text:
        return []
    protected = [(t.start, t.end) for t in tokenize(text) if t.kind in PROTECTED_KINDS]

    def inside_protected(pos: int) -> bool:
        return any(s <= pos < e for s, e in protected)

    sentences: list[str] = []
    start = 0
    for m in _TERMINATORS.finditer(text):
        if m.group(0) != "\n":
            if inside_protected(m.start()):
                continue
            if m.group(0) == ".":
                before = text[start : m.start()]
                last_word = before.split()[-1].lower() if before.split() else ""
                if last_word in _ABBREVIATIONS or (
                    len(last_word) == 1 and last_word.isascii() and last_word.isalpha()
                    and len(before.split()) > 1
                ):
                    continue
                if _FA_ABBR.fullmatch(last_word):
                    continue
                if _LIST_MARKER.fullmatch(before):
                    continue
                # Next char must be whitespace/end (otherwise e.g. "file.txt", "ه.ش").
                nxt = text[m.end() : m.end() + 1]
                if nxt and not nxt.isspace():
                    continue
        sentence = text[start : m.end()].strip()
        if sentence:
            sentences.append(sentence)
        start = m.end()
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences
