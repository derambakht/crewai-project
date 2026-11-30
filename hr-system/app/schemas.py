from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import EmployeeStatus, LeaveStatus, LeaveType

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


# ---------- Departments ----------
class DepartmentBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=100, examples=["فناوری اطلاعات"])
    description: str | None = Field(None, examples=["توسعه و پشتیبانی سیستم‌ها"])


class DepartmentCreate(DepartmentBase):
    pass


class DepartmentUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=100)
    description: str | None = None


class DepartmentOut(DepartmentBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_count: int = 0


class DepartmentBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


# ---------- Employees ----------
class EmployeeBase(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=50, examples=["علی"])
    last_name: str = Field(..., min_length=1, max_length=50, examples=["احمدی"])
    email: str = Field(..., pattern=EMAIL_PATTERN, examples=["ali.ahmadi@company.ir"])
    phone: str | None = Field(None, max_length=20, examples=["09121234567"])
    position: str = Field(..., max_length=100, examples=["برنامه‌نویس"])
    hire_date: date = Field(..., examples=["2024-03-21"])
    salary: int = Field(..., gt=0, description="حقوق ماهانه (تومان)", examples=[30000000])
    department_id: int = Field(..., examples=[1])


class EmployeeCreate(EmployeeBase):
    pass


class EmployeeUpdate(BaseModel):
    first_name: str | None = Field(None, min_length=1, max_length=50)
    last_name: str | None = Field(None, min_length=1, max_length=50)
    email: str | None = Field(None, pattern=EMAIL_PATTERN)
    phone: str | None = Field(None, max_length=20)
    position: str | None = Field(None, max_length=100)
    hire_date: date | None = None
    salary: int | None = Field(None, gt=0)
    department_id: int | None = None
    status: EmployeeStatus | None = None


class EmployeeOut(EmployeeBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_code: str
    status: EmployeeStatus
    department: DepartmentBrief


class EmployeeList(BaseModel):
    total: int
    items: list[EmployeeOut]


# ---------- Leave requests ----------
class LeaveCreate(BaseModel):
    employee_id: int = Field(..., examples=[1])
    leave_type: LeaveType = Field(..., examples=["annual"])
    start_date: date = Field(..., examples=["2026-12-01"])
    end_date: date = Field(..., examples=["2026-12-03"])
    reason: str | None = Field(None, examples=["سفر خانوادگی"])

    @model_validator(mode="after")
    def check_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class EmployeeBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_code: str
    first_name: str
    last_name: str


class LeaveOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee: EmployeeBrief
    leave_type: LeaveType
    start_date: date
    end_date: date
    days: int
    reason: str | None
    status: LeaveStatus
    created_at: datetime


# ---------- Reports ----------
class DepartmentStat(BaseModel):
    department_id: int
    department: str
    employee_count: int
    average_salary: int


class SummaryReport(BaseModel):
    total_employees: int
    by_status: dict[str, int]
    by_department: list[DepartmentStat]
    total_monthly_payroll: int
    pending_leave_requests: int
