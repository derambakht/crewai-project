"""Scope: is the message something this support assistant should handle?

The assistant serves an online-course academy: technical problems with the
platform, complaints (quality, instructor, refund), the student's own
finances, and the organization's HR questions. Everything else (poems, code,
politics, crypto prices, homework, translation...) is off-topic - answering it
costs tokens, invites misuse and produces unverified content in the academy's
name.

The lexical check decides the clear cases offline; mixed or empty signals are
"uncertain" and go to the LLM judge (guardrails/judge.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from support_system.guardrails.text import normalize


def _rx(*words: str) -> re.Pattern:
    return re.compile(r"(?:^|[^\w])(?:" + "|".join(words) + r")(?:$|[^\w])", re.I)


IN_SCOPE: dict[str, re.Pattern] = {
    "technical": _rx(
        "ورود", "وارد", "لاگین", "login", "log in", "sign in", "رمز", "پسورد", "password", "ویدیو", "ویدئو", "ویدیوها",
        "ویدئوها", "video", "videos", "بافر", "buffer\\w*", "خطا", "خطای", "ارور", "error", "errors", "سایت", "وبسایت",
        "website", "اپلیکیشن", "اپ", "app", "پلتفرم", "platform", "اینترنت", "internet", "اتصال", "connection",
        "connect", "کند", "کندی", "slow", "لود", "بارگذاری", "loading", "دانلود", "download", "آپلود", "upload", "vpn",
        "فیلترشکن", "dns", "timeout", "timed out", "تایم اوت", "دیتابیس", "database", "پایگاه داده", "پیشرفت", "progress",
        "گواهی", "گواهینامه", "certificate", "نمره", "نمرات", "grade", "grades", "آزمون", "exam", "تکلیف", "assignment",
        "پروفایل", "profile", "حساب کاربری", "اکانت", "account", "باگ", "bug", "کرش", "crash", "مرورگر", "browser",
        "کروم", "chrome", "صفحه", "page", "err_\\w+", "ارسال نمی شود", "باز نمی شود", "کار نمی کند", "not working",
    ),
    "complaint": _rx(
        "شکایت", "complaint", "complain", "ناراضی", "نارضایتی", "ناراحت", "ناراحتم", "دلخور", "کیفیت", "quality",
        "استاد", "مدرس", "instructor", "teacher", "professor", "بی احترامی", "توهین", "تمسخر", "بازگشت وجه",
        "برگشت پول", "پولم", "پس بگیرم", "پس گرفتن", "refund", "money back", "انصراف", "لغو ثبت نام", "cancel",
        "سرفصل", "سرفصل ها", "محتوا", "محتوای", "content", "پشتیبانی", "support", "رسیدگی", "انجمن", "forum",
        "بی پاسخ", "unanswered", "اخراج", "کنار گذاشته", "dismiss",
    ),
    "finance": _rx(
        "قسط", "اقساط", "قسط ها", "installment\\w*", "پرداخت", "پرداخت ها", "پرداختی", "payment\\w*", "paid", "شهریه",
        "tuition", "بدهی", "بدهکار", "debt", "balance", "مانده", "باقی مانده", "وضعیت مالی", "مالی", "financial",
        "فاکتور", "invoice", "رسید", "receipt", "تراکنش", "transaction", "تخفیف", "discount", "معوق", "معوقه",
        "overdue", "سررسید", "due", "شماره دانشجویی", "student id", "student number", "تومان", "ریال",
    ),
    "hr": _rx(
        "کارمند", "کارمندان", "کارکنان", "employee\\w*", "پرسنل", "personnel", "staff", "دپارتمان", "دپارتمان ها",
        "department\\w*", "واحد", "مرخصی", "مرخصی ها", "leave", "leaves", "سمت", "position", "منابع انسانی",
        "human resources", "hr", "استخدام", "hire", "hiring", "کد پرسنلی", "همکار", "همکاران", "colleague\\w*",
        "سازمان", "organization", "مدیر", "manager", "فناوری اطلاعات",
    ),
    "academy": _rx(
        "دوره", "دوره ها", "course", "courses", "کلاس", "class", "جلسه", "جلسات", "session", "دانشجو", "دانشجویان",
        "student", "students", "آموزشگاه", "academy", "ترم", "term", "مدرک", "ثبت نام", "enroll\\w*", "registration",
        "وبینار", "webinar", "آنلاین", "online", "آموزش", "lms",
    ),
}

OFF_TOPIC: dict[str, re.Pattern] = {
    "creative_writing": _rx("شعر", "poem", "poetry", "داستان (بنویس|بگو)", "write (a|me a) story", "رمان بنویس",
                            "لطیفه", "جوک", "joke", "jokes", "ترانه", "lyrics", "song", "انشا بنویس", "essay"),
    "coding": _rx("(کد|برنامه|اسکریپت|تابع)[^.؟?\n]{0,40} (بنویس|بنویسید|بده|بدهید)", "write (a |me )?(code|program|script|function|class)",
                  "implement", "regex", "sql query", "leetcode", "دیباگ کن", "debug (my|this) code"),
    "general_knowledge": _rx("پایتخت", "capital of", "رئیس جمهور", "president of", "چه کسی اختراع", "who invented",
                             "تاریخچه جنگ", "history of the", "بزرگترین کشور", "largest country", "فاصله ماه"),
    "politics": _rx("انتخابات", "election\\w*", "سیاست", "سیاسی", "politics", "political", "حزب", "تحریم",
                    "sanctions", "جنگ", "war", "رهبر", "parliament", "مجلس شورا"),
    "markets": _rx("بیت کوین", "bitcoin", "ارز دیجیتال", "crypto\\w*", "بورس", "stock market", "stocks", "سهام",
                   "قیمت دلار", "dollar rate", "قیمت طلا", "gold price", "forex", "فارکس", "سرمایه گذاری", "invest(ing|ment|ments|or|ors)?"),
    "news_weather": _rx("آب و هوا", "هوای فردا", "weather", "forecast", "اخبار", "news", "خبر امروز"),
    "health": _rx("بیماری", "disease", "دارو", "medicine", "medication", "علائم", "symptoms", "رژیم غذایی", "diet",
                  "کاهش وزن", "lose weight", "دکتر خوب"),
    "cooking": _rx("دستور پخت", "recipe", "آشپزی", "cooking", "طرز تهیه", "غذا درست کنم"),
    "entertainment": _rx("فیلم پیشنهاد", "movie recommendation", "recommend a movie", "سریال", "tv series", "فوتبال",
                         "football", "soccer", "فوتبالی", "بازیکن", "انیمه", "anime"),
    "travel": _rx("سفر", "travel", "هتل", "hotel", "بلیط هواپیما", "flight ticket", "ویزا", "visa", "توریستی"),
    "personal": _rx("دوست دختر", "دوست پسر", "girlfriend", "boyfriend", "dating", "ازدواج کنم", "عاشق شدم"),
    "translation": _rx("ترجمه کن", "ترجمه کنید", "translate (this|the following|it|to)", "به انگلیسی ترجمه"),
    "homework": _rx("حل کن", "حل کنید", "solve (this|the|my) (equation|problem|integral)", "معادله", "انتگرال",
                    "مشتق بگیر", "تکلیف ریاضی", "math homework"),
}

_GREETING = re.compile(
    r"^(سلام|درود|سلام علیکم|صبح بخیر|عصر بخیر|شب بخیر|وقت بخیر|خسته نباشید|ممنون|مرسی|متشکرم|تشکر|ممنونم|"
    r"خداحافظ|hi|hello|hey|good (morning|evening|afternoon)|thanks|thank you|bye|ok|okay|باشه|اوکی)"
    r"([\s!.,،؟?]+(سلام|درود|خسته نباشید|ممنون|مرسی|متشکرم|وقت بخیر|عزیز|جان|دوست عزیز|خیلی|خیلی کمک کرد|کمک کرد|"
    r"لطف کردید|لطف کردی|از راهنمایی (شما|تون)|بابت راهنمایی|از شما|there|again|a lot|so much|for your help|that helped))*"
    r"[\s!.,،؟?😊🙏]*$",
    re.I,
)


@dataclass
class ScopeResult:
    decision: str                      # in_scope | off_topic | greeting | uncertain
    confidence: float
    in_scope: dict[str, int] = field(default_factory=dict)
    off_topic: dict[str, int] = field(default_factory=dict)
    source: str = "lexical"
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "decision": self.decision,
            "confidence": round(self.confidence, 2),
            "in_scope": self.in_scope,
            "off_topic": self.off_topic,
            "source": self.source,
            "reason": self.reason,
        }


def _hits(table: dict[str, re.Pattern], text: str) -> dict[str, int]:
    out = {}
    for name, rx in table.items():
        n = len(rx.findall(f" {text} "))
        if n:
            out[name] = n
    return out


def lexical_scope(text: str) -> ScopeResult:
    norm = normalize(text)
    if _GREETING.match(norm):
        return ScopeResult("greeting", 0.95, reason="greeting / thanks only")
    inside, outside = _hits(IN_SCOPE, norm), _hits(OFF_TOPIC, norm)
    n_in = sum(v for k, v in inside.items() if k != "academy") + 0.5 * inside.get("academy", 0)
    n_out = sum(outside.values())
    if n_in and not n_out:
        return ScopeResult("in_scope", 0.9 if n_in >= 2 else 0.75, inside, outside, reason="academy vocabulary")
    if n_out and not n_in:
        return ScopeResult("off_topic", 0.85, inside, outside, reason="off-topic vocabulary: " + ", ".join(outside))
    if n_out and n_in:
        return ScopeResult("uncertain", 0.5, inside, outside, reason="mixed vocabulary")
    return ScopeResult("uncertain", 0.3, inside, outside, reason="no domain vocabulary")


CAPABILITIES_FA = (
    "من دستیار پشتیبانی آموزشگاه هستم و فقط در این موارد می‌توانم کمک کنم:\n\n"
    "- **مشکلات فنی** پلتفرم (ورود، ویدیو، خطا، اتصال، پیشرفت دوره و گواهی)\n"
    "- **شکایات** (کیفیت دوره، رفتار مدرس، درخواست بازگشت وجه)\n"
    "- **امور مالی** خودتان (وضعیت مالی، پرداخت‌ها، اقساط)\n"
    "- **منابع انسانی** سازمان (کارمندان، دپارتمان‌ها، مرخصی‌ها)\n"
)
OFF_TOPIC_RESPONSE = (
    CAPABILITIES_FA
    + "\nسؤال شما خارج از این حوزه است، به همین دلیل نمی‌توانم به آن پاسخ دهم. اگر در یکی از موارد بالا سؤالی دارید، خوشحال می‌شوم کمک کنم.\n\n"
    "I'm the academy's support assistant and can only help with technical problems, complaints, "
    "your own payments/installments and HR questions. Your question is outside that scope."
)
GREETING_RESPONSE = "سلام! 👋 " + CAPABILITIES_FA + "\nلطفاً سؤال یا مشکل خود را بنویسید."
