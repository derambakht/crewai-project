"""Uploaded document formats: PDF (Word export, kashida, scans), Word, Excel, CSV, images.

docs/rag-upload-design.md. Tests marked `ocr` run the local OCR model (~20-30 s
per page on a laptop CPU); skip them with: pytest -m "not ocr".
"""

import datetime as dt
from pathlib import Path

import pytest

from support_system.rag.extract.ocr import OcrLine, group_rows, is_unreadable
from support_system.rag.extract.quality import repair_justified, repair_ocr, text_health
from support_system.rag.loaders import load_document
from support_system.rag.persian import fold_lexical, normalize_semantic
from support_system.rag.uploads import UploadError, safe_filename, validate_upload

FIXTURES = Path(__file__).parent / "fixtures"


def key(text: str) -> str:
    """Comparable form: semantic normalization, folded letters, no spaces/ZWNJ."""
    return "".join(fold_lexical(normalize_semantic(text)).split())


def contains(doc_text: str, *phrases: str) -> bool:
    k = key(doc_text)
    return all(key(p) in k for p in phrases)


# ---------------------------------------------------------------------------
# health score and repairs
# ---------------------------------------------------------------------------
def test_health_accepts_prose_and_rejects_broken_layers():
    good = "دانشجو می‌تواند حداکثر تا ۳۰ روز پس از تاریخ خرید درخواست انصراف بدهد و در صورتی که کمتر از ۵۰٪ دوره را دیده باشد."
    kashida = "ا جججج نا جججج ا ورد اججججد و ردر ججججت زا ججججپ زور ۳۰ ججججت ااججججث اججججنا ت یججججشناد"
    reversed_ = (
        "یتروص رد و دهدب فارصنا تساوخرد دیرخ خیرات زا سپ زور ۳۰ ات رثکادح دناوتیم وجشناد "
        "هک رتمک زا ۵۰٪ هرود ار هدهاشم هدرک دشاب ۵۰٪ غلبم یتخادرپ ینعی لایر هب باسح وا هدنادرگزاب دوشیم"
    )
    assert text_health(good).healthy
    assert text_health(kashida).score == 0
    assert not text_health(reversed_).healthy
    assert text_health("").script == "none"
    assert text_health("Video buffering or stuck loading on the course page").healthy


def test_repair_tatweel_gaps_and_lone_letters():
    fixed, notes = repair_justified("کـــ  ـتاب و دفـ ـتر")
    assert fixed == "کتاب و دفتر" and notes
    split = "ک تاب ه ای د انشجو ب ه د وره ه ای ا ین ج ا"
    fixed, notes = repair_justified(split)
    assert "کتاب" in fixed.split() and notes
    normal = "دانشجو و استاد در کلاس هستند و درس می‌خوانند"
    assert repair_justified(normal) == (normal, [])


def test_repair_ocr_thousands_separator():
    assert repair_ocr("پرداخت ٤٠٠،٠٠٠ ريال، سپس") == "پرداخت ٤٠٠٬٠٠٠ ريال، سپس"


# ---------------------------------------------------------------------------
# OCR line order (right to left)
# ---------------------------------------------------------------------------
def test_group_rows_reads_persian_right_to_left_and_latin_left_to_right():
    boxes = [
        OcrLine("دوم", 0.9, 100, 10, 200, 40),      # left box of a Persian row
        OcrLine("اول", 0.9, 300, 12, 400, 42),      # right box: read first
        OcrLine("second", 0.9, 300, 60, 400, 90),
        OcrLine("first", 0.9, 100, 61, 200, 91),
        OcrLine("پاراگراف بعدی", 0.9, 100, 200, 400, 230),
    ]
    lines = group_rows(boxes)
    assert [l.text for l in lines] == ["اول دوم", "first second", "پاراگراف بعدی"]
    assert lines[2].new_para and not lines[1].new_para


def test_unreadable_lines_are_detected():
    assert is_unreadable(OcrLine("يو ي ي ي ي و ي ي له ع", 0.58))
    assert not is_unreadable(OcrLine("ماده ۱ شرایط شرکت در آزمون", 0.58))
    assert not is_unreadable(OcrLine("و ی ی ی ی", 0.95))


# ---------------------------------------------------------------------------
# PDFs exported by Microsoft Word (real fixtures)
# ---------------------------------------------------------------------------
def test_word_pdf_justified_uses_text_layer():
    doc = load_document(FIXTURES / "word_justify_both.pdf", "w.pdf", use_cache=False)
    page = doc.report.pages[0]
    assert page.method == "text" and page.score > 0.9
    assert contains(doc.plain_text(), "دانشجو می‌تواند حداکثر تا ۳۰ روز", "۱٬۲۵۰٬۰۰۰ ریال", "ERR-504")
    assert doc.sections[0].path == ["ماده ۳ - بازگشت بخشی از وجه"]


def test_word_pdf_kashida_layer_is_detected_as_broken():
    doc = load_document(FIXTURES / "word_justify_kashida.pdf", "k.pdf", ocr="off", use_cache=False)
    page = doc.report.pages[0]
    assert page.score is not None and page.score < 0.45
    assert any("OCR در دسترس نیست" in w for w in page.warnings)


@pytest.mark.ocr
def test_word_pdf_kashida_is_read_with_ocr():
    doc = load_document(FIXTURES / "word_justify_kashida.pdf", "k.pdf", ocr="local", use_cache=False)
    page = doc.report.pages[0]
    assert page.method == "ocr" and page.score > 0.8
    assert contains(doc.plain_text(), "دانشجو", "حداکثر تا ۳۰ روز", "درخواست انصراف")
    assert not any("جججج" in b.text for s in doc.sections for b in s.blocks)


@pytest.mark.ocr
def test_scanned_pdf_is_ocrd():
    doc = load_document(FIXTURES / "scan_exam.pdf", "s.pdf", ocr="local", use_cache=False)
    page = doc.report.pages[0]
    assert page.method == "ocr"
    assert contains(doc.plain_text(), "شرایط شرکت در آزمون نهایی", "هر دانشجو برای هر دوره ۳ فرصت", "۱۰ دقیقه")
    assert "صفحه 1" not in doc.plain_text()  # page number dropped


def test_scanned_pdf_without_ocr_is_reported_empty():
    doc = load_document(FIXTURES / "scan_exam.pdf", "s.pdf", ocr="off", use_cache=False)
    assert doc.report.pages[0].method == "empty"
    assert doc.sections == []


@pytest.mark.ocr
def test_image_is_ocrd():
    doc = load_document(FIXTURES / "scan_exam_top.jpg", "i.jpg", use_cache=False)
    assert doc.report.kind == "image" and doc.report.pages[0].method == "ocr"
    assert contains(doc.plain_text(), "آزمون نهایی", "پیشرفت دانشجو")


# ---------------------------------------------------------------------------
# Word .docx
# ---------------------------------------------------------------------------
def _docx(path: Path) -> Path:
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc = Document()
    doc.core_properties.title = "آیین‌نامه داخلی"
    doc.add_heading("فصل اول", level=1)
    doc.add_heading("ماده ۱ - تعاریف", level=2)
    p = doc.add_paragraph("دانشجو مي‌تواند تا ۷ روز انصراف دهد.")
    deleted = OxmlElement("w:del")
    run = OxmlElement("w:r")
    dtext = OxmlElement("w:delText")
    dtext.text = " متن حذف‌شده"
    run.append(dtext)
    deleted.append(run)
    p._p.append(deleted)
    doc.add_paragraph("مورد اول فهرست", style="List Bullet")
    table = doc.add_table(rows=3, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "مهلت", "مبلغ"
    table.cell(1, 0).text, table.cell(1, 1).text = "۷ روز", "۱۰۰٪"
    merged = table.cell(2, 0).merge(table.cell(2, 1))
    merged.text = "بیش از ۳۰ روز: بازگشت ندارد"
    # a paragraph inside a content control (w:sdt), common in templates
    sdt, content = OxmlElement("w:sdt"), OxmlElement("w:sdtContent")
    inner = doc.add_paragraph("متن داخل کنترل محتوا")._p
    content.append(inner)
    sdt.append(content)
    doc.element.body.insert(len(doc.element.body) - 1, sdt)
    doc.add_heading("فصل دوم", level=1)
    doc.add_paragraph("متن فصل دوم")
    out = path / "rules.docx"
    doc.save(out)
    return out


def test_docx_structure(tmp_path):
    doc = load_document(_docx(tmp_path), "rules.docx")
    assert doc.title == "آیین‌نامه داخلی"
    paths = [s.path for s in doc.sections]
    assert ["فصل اول", "ماده ۱ - تعاریف"] in paths and ["فصل دوم"] in paths
    blocks = {b.kind: b.text for s in doc.sections for b in s.blocks}
    assert "حذف‌شده" not in doc.plain_text()             # tracked deletion not read
    assert "مي" not in doc.plain_text()                  # Arabic yeh normalized
    assert blocks["list"] == "مورد اول فهرست"
    assert blocks["table"].splitlines()[2] == "| بیش از ۳۰ روز: بازگشت ندارد |"  # merged cell once
    assert "متن داخل کنترل محتوا" in doc.plain_text()


def test_real_word_docx_fixture():
    doc = load_document(FIXTURES / "word_rtl.docx", "w.docx")
    assert contains(doc.plain_text(), "دانشجو می‌تواند حداکثر تا ۳۰ روز")
    assert any(b.kind == "table" and "مبلغ قابل بازگشت" in b.text for s in doc.sections for b in s.blocks)


# ---------------------------------------------------------------------------
# Excel and CSV
# ---------------------------------------------------------------------------
def test_xlsx_sheets_merged_hidden_and_formats(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "اقساط"
    ws.append(["شماره دانشجویی", "مبلغ", "سررسید", "وضعیت"])
    ws.append([1001, 1250000.0, dt.datetime(2026, 3, 21), "پرداخت‌شده"])
    ws.append([1002, 0.125, "۱۴۰۵/۰۲/۱۵", "#N/A"])
    ws.append([1003, 50000, None, "معوق"])
    ws.row_dimensions[4].hidden = True
    ws.append(["توضیح", None, None, None])
    ws.merge_cells("A5:D5")
    hidden = wb.create_sheet("محرمانه")
    hidden.append(["رمز", "123"])
    hidden.sheet_state = "hidden"
    path = tmp_path / "book.xlsx"
    wb.save(path)

    doc = load_document(path, "book.xlsx")
    assert [s.path for s in doc.sections] == [["اقساط"]]
    rows = doc.sections[0].blocks[0].text.splitlines()
    assert rows[0] == "| شماره دانشجویی | مبلغ | سررسید | وضعیت |"
    assert rows[1] == "| 1001 | 1250000 | 2026-03-21 | پرداخت‌شده |"
    assert rows[2] == "| 1002 | 0.125 | ۱۴۰۵/۰۲/۱۵ |  |"           # formula error dropped
    assert "1003" not in doc.plain_text()                            # hidden row
    assert rows[3].count("توضیح") == 4                                # merged cell filled
    assert "محرمانه" not in doc.plain_text()
    assert any("پنهان" in w for w in doc.report.warnings)


def test_csv_windows_1256_and_semicolon(tmp_path):
    # Windows-1256 has no Persian ی/ک: legacy files use the Arabic letters ي/ك.
    path = tmp_path / "list.csv"
    path.write_bytes("نام;مبلغ;توضيح\nعلي;1200;قسط اول\nسارا;3400;كارمزد\n".encode("cp1256"))
    doc = load_document(path, "list.csv")
    rows = doc.sections[0].blocks[0].text.splitlines()
    assert rows[0] == "| نام | مبلغ | توضیح |"                       # ي -> ی
    assert rows[2] == "| سارا | 3400 | کارمزد |"                       # ك -> ک
    assert any("cp1256" in w for w in doc.report.pages[0].warnings)


def test_csv_utf8_bom(tmp_path):
    path = tmp_path / "u.csv"
    path.write_bytes("﻿عنوان,مقدار\nمهلت,۷ روز\n".encode("utf-8"))
    doc = load_document(path, "u.csv")
    assert doc.sections[0].blocks[0].text.splitlines()[1] == "| مهلت | ۷ روز |"


# ---------------------------------------------------------------------------
# upload validation
# ---------------------------------------------------------------------------
def test_safe_filename_keeps_persian_and_strips_paths():
    assert safe_filename("آیین‌نامه مالی ۱۴۰۵.PDF") == "آیین‌نامه_مالی_۱۴۰۵.pdf"
    assert safe_filename("..\\..\\windows/system32/evil<>.docx") == "evil_.docx"


def test_validate_upload_rejects_bad_files():
    big = 10 * 1024 * 1024
    with pytest.raises(UploadError, match="docx"):
        validate_upload("old.doc", b"\xd0\xcf\x11\xe0", big)
    with pytest.raises(UploadError, match="همخوانی"):
        validate_upload("fake.pdf", b"MZ\x90\x00 not a pdf", big)
    with pytest.raises(UploadError, match="پشتیبانی"):
        validate_upload("run.exe", b"MZ", big)
    with pytest.raises(UploadError, match="حجم"):
        validate_upload("big.pdf", b"%PDF-" + b"0" * 100, 50)
    with pytest.raises(UploadError, match="Office"):
        validate_upload("x.docx", b"PK\x03\x04garbage", big)
    assert validate_upload("ok.pdf", (FIXTURES / "word_justify_both.pdf").read_bytes(), big) == ".pdf"
    assert validate_upload("ok.docx", (FIXTURES / "word_rtl.docx").read_bytes(), big) == ".docx"
