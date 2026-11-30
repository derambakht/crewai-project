"""Student ID collection for the finance team.

A student must enter their student ID before any financial data is shown.
For now the ID is asked in the console. When the frontend is added, replace
`console_student_id_provider` with a function that gets the ID from the UI
and pass it to `SupportFlow(student_id_provider=...)`.
"""

import os
import re
from typing import Callable

StudentIdProvider = Callable[[], str]

# The student ID is the student's id in the finance system (a positive integer).
# Override with STUDENT_ID_PATTERN in .env.
STUDENT_ID_PATTERN = re.compile(os.getenv("STUDENT_ID_PATTERN", r"^[1-9]\d{0,11}$"))
MAX_ATTEMPTS = 3

_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_student_id(value: str | None) -> str:
    """Strip spaces and convert Persian/Arabic digits to ASCII."""
    return (value or "").translate(_PERSIAN_DIGITS).replace(" ", "").strip()


def is_valid_student_id(value: str) -> bool:
    return bool(STUDENT_ID_PATTERN.match(value))


def console_student_id_provider() -> str:
    return input("Please enter your student ID / شماره دانشجویی خود را وارد کنید: ")
