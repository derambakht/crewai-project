"""Generate the sample Persian PDF used to test RAG on Persian PDFs.

    python scripts/generate_persian_pdf.py [--font path/to/font.ttf]

Needs a TrueType font with Persian glyphs (Tahoma on Windows, or e.g.
Vazirmatn / DejaVu Sans) and `uharfbuzz` for Persian text shaping
(pip install uharfbuzz). The PDF stores glyphs in visual order, like most
real Persian PDFs, so it exercises the right-to-left repair of the loader.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from fpdf import FPDF

OUT = Path(__file__).resolve().parent.parent / "knowledge" / "fa" / "exam_certificate_rules.pdf"
TITLE = "آیین‌نامه آزمون نهایی و صدور گواهی‌نامه"
HEADER = "آکادمی آموزش آنلاین - آیین‌نامه آزمون"

SECTIONS = [
    ("ماده ۱ - شرایط شرکت در آزمون نهایی", [
        "آزمون نهایی هر دوره وقتی فعال می‌شود که پیشرفت دانشجو در دوره دست‌کم ۸۰٪ باشد.",
        "هر دانشجو برای هر دوره ۳ فرصت شرکت در آزمون نهایی دارد و بین دو تلاش باید دست‌کم ۲۴ ساعت فاصله باشد.",
        "پس از استفاده از هر ۳ فرصت، فعال شدن فرصت جدید فقط با درخواست به پشتیبانی آموزشی و پرداخت ۴۰۰٬۰۰۰ ریال امکان‌پذیر است.",
    ]),
    ("ماده ۲ - نمره قبولی", [
        "نمره قبولی آزمون نهایی ۷۰ از ۱۰۰ است و بالاترین نمره از میان تلاش‌های دانشجو ملاک قرار می‌گیرد.",
        "نمره آزمون‌های میان‌دوره‌ای در صدور گواهی‌نامه اثری ندارد ولی در کارنامه دانشجو نمایش داده می‌شود.",
    ]),
    ("ماده ۳ - زمان و قطع اتصال", [
        "مدت آزمون نهایی ۹۰ دقیقه است و زمان‌سنج با شروع آزمون فعال می‌شود.",
        "اگر اتصال اینترنت دانشجو قطع شود، تا ۱۰ دقیقه پس از قطع اتصال می‌تواند با ورود دوباره، آزمون را از همان پرسش ادامه دهد؛ زمان قطع اتصال از زمان آزمون کسر نمی‌شود.",
        "قطع اتصال بیش از ۱۰ دقیقه به معنای پایان آزمون است و پاسخ‌های ثبت‌شده تا آن لحظه تصحیح می‌شوند.",
    ]),
    ("ماده ۴ - تخلف در آزمون", [
        "باز کردن هم‌زمان آزمون در بیش از یک دستگاه یا مرورگر تخلف محسوب می‌شود و آن تلاش با نمره صفر بسته می‌شود.",
        "در صورت تکرار تخلف، دسترسی دانشجو به آزمون آن دوره به مدت ۳۰ روز مسدود می‌شود.",
    ]),
    ("ماده ۵ - صدور گواهی‌نامه", [
        "گواهی‌نامه زمانی صادر می‌شود که پیشرفت دوره ۱۰۰٪ و نمره آزمون نهایی دست‌کم ۷۰ باشد.",
        "گواهی‌نامه الکترونیکی حداکثر ۳۰ دقیقه پس از احراز شرایط در پروفایل دانشجو نمایش داده می‌شود.",
        "هر گواهی‌نامه یک کد اعتبارسنجی با قالب CRT-۱۴۰۵-xxxxxx دارد که در نشانی verify.academy.example قابل استعلام است.",
    ]),
    ("ماده ۶ - درخواست تجدیدنظر در نمره", [
        "دانشجو می‌تواند تا ۷۲ ساعت پس از اعلام نتیجه، درخواست تجدیدنظر ثبت کند.",
        "نتیجه تجدیدنظر حداکثر ظرف ۵ روز کاری اعلام می‌شود و نمره پس از تجدیدنظر قطعی است.",
    ]),
    ("ماده ۷ - گواهی‌نامه چاپی", [
        "دانشجو می‌تواند نسخه چاپی گواهی‌نامه را با پرداخت ۲۵۰٬۰۰۰ ریال درخواست کند.",
        "گواهی‌نامه چاپی ظرف ۱۰ روز کاری با پست پیشتاز ارسال می‌شود و کد رهگیری پستی برای دانشجو پیامک می‌شود.",
    ]),
]


def find_font(explicit: str | None) -> tuple[str, str | None]:
    candidates = [
        explicit,
        os.getenv("FA_FONT_PATH"),
        r"C:\Windows\Fonts\tahoma.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Tahoma.ttf",
    ]
    for path in candidates:
        if path and Path(path).exists():
            bold = Path(path).with_name("tahomabd.ttf")
            return path, str(bold) if bold.exists() else None
    raise SystemExit("No Persian font found. Pass --font path/to/font.ttf")


class PersianPDF(FPDF):
    def header(self):
        self.set_font("fa", "", 8)
        self.set_text_color(130)
        self.cell(0, 8, HEADER, align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0)

    def footer(self):
        self.set_y(-12)
        self.set_font("fa", "", 8)
        self.cell(0, 8, f"صفحه {self.page_no()}", align="C")


def build(font: str, bold: str | None) -> Path:
    pdf = PersianPDF()
    pdf.add_font("fa", "", font)
    pdf.add_font("fa", "B", bold or font)
    pdf.set_text_shaping(use_shaping_engine=True, direction="rtl", script="arab", language="fas")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("fa", "B", 16)
    pdf.multi_cell(0, 11, TITLE, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    for i, (heading, paragraphs) in enumerate(SECTIONS):
        if i == 4:
            pdf.add_page()  # two pages: exercises page numbers and running headers
        pdf.set_font("fa", "B", 12)
        pdf.multi_cell(0, 9, heading, align="R", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("fa", "", 10)
        for paragraph in paragraphs:
            pdf.multi_cell(0, 7, paragraph, align="R", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        pdf.ln(2)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(OUT))
    return OUT


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font")
    args = parser.parse_args()
    print("created", build(*find_font(args.font)))
