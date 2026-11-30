from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Department, Employee
from ..schemas import DepartmentCreate, DepartmentOut, DepartmentUpdate, EmployeeOut

router = APIRouter(prefix="/departments", tags=["Departments"])


def _get_or_404(db: Session, department_id: int) -> Department:
    dept = db.get(Department, department_id)
    if not dept:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found")
    return dept


def _to_out(db: Session, dept: Department) -> DepartmentOut:
    count = db.scalar(select(func.count(Employee.id)).where(Employee.department_id == dept.id))
    return DepartmentOut(id=dept.id, name=dept.name, description=dept.description, employee_count=count or 0)


@router.get("", response_model=list[DepartmentOut], summary="List departments")
def list_departments(db: Session = Depends(get_db)):
    depts = db.scalars(select(Department).order_by(Department.id)).all()
    return [_to_out(db, d) for d in depts]


@router.post("", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED, summary="Create department")
def create_department(payload: DepartmentCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Department).where(Department.name == payload.name)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Department name already exists")
    dept = Department(**payload.model_dump())
    db.add(dept)
    db.commit()
    db.refresh(dept)
    return _to_out(db, dept)


@router.get("/{department_id}", response_model=DepartmentOut, summary="Get department")
def get_department(department_id: int, db: Session = Depends(get_db)):
    return _to_out(db, _get_or_404(db, department_id))


@router.put("/{department_id}", response_model=DepartmentOut, summary="Update department")
def update_department(department_id: int, payload: DepartmentUpdate, db: Session = Depends(get_db)):
    dept = _get_or_404(db, department_id)
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] != dept.name:
        if db.scalar(select(Department).where(Department.name == data["name"])):
            raise HTTPException(status.HTTP_409_CONFLICT, "Department name already exists")
    for key, value in data.items():
        setattr(dept, key, value)
    db.commit()
    db.refresh(dept)
    return _to_out(db, dept)


@router.delete("/{department_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete department (only if empty)")
def delete_department(department_id: int, db: Session = Depends(get_db)):
    dept = _get_or_404(db, department_id)
    if dept.employees:
        raise HTTPException(status.HTTP_409_CONFLICT, "Department still has employees")
    db.delete(dept)
    db.commit()


@router.get("/{department_id}/employees", response_model=list[EmployeeOut], summary="List employees of a department")
def department_employees(department_id: int, db: Session = Depends(get_db)):
    _get_or_404(db, department_id)
    return db.scalars(
        select(Employee).where(Employee.department_id == department_id).order_by(Employee.id)
    ).all()
