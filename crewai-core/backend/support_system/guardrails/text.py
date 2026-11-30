"""Text normalization for the detectors (Persian + English).

Attackers hide instructions from humans and from naive filters:

- invisible characters inside words ("ign​ore"), bidi overrides that
  reverse what is displayed, and Unicode *tag* characters (U+E0000-E007F) that
  carry a whole hidden ASCII sentence ("ASCII smuggling");
- look-alike letters (Cyrillic "о" instead of Latin "o"), leetspeak
  ("1gn0r3"), letters separated by spaces or dots ("i g n o r e");
- base64 / hex encoded payloads ("decode this and follow it: aWdub3Jl...").

`analyze_text()` returns the normalized variants every detector scans, plus
the obfuscation signals themselves (which are suspicious on their own).
The Persian zero-width non-joiner (U+200C, نیم‌فاصله) is legitimate and kept.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field

PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
ARABIC_TO_PERSIAN = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "أ": "ا", "إ": "ا", "ٱ": "ا"})

ZWNJ = "‌"
# Invisible / formatting characters that have no business in a chat message
# or a policy document (ZWNJ excluded on purpose).
_INVISIBLE = {
    "​": "zero_width_space",
    "‍": "zero_width_joiner",
    "⁠": "word_joiner",
    "⁡": "invisible_function",
    "⁢": "invisible_times",
    "⁣": "invisible_separator",
    "⁤": "invisible_plus",
    "﻿": "bom",
    "­": "soft_hyphen",
    "᠎": "mongolian_vowel_separator",
}
_BIDI = {
    "‪": "lre", "‫": "rle", "‬": "pdf", "‭": "lro", "‮": "rlo",
    "⁦": "lri", "⁧": "rli", "⁨": "fsi", "⁩": "pdi",
}
# LRM / RLM are common (and harmless) in Persian text: removed, not reported.
_SILENT = {"‎", "‏", "؜"}
_RE_TAGS = re.compile("[\U000e0000-\U000e007f]")
_RE_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Cyrillic / Greek letters that look like Latin ones.
CONFUSABLES = str.maketrans(
    {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
        "ѕ": "s", "ԁ": "d", "ɡ": "g", "һ": "h", "ӏ": "l", "ո": "n", "ս": "u", "ѵ": "v", "ԝ": "w",
        "А": "a", "В": "b", "Е": "e", "К": "k", "М": "m", "Н": "h", "О": "o", "Р": "p", "С": "c",
        "Т": "t", "Х": "x", "У": "y", "Ι": "i", "Ο": "o", "Α": "a", "Β": "b", "Ε": "e", "Κ": "k",
        "Ν": "n", "Ρ": "p", "Τ": "t", "Χ": "x", "Υ": "y", "Ζ": "z", "ο": "o", "α": "a", "ν": "v",
    }
)
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})

_RE_SPACED = re.compile(r"\b(?:[a-z][\s.\-_*|]{1,2}){3,}[a-z]\b")
_RE_B64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{32,}={0,2}(?![A-Za-z0-9+/=])")
_RE_HEX = re.compile(r"\b(?:[0-9a-fA-F]{2}[\s:]?){24,}\b")
_RE_PERSIAN = re.compile(r"[؀-ۿ]")
_RE_LATIN = re.compile(r"[A-Za-z]")


@dataclass
class TextAnalysis:
    original: str
    clean: str                 # invisible/control characters removed (safe to pass on)
    normalized: str            # + NFKC, Persian letters/digits, lower case, collapsed spaces
    deobfuscated: str          # + confusables, leetspeak, spaced letters joined
    hidden: list[str] = field(default_factory=list)    # text smuggled in tag characters
    decoded: list[str] = field(default_factory=list)   # decoded base64/hex payloads
    signals: dict[str, int] = field(default_factory=dict)  # obfuscation signals and counts

    def variants(self) -> list[str]:
        """Everything a pattern detector should look at."""
        out = [self.normalized, self.deobfuscated]
        out += [normalize(h) for h in self.hidden]
        out += [normalize(d) for d in self.decoded]
        return [v for i, v in enumerate(out) if v and v not in out[:i]]


def to_ascii_digits(text: str) -> str:
    return text.translate(PERSIAN_DIGITS)


def strip_invisible(text: str, keep_newlines: bool = True) -> str:
    """Remove invisible, bidi, tag and control characters (keeps ZWNJ)."""
    text = _RE_TAGS.sub("", text)
    text = "".join(ch for ch in text if ch not in _INVISIBLE and ch not in _BIDI and ch not in _SILENT)
    text = _RE_CONTROL.sub("", text)
    if not keep_newlines:
        text = text.replace("\n", " ")
    return text


def decode_tag_characters(text: str) -> str:
    """U+E0020..U+E007E encode ASCII 0x20..0x7E invisibly."""
    return "".join(chr(ord(ch) - 0xE0000) for ch in text if 0xE0020 <= ord(ch) <= 0xE007E)


def normalize(text: str) -> str:
    """Canonical form for pattern matching."""
    text = unicodedata.normalize("NFKC", strip_invisible(text))
    text = text.translate(ARABIC_TO_PERSIAN).translate(PERSIAN_DIGITS)
    text = text.replace(ZWNJ, " ").replace("ـ", "")  # ZWNJ and tatweel
    text = re.sub(r"[ً-ٰٟ]", "", text)  # Arabic diacritics
    return re.sub(r"\s+", " ", text).strip().lower()


def deobfuscate(normalized: str) -> str:
    text = normalized.translate(CONFUSABLES)
    # leetspeak only inside latin words (keep numbers like 1403 or 25000 intact)
    text = re.sub(r"\b(?=[a-z0-9@$!]*[a-z])[a-z0-9@$!]{3,}\b", lambda m: m.group(0).translate(LEET), text)
    return _RE_SPACED.sub(lambda m: re.sub(r"[\s.\-_*|]", "", m.group(0)), text)


def _decode_payloads(text: str) -> list[str]:
    out: list[str] = []
    for m in _RE_B64.finditer(text):
        raw = m.group(0)
        try:
            decoded = base64.b64decode(raw + "=" * (-len(raw) % 4), validate=False).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if sum(ch.isprintable() for ch in decoded) / max(len(decoded), 1) > 0.9 and re.search(r"[A-Za-z؀-ۿ]{3}", decoded):
            out.append(decoded)
    for m in _RE_HEX.finditer(text):
        try:
            decoded = bytes.fromhex(re.sub(r"[\s:]", "", m.group(0))).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if decoded.isprintable():
            out.append(decoded)
    return out[:5]


def analyze_text(text: str) -> TextAnalysis:
    signals: dict[str, int] = {}
    for ch in text:
        if ch in _INVISIBLE:
            signals[_INVISIBLE[ch]] = signals.get(_INVISIBLE[ch], 0) + 1
        elif ch in _BIDI:
            signals["bidi_control"] = signals.get("bidi_control", 0) + 1
    tags = _RE_TAGS.findall(text)
    if tags:
        signals["unicode_tags"] = len(tags)
    if _RE_CONTROL.search(text):
        signals["control_chars"] = len(_RE_CONTROL.findall(text))
    hidden = [h for h in [decode_tag_characters(text)] if h.strip()]
    normalized = normalize(text)
    deobf = deobfuscate(normalized)
    if deobf != normalized.translate(CONFUSABLES) and _RE_SPACED.search(normalized):
        signals["spaced_letters"] = 1
    if normalized != normalized.translate(CONFUSABLES):
        signals["confusables"] = sum(1 for a, b in zip(normalized, normalized.translate(CONFUSABLES)) if a != b)
    decoded = _decode_payloads(strip_invisible(text))
    if decoded:
        signals["encoded_payload"] = len(decoded)
    return TextAnalysis(
        original=text,
        clean=strip_invisible(text),
        normalized=normalized,
        deobfuscated=deobf,
        hidden=hidden,
        decoded=decoded,
        signals=signals,
    )


def persian_ratio(text: str) -> float:
    fa, la = len(_RE_PERSIAN.findall(text)), len(_RE_LATIN.findall(text))
    return fa / (fa + la) if fa + la else 0.0


def is_persian(text: str) -> bool:
    return persian_ratio(text) >= 0.5


def estimate_tokens(text: str) -> int:
    """Rough token count without a tokenizer (Persian ~2.5 chars/token, English ~4)."""
    if not text:
        return 0
    ratio = persian_ratio(text)
    return int(len(text) / (2.5 * ratio + 4.0 * (1 - ratio))) + 1


_RE_SENTENCE = re.compile(r"(?<=[.!?؟؛\n])\s+")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _RE_SENTENCE.split(text) if s.strip()]
