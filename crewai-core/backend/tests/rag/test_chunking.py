"""Loaders and structure-aware chunking (docs/rag-design.md, section 5)."""

from pathlib import Path

from support_system.rag.chunker import chunk_document
from support_system.rag.loaders import (
    load_document,
    pre_reverse_ligatures,
    visual_to_logical,
)
from support_system.rag.persian import PROTECTED_KINDS, tokenize

KNOWLEDGE = Path(__file__).resolve().parents[2] / "knowledge"


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_markdown_structure(tmp_path):
    md = write(
        tmp_path,
        "doc.md",
        "# عنوان سند\n\nمقدمه.\n\n## ماده ۱\n\nمتن ماده یک.\n\n### تبصره ۱\n\n- مورد اول\n- مورد دوم\n\n"
        "| مهلت | درصد |\n|---|---|\n| ۷ روز | ۱۰۰٪ |\n",
    )
    doc = load_document(md, "doc.md")
    assert doc.title == "عنوان سند"
    paths = [s.path for s in doc.sections]
    assert paths == [[], ["ماده ۱"], ["ماده ۱", "تبصره ۱"]]
    kinds = [b.kind for b in doc.sections[2].blocks]
    assert kinds == ["list", "list", "table"]
    assert "|---|" not in doc.sections[2].blocks[2].text


def test_chunks_never_cross_sections_and_keep_section_path():
    doc = load_document(KNOWLEDGE / "fa" / "refund_policy.md", "fa/refund_policy.md")
    chunks = chunk_document(doc)
    tabsare = [c for c in chunks if "تبصره ۱" in c.section]
    assert tabsare and tabsare[0].section == "ماده ۳ - بازگشت بخشی از وجه › تبصره ۱ - دوره‌های قسطی"
    assert all("ماده ۲" not in c.text or "ماده ۲" in c.section or "طبق ماده ۲" in c.text or "مشمول ماده ۲" in c.text for c in chunks)


def test_chunk_size_limits_and_no_cut_inside_tokens(tmp_path):
    sentence = "مبلغ ۱٬۲۵۰٬۰۰۰ ریال تا تاریخ ۱۴۰۳/۰۲/۱۵ با کد ERR-504 و نشانی https://academy.example/help پرداخت می‌شود."
    md = write(tmp_path, "long.md", "# سند\n\n## بخش\n\n" + " ".join([sentence] * 40))
    doc = load_document(md, "long.md")
    chunks = chunk_document(doc, target_chars=300, max_chars=450, overlap_chars=200)
    assert len(chunks) > 5
    for c in chunks:
        assert len(c.text) <= 450
        protected = [t.text for t in tokenize(c.text) if t.kind in PROTECTED_KINDS]
        for token in ("۱٬۲۵۰٬۰۰۰", "۱۴۰۳/۰۲/۱۵", "ERR-504", "https://academy.example/help"):
            # every occurrence of a protected token stays whole
            assert c.text.count(token) == protected.count(token)


def test_very_long_sentence_is_cut_on_whitespace_only(tmp_path):
    words = [f"کلمه{i}" for i in range(400)] + ["۱۲٫۵"]
    md = write(tmp_path, "s.md", "# سند\n\n" + " ".join(words))
    chunks = chunk_document(load_document(md, "s.md"), target_chars=200, max_chars=300)
    rebuilt = " ".join(c.text for c in chunks).split()
    assert rebuilt == words or set(words) <= set(rebuilt)
    assert any("۱۲٫۵" in c.text.split() for c in chunks)


def test_overlap_repeats_last_short_sentence(tmp_path):
    sentences = [f"جمله شماره {i} درباره بازگشت وجه است." for i in range(30)]
    md = write(tmp_path, "o.md", "# سند\n\n" + " ".join(sentences))
    chunks = chunk_document(load_document(md, "o.md"), target_chars=200, max_chars=300, overlap_chars=200)
    for prev, nxt in zip(chunks, chunks[1:]):
        last_sentence = prev.text.split("است.")[-2].strip() + " است."
        assert nxt.text.startswith(last_sentence)


def test_big_table_repeats_header(tmp_path):
    rows = "\n".join(f"| ردیف {i} | مقدار {i} درصد |" for i in range(60))
    md = write(tmp_path, "t.md", f"# سند\n\n## جدول\n\n| ستون اول | ستون دوم |\n|---|---|\n{rows}\n")
    chunks = chunk_document(load_document(md, "t.md"), target_chars=200, max_chars=400)
    assert len(chunks) > 1
    assert all(c.text.startswith("| ستون اول | ستون دوم |") for c in chunks)


def test_visual_order_reorder():
    assert visual_to_logical("هجو تشگزاب - ۳ هدام") == "ماده ۳ - بازگشت وجه"
    assert visual_to_logical(".دیهد شرازگ ار ERR-504 یاطخ") == "خطای ERR-504 را گزارش دهید."
    line = "شالت"  # glyphs: ش + "لا" ligature + ت (visual order)
    chars = [{"text": "ش"}, {"text": "لا"}, {"text": "ت"}]
    assert visual_to_logical(pre_reverse_ligatures(line, chars)) == "تلاش"


def test_persian_pdf_is_extracted_in_logical_order():
    doc = load_document(KNOWLEDGE / "fa" / "exam_certificate_rules.pdf", "fa/exam_certificate_rules.pdf")
    text = " ".join(b.text for s in doc.sections for b in s.blocks)
    assert doc.title == "آیین‌نامه آزمون نهایی و صدور گواهی‌نامه"
    assert doc.pages == 2
    for phrase in ("نمره قبولی آزمون نهایی ۷۰ از ۱۰۰ است", "۳ فرصت", "۴۰۰٬۰۰۰ ریال", "CRT-۱۴۰۵-xxxxxx", "تلاش", "اعلام"):
        assert phrase in text
    assert "آکادمی آموزش آنلاین" not in text  # running header removed
    assert "صفحه" not in text                 # footer removed
    pages = {b.page for s in doc.sections for b in s.blocks}
    assert pages == {1, 2}


def test_english_pdf_sections():
    doc = load_document(KNOWLEDGE / "network_troubleshooting_guide.pdf", "net.pdf")
    assert doc.title.startswith("Network Troubleshooting Guide")
    assert [s.path[0][:6] for s in doc.sections] == ["NET-01", "NET-02", "NET-03", "NET-04", "NET-05"]
