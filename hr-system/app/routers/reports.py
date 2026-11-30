from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Department, Employee, EmployeeStatus, LeaveRequest, LeaveStatus
from ..schemas import DepartmentStat, SummaryReport

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("/summary", response_model=SummaryReport, summary="HR dashboard summary")
def summary(db: Session = Depends(get_db)):
    by_status = {s.value: 0 for s in EmployeeStatus}
    for st, count in db.execute(select(Employee.status, func.count()).group_by(Employee.status)):
        by_status[st.value] = count

    not_terminated = Employee.status != EmployeeStatus.terminated
    rows = db.execute(
        select(Department.id, Department.name, func.count(Employee.id), func.avg(Employee.salary))
        .outerjoin(Employee, (Employee.department_id == Department.id) & not_terminated)
        .group_by(Department.id)
        .order_by(Department.id)
    ).all()

    return SummaryReport(
        total_employees=sum(by_status.values()),
        by_status=by_status,
        by_department=[
            DepartmentStat(department_id=i, department=n, employee_count=c, average_salary=int(a or 0))
            for i, n, c, a in rows
        ],
        total_monthly_payroll=db.scalar(select(func.sum(Employee.salary)).where(not_terminated)) or 0,
        pending_leave_requests=db.scalar(
            select(func.count(LeaveRequest.id)).where(LeaveRequest.status == LeaveStatus.pending)
        )
        or 0,
    )
