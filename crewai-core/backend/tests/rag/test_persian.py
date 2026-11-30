"""Persian normalization, tokenization and sentence splitting (R1-R4)."""

import pytest

from support_system.rag.persian import (
    ZWNJ,
    lexical_terms,
    normalize_display,
    normalize_semantic,
    split_sentences,
    tokenize,
)

# ---------------------------------------------------------------------------
# characters (R3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("علي", "علی"),                     # Arabic yeh
        ("مصطفى", "مصطفی"),                 # alef maksura
        ("كتاب", "کتاب"),                   # Arabic kaf
        ("مُدَرِّس", "مدرس"),               # harakat + shadda
        ("کـــلاس", "کلاس"),                # tatweel
        ("دوره​ها", "دورهها"),         # ZWSP removed
        ("‏سلام‎", "سلام"),       # RLM / LRM
        ("﻿سلام", "سلام"),             # BOM
        ("سلام دنیا", "سلام دنیا"),    # NBSP
        ("ﻛﺘﺎﺏ", "کتاب"),                   # presentation forms (PDF)
        ("ﻻ", "لا"),                        # lam-alef ligature
        ("آب", "آب"),                 # decomposed madda is kept as آ
    ],
)
def test_character_normalization(raw, expected):
    assert normalize_display(raw) == expected


def test_display_keeps_digits_semantic_converts():
    text = "مهلت ۷ روز و ٣٠ درصد"
    assert normalize_display(text) == text
    assert normalize_semantic(text) == "مهلت 7 روز و 30 درصد"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("۱۲٫۵", "12.5"),
        ("۱٬۲۵۰٬۰۰۰ ریال", "1,250,000 ریال"),
        ("۲۰٪", "20%"),
        ("٤٥٦", "456"),
    ],
)
def test_semantic_numbers(raw, expected):
    assert normalize_semantic(raw) == expected


def test_normalization_is_idempotent():
    text = "دانشجويان مي توانند كتاب ها را تا ۱۴۰۳/۰۲/۱۵ پس بدهند؛ بيشتر از ٢٠٪ نه."
    once = normalize_display(text)
    assert normalize_display(once) == once
    sem = normalize_semantic(text)
    assert normalize_semantic(sem) == sem


# ---------------------------------------------------------------------------
# half-space (R4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("می شود", f"می{ZWNJ}شود"),
        ("نمی توانم", f"نمی{ZWNJ}توانم"),
        ("کتاب ها", f"کتاب{ZWNJ}ها"),
        ("دوره های آموزشی", f"دوره{ZWNJ}های آموزشی"),
        ("بزرگ ترین", f"بزرگ{ZWNJ}ترین"),
        (f"می{ZWNJ}{ZWNJ}شود", f"می{ZWNJ}شود"),   # duplicate ZWNJ
        (f"{ZWNJ}سلام{ZWNJ} ", "سلام"),            # stray ZWNJ
        ("کرام", "کرام"),                          # no false suffix fix
        ("حیات", "حیات"),
    ],
)
def test_zwnj(raw, expected):
    assert normalize_display(raw) == expected


def test_zwnj_variants_have_same_keyword_terms():
    forms = [f"می{ZWNJ}شود", "می شود", "میشود"]
    terms = {tuple(lexical_terms(normalize_semantic(f) + " ثبت")) for f in forms}
    assert len(terms) == 1


def test_arabic_and_persian_queries_have_same_terms():
    persian = normalize_semantic("بازگشت وجه کلاس ۵۰۴")
    arabic = normalize_semantic("بازگشت وجه كلاس ٥٠٤")
    latin = normalize_semantic("بازگشت وجه کلاس 504")
    assert lexical_terms(persian) == lexical_terms(arabic) == lexical_terms(latin)


# ---------------------------------------------------------------------------
# tokens (R2)
# ---------------------------------------------------------------------------


def kinds(text):
    return [(t.text, t.kind) for t in tokenize(text)]


@pytest.mark.parametrize(
    ("text", "token", "kind"),
    [
        ("مبلغ ۱۲٫۵ میلیون", "۱۲٫۵", "number"),
        ("مبلغ 1,250,000 ریال", "1,250,000", "number"),
        ("تخفیف ۲۰٪ است", "۲۰٪", "number"),
        ("تاریخ ۱۴۰۳/۰۲/۱۵ است", "۱۴۰۳/۰۲/۱۵", "date"),
        ("on 2026-11-23 we", "2026-11-23", "date"),
        ("ساعت 10:30 صبح", "10:30", "time"),
        ("DNS 192.168.1.1 بگذارید", "192.168.1.1", "ip"),
        ("نسخه v2.3.1 منتشر شد", "v2.3.1", "version"),
        ("خطای ERR-504 آمد", "ERR-504", "code"),
        ("ERR_CONNECTION_TIMED_OUT", "ERR_CONNECTION_TIMED_OUT", "code"),
        ("کد ORA-01017 بود", "ORA-01017", "code"),
        ("به status.academy.example بروید", "status", "latin"),
        ("ایمیل support@academy.example است", "support@academy.example", "email"),
        ("لینک https://academy.example/help. بعدی", "https://academy.example/help", "url"),
        (f"کتاب{ZWNJ}ها", f"کتاب{ZWNJ}ها", "fa"),
    ],
)
def test_special_tokens_are_kept_whole(text, token, kind):
    assert (token, kind) in kinds(text)


def test_lexical_terms_numbers_dates_codes():
    terms = lexical_terms("خطای ERR-504 در ۱۴۰۳/۰۲/۱۵ با مبلغ ۱٬۲۵۰٬۰۰۰ و ۲۰٪")
    assert "err-504" in terms and "err" in terms and "504" in terms
    assert "1403/2/15" in terms
    assert "1250000" in terms
    assert "20" in terms


def test_lexical_terms_folding_stopwords_and_stem():
    terms = lexical_terms(normalize_semantic("آموزش در دوره‌های مسئول كتاب‌ها"))
    assert "در" not in terms                         # stop word
    assert "اموزش" in terms                          # madda folded
    assert "دوره" in terms                           # plural stripped, ZWNJ removed
    assert "مسیول" in terms                          # ئ folded
    assert "کتاب" in terms                           # ك -> ک, plural stripped


def test_light_stem_keeps_short_words():
    assert "دفتر" in lexical_terms("دفتر")          # not stripped to "دف"


def test_english_terms_are_stemmed():
    terms = lexical_terms("Video buffering problems")
    assert "buffer" in terms and "video" in terms


# ---------------------------------------------------------------------------
# sentences (R4)
# ---------------------------------------------------------------------------


def test_sentence_boundaries_persian_punctuation():
    text = "بازگشت وجه ممکن است؟ بله! تا ۷ روز؛ سپس ۵۰٪. پایان"
    assert split_sentences(text) == ["بازگشت وجه ممکن است؟", "بله!", "تا ۷ روز؛", "سپس ۵۰٪.", "پایان"]


@pytest.mark.parametrize(
    "text",
    [
        "مبلغ ۱۲٫۵ میلیون است و 3.5 درصد کارمزد دارد.",
        "سرور 192.168.1.1 و نسخه v2.3.1 را بررسی کنید.",
        "به https://academy.example/help.html مراجعه کنید.",
        "تاریخ 1403.02.15 ثبت شد.",
        "For example, e.g. this works.",
        "تاریخ شمسی (ه.ش) معتبر است.",
    ],
)
def test_no_split_inside_protected_tokens(text):
    assert split_sentences(text) == [text]


def test_list_marker_is_not_a_sentence():
    assert split_sentences("1. ابتدا وارد شوید.\n2. سپس خارج شوید.") == [
        "1. ابتدا وارد شوید.",
        "2. سپس خارج شوید.",
    ]


def test_newline_is_a_boundary():
    assert split_sentences("خط اول\nخط دوم") == ["خط اول", "خط دوم"]
