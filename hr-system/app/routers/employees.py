from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Department, Employee, EmployeeStatus, LeaveRequest
from ..schemas import EmployeeCreate, EmployeeList, EmployeeOut, EmployeeUpdate, LeaveOut

router = APIRouter(prefix="/employees", tags=["Employees"])


def _get_or_404(db: Session, employee_id: int) -> Employee:
    emp = db.get(Employee, employee_id)
    if not emp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found")
    return emp


def _check_department(db: Session, department_id: int) -> None:
    if not db.get(Department, department_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not exist")


def _check_email(db: Session, email: str, exclude_id: int | None = None) -> None:
    query = select(Employee).where(Employee.email == email)
    if exclude_id is not None:
        query = query.where(Employee.id != exclude_id)
    if db.scalar(query):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already in use")


def _next_code(db: Session) -> str:
    max_id = db.scalar(select(func.max(Employee.id))) or 0
    return f"EMP-{max_id + 1:04d}"


@router.get("", response_model=EmployeeList, summary="List / search employees")
def list_employees(
    search: str | None = Query(None, description="Search in name, email, code or position"),
    department_id: int | None = None,
    status_: EmployeeStatus | None = Query(None, alias="status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = select(Employee)
    if search:
        like = f"%{search}%"
        query = query.where(
            or_(
                Employee.first_name.ilike(like),
                Employee.last_name.ilike(like),
                Employee.email.ilike(like),
                Employee.employee_code.ilike(like),
                Employee.position.ilike(like),
            )
        )
    if department_id is not None:
        query = query.where(Employee.department_id == department_id)
    if status_ is not None:
        query = query.where(Employee.status == status_)

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(Employee.id).offset(skip).limit(limit)).all()
    return EmployeeList(total=total or 0, items=items)


@router.post("", response_model=EmployeeOut, status_code=status.HTTP_201_CREATED, summary="Hire a new employee")
def create_employee(payload: EmployeeCreate, db: Session = Depends(get_db)):
    _check_department(db, payload.department_id)
    _check_email(db, payload.email)
    emp = Employee(**payload.model_dump(), employee_code=_next_code(db))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


@router.get("/{employee_id}", response_model=EmployeeOut, summary="Get employee")
def get_employee(employee_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, employee_id)


@router.patch("/{employee_id}", response_model=EmployeeOut, summary="Update employee (partial)")
def update_employee(employee_id: int, payload: EmployeeUpdate, db: Session = Depends(get_db)):
    emp = _get_or_404(db, employee_id)
    data = payload.model_dump(exclude_unset=True)
    if "department_id" in data:
        _check_department(db, data["department_id"])
    if "email" in data:
        _check_email(db, data["email"], exclude_id=emp.id)
    for key, value in data.items():
        setattr(emp, key, value)
    db.commit()
    db.refresh(emp)
    return emp


@router.post("/{employee_id}/terminate", response_model=EmployeeOut, summary="Terminate employment")
def terminate_employee(employee_id: int, db: Session = Depends(get_db)):
    emp = _get_or_404(db, employee_id)
    emp.status = EmployeeStatus.terminated
    db.commit()
    db.refresh(emp)
    return emp


@router.delete("/{employee_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete employee record")
def delete_employee(employee_id: int, db: Session = Depends(get_db)):
    db.delete(_get_or_404(db, employee_id))
    db.commit()


@router.get("/{employee_id}/leaves", response_model=list[LeaveOut], summary="Leave history of an employee")
def employee_leaves(employee_id: int, db: Session = Depends(get_db)):
    _get_or_404(db, employee_id)
    return db.scalars(
        select(LeaveRequest)
        .where(LeaveRequest.employee_id == employee_id)
        .order_by(LeaveRequest.start_date.desc())
    ).all()
