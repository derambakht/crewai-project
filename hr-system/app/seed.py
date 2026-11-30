"""Seeds the database with departments, 50 employees and some leave requests (only if empty)."""
import random
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Department, Employee, EmployeeStatus, LeaveRequest, LeaveStatus, LeaveType

# name -> (description, positions; the last position is the department manager)
DEPARTMENTS = {
    "منابع انسانی": ("مدیریت امور کارکنان و جذب نیرو", ["کارشناس منابع انسانی", "کارشناس جذب", "مدیر منابع انسانی"]),
    "فناوری اطلاعات": ("توسعه و پشتیبانی سیستم‌ها", ["برنامه‌نویس", "مدیر شبکه", "تحلیل‌گر داده", "مدیر فنی"]),
    "مالی": ("حسابداری و امور مالی", ["حسابدار", "کارشناس مالی", "مدیر مالی"]),
    "فروش": ("فروش و ارتباط با مشتریان", ["کارشناس فروش", "سرپرست فروش", "مدیر فروش"]),
    "بازاریابی": ("تبلیغات و برندینگ", ["کارشناس بازاریابی", "طراح گرافیک", "مدیر بازاریابی"]),
    "تولید": ("تولید و کنترل کیفیت", ["اپراتور تولید", "کارشناس کنترل کیفیت", "سرپرست خط تولید", "مدیر تولید"]),
}

FIRST_NAMES = [
    ("علی", "ali"), ("محمد", "mohammad"), ("حسین", "hossein"), ("رضا", "reza"), ("مهدی", "mahdi"),
    ("امیر", "amir"), ("سعید", "saeed"), ("حامد", "hamed"), ("مجید", "majid"), ("احمد", "ahmad"),
    ("زهرا", "zahra"), ("فاطمه", "fatemeh"), ("مریم", "maryam"), ("سارا", "sara"), ("نرگس", "narges"),
    ("لیلا", "leila"), ("الهام", "elham"), ("نازنین", "nazanin"), ("مینا", "mina"), ("پریسا", "parisa"),
]
LAST_NAMES = [
    ("احمدی", "ahmadi"), ("محمدی", "mohammadi"), ("حسینی", "hosseini"), ("رضایی", "rezaei"),
    ("کریمی", "karimi"), ("موسوی", "mousavi"), ("جعفری", "jafari"), ("اکبری", "akbari"),
    ("صادقی", "sadeghi"), ("رحیمی", "rahimi"), ("قاسمی", "ghasemi"), ("نوری", "nouri"),
    ("کاظمی", "kazemi"), ("هاشمی", "hashemi"), ("عباسی", "abbasi"), ("شریفی", "sharifi"),
]

EMPLOYEE_COUNT = 50
TERMINATED = {17, 38}


def seed(db: Session) -> None:
    if db.scalar(select(Department.id).limit(1)):
        return  # already seeded

    rng = random.Random(42)  # deterministic sample data
    departments = []
    for name, (description, _) in DEPARTMENTS.items():
        dept = Department(name=name, description=description)
        db.add(dept)
        departments.append(dept)
    db.flush()

    employees = []
    for i in range(1, EMPLOYEE_COUNT + 1):
        dept = departments[(i - 1) % len(departments)]
        positions = DEPARTMENTS[dept.name][1]
        is_manager = i <= len(departments)  # first employee of each department is its manager
        position = positions[-1] if is_manager else rng.choice(positions[:-1])
        (fa_first, en_first), (fa_last, en_last) = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        salary = rng.randrange(55_000_000, 80_000_000, 500_000) if is_manager else rng.randrange(15_000_000, 45_000_000, 500_000)
        emp = Employee(
            employee_code=f"EMP-{i:04d}",
            first_name=fa_first,
            last_name=fa_last,
            email=f"{en_first}.{en_last}{i}@company.ir",
            phone=f"0912{rng.randint(1000000, 9999999)}",
            position=position,
            hire_date=date(2015, 1, 1) + timedelta(days=rng.randint(0, 3900)),
            salary=salary,
            status=EmployeeStatus.terminated if i in TERMINATED else EmployeeStatus.active,
            department_id=dept.id,
        )
        db.add(emp)
        employees.append(emp)
    db.flush()

    today = date.today()
    active = [e for e in employees if e.status == EmployeeStatus.active]
    for emp in rng.sample(active, 12):
        start = today + timedelta(days=rng.randint(-60, 45))
        end = start + timedelta(days=rng.randint(0, 6))
        status = LeaveStatus.pending if start > today else rng.choice([LeaveStatus.approved, LeaveStatus.rejected])
        db.add(
            LeaveRequest(
                employee_id=emp.id,
                leave_type=rng.choice(list(LeaveType)),
                start_date=start,
                end_date=end,
                reason=rng.choice(["سفر خانوادگی", "بیماری", "امور شخصی", "مراسم خانوادگی"]),
                status=status,
            )
        )
        if status == LeaveStatus.approved and start <= today <= end:
            emp.status = EmployeeStatus.on_leave

    db.commit()
