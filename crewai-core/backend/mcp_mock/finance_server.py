"""Mock Finance MCP server.

Offline stand-in for the real finance MCP server (academy-finance), with the
same tools, arguments and response fields, backed by fake data. Used
automatically when FINANCE_MCP_URL is empty in `.env`.

    search_students(query)                      -> students matching name / national code / mobile
    get_student_financial_status(studentId)     -> totals, overdue amount, next installment, per-course summary
    get_student_payments(studentId)             -> payments, newest first
    get_student_installments(studentId, status) -> installments (Paid / PartiallyPaid / Pending / Overdue)

Unknown students raise an error ("student not found"). Amounts are in Toman.

Run modes:
    python mcp_mock/finance_server.py                 # stdio
    python mcp_mock/finance_server.py --http 8001     # streamable HTTP at http://127.0.0.1:8001/mcp

Test students: 1 (on track), 2 (one overdue installment), 3 (fully paid)
"""

import argparse
from typing import Optional

from mcp.server.fastmcp import FastMCP

STATUS_TITLES = {
    "Paid": "پرداخت شده",
    "PartiallyPaid": "پرداخت ناقص",
    "Pending": "در انتظار پرداخت",
    "Overdue": "معوق",
}
METHOD_TITLES = {"Online": "درگاه اینترنتی", "Card": "کارتخوان", "Cash": "نقدی"}


def _inst(id, number, due, due_fa, amount, paid, status, days_overdue=None, course="برنامه‌نویسی پایتون", enrollment=1):
    return {
        "id": id, "enrollmentId": enrollment, "courseTitle": course, "number": number,
        "dueDate": due, "dueDatePersian": due_fa, "amount": amount, "paidAmount": paid,
        "remainingAmount": amount - paid, "status": status, "statusTitle": STATUS_TITLES[status],
        "daysOverdue": days_overdue,
    }


def _pay(id, course, inst_id, inst_no, amount, at, at_fa, method, ref):
    return {
        "id": id, "courseTitle": course, "installmentId": inst_id, "installmentNumber": inst_no,
        "amount": amount, "paidAt": at, "paidAtPersian": at_fa, "method": method,
        "methodTitle": METHOD_TITLES[method], "referenceNumber": ref,
    }


STUDENTS = {
    1: {
        "fullName": "علی رضایی", "nationalCode": "0012345678", "mobile": "09121234567",
        "installments": [
            _inst(1, 1, "2026-09-02", "1405/06/11", 4_000_000, 4_000_000, "Paid"),
            _inst(2, 2, "2026-10-02", "1405/07/10", 4_000_000, 4_000_000, "Paid"),
            _inst(3, 3, "2026-12-02", "1405/09/11", 4_000_000, 0, "Pending"),
        ],
        "payments": [
            _pay(2, "برنامه‌نویسی پایتون", 2, 2, 4_000_000, "2026-09-30T10:30:00", "1405/07/08", "Online", "TRX-1002"),
            _pay(1, "برنامه‌نویسی پایتون", 1, 1, 4_000_000, "2026-09-02T10:30:00", "1405/06/11", "Card", "TRX-1001"),
        ],
    },
    2: {
        "fullName": "سارا محمدی", "nationalCode": "0023456789", "mobile": "09129876543",
        "installments": [
            _inst(4, 1, "2026-08-15", "1405/05/24", 5_000_000, 5_000_000, "Paid", course="علم داده", enrollment=2),
            _inst(5, 2, "2026-09-15", "1405/06/24", 5_000_000, 2_000_000, "PartiallyPaid", course="علم داده", enrollment=2),
            _inst(6, 3, "2026-10-15", "1405/07/23", 5_000_000, 0, "Overdue", 18, course="علم داده", enrollment=2),
            _inst(7, 4, "2026-11-15", "1405/08/24", 5_000_000, 0, "Pending", course="علم داده", enrollment=2),
        ],
        "payments": [
            _pay(4, "علم داده", 5, 2, 2_000_000, "2026-09-20T14:00:00", "1405/06/29", "Online", "TRX-2002"),
            _pay(3, "علم داده", 4, 1, 5_000_000, "2026-08-15T09:15:00", "1405/05/24", "Cash", "TRX-2001"),
        ],
    },
    3: {
        "fullName": "رضا کریمی", "nationalCode": "0034567890", "mobile": "09351112233",
        "installments": [
            _inst(8, 1, "2026-07-01", "1405/04/10", 9_000_000, 9_000_000, "Paid", course="شبکه +Network", enrollment=3),
        ],
        "payments": [
            _pay(5, "شبکه +Network", 8, 1, 9_000_000, "2026-07-01T11:00:00", "1405/04/10", "Online", "TRX-3001"),
        ],
    },
}

mcp = FastMCP("academy-finance")


def _student(student_id: int) -> dict:
    student = STUDENTS.get(student_id)
    if not student:
        raise ValueError(f"دانشجویی با شناسه {student_id} پیدا نشد.")
    return student


@mcp.tool()
def search_students(query: Optional[str] = None) -> list[dict]:
    """جستجوی دانشجویان آموزشگاه با نام، کد ملی یا شماره موبایل. شناسه (id) دانشجو را برمی‌گرداند."""
    q = (query or "").strip()
    return [
        {"id": sid, "fullName": s["fullName"], "nationalCode": s["nationalCode"], "mobile": s["mobile"]}
        for sid, s in STUDENTS.items()
        if not q or q in s["fullName"] or q in s["nationalCode"] or q in s["mobile"]
    ]


@mcp.tool()
def get_student_financial_status(studentId: int) -> dict:
    """خلاصه وضعیت مالی یک دانشجو: کل شهریه، مبلغ پرداخت‌شده، مانده بدهی، مبلغ و تعداد اقساط معوق،
    قسط بعدی و خلاصه هر دوره. همه مبالغ به تومان است."""
    s = _student(studentId)
    insts = s["installments"]
    overdue = [i for i in insts if i["status"] == "Overdue"]
    upcoming = [i for i in insts if i["status"] in ("Pending", "PartiallyPaid")]
    total = sum(i["amount"] for i in insts)
    paid = sum(i["paidAmount"] for i in insts)
    if paid >= total:
        status, title = "Settled", "تسویه شده"
    elif overdue:
        status, title = "HasOverdue", "دارای قسط معوق"
    else:
        status, title = "OnTrack", "خوش‌حساب (بدون قسط معوق)"

    courses = {}
    for i in insts:
        c = courses.setdefault(i["enrollmentId"], {
            "enrollmentId": i["enrollmentId"], "courseTitle": i["courseTitle"], "totalAmount": 0,
            "paidAmount": 0, "remainingAmount": 0, "installmentsCount": 0, "paidInstallmentsCount": 0,
        })
        c["totalAmount"] += i["amount"]
        c["paidAmount"] += i["paidAmount"]
        c["remainingAmount"] += i["remainingAmount"]
        c["installmentsCount"] += 1
        c["paidInstallmentsCount"] += i["status"] == "Paid"

    return {
        "studentId": studentId, "fullName": s["fullName"], "nationalCode": s["nationalCode"],
        "totalAmount": total, "totalPaid": paid, "totalRemaining": total - paid,
        "overdueAmount": sum(i["remainingAmount"] for i in overdue),
        "overdueInstallmentsCount": len(overdue), "status": status, "statusTitle": title,
        "nextInstallment": upcoming[0] if upcoming else None, "courses": list(courses.values()),
    }


@mcp.tool()
def get_student_payments(studentId: int) -> dict:
    """لیست همه پرداخت‌های یک دانشجو (جدیدترین اول) شامل مبلغ، تاریخ شمسی، روش پرداخت، شماره پیگیری
    و قسطی که پرداخت بابت آن بوده. همه مبالغ به تومان است."""
    s = _student(studentId)
    return {
        "studentId": studentId, "fullName": s["fullName"], "count": len(s["payments"]),
        "totalAmount": sum(p["amount"] for p in s["payments"]), "payments": s["payments"],
    }


@mcp.tool()
def get_student_installments(studentId: int, status: Optional[str] = None) -> dict:
    """لیست اقساط یک دانشجو به همراه وضعیت پرداخت هر قسط: Paid (پرداخت شده)، PartiallyPaid (پرداخت ناقص)،
    Pending (در انتظار پرداخت)، Overdue (معوق). شامل تاریخ سررسید شمسی، مبلغ، پرداختی، مانده و
    تعداد روزهای تأخیر. همه مبالغ به تومان است."""
    s = _student(studentId)
    insts = [i for i in s["installments"] if not status or i["status"] == status]
    return {
        "studentId": studentId, "fullName": s["fullName"], "count": len(insts),
        "totalAmount": sum(i["amount"] for i in insts),
        "totalRemaining": sum(i["remainingAmount"] for i in insts), "installments": insts,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", type=int, metavar="PORT", help="Serve over streamable HTTP")
    args = parser.parse_args()

    if args.http:
        mcp.settings.port = args.http
        mcp.run(transport="streamable-http")
    else:
        mcp.run()
