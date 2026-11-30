from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Employee, EmployeeStatus, LeaveRequest, LeaveStatus
from ..schemas import LeaveCreate, LeaveOut

router = APIRouter(prefix="/leaves", tags=["Leave Requests"])


def _get_or_404(db: Session, leave_id: int) -> LeaveRequest:
    leave = db.get(LeaveRequest, leave_id)
    if not leave:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Leave request not found")
    return leave


def _decide(db: Session, leave_id: int, new_status: LeaveStatus) -> LeaveRequest:
    leave = _get_or_404(db, leave_id)
    if leave.status != LeaveStatus.pending:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Leave request is already {leave.status.value}")
    leave.status = new_status
    db.commit()
    db.refresh(leave)
    return leave


@router.get("", response_model=list[LeaveOut], summary="List leave requests")
def list_leaves(
    employee_id: int | None = None,
    status_: LeaveStatus | None = Query(None, alias="status"),
    db: Session = Depends(get_db),
):
    query = select(LeaveRequest)
    if employee_id is not None:
        query = query.where(LeaveRequest.employee_id == employee_id)
    if status_ is not None:
        query = query.where(LeaveRequest.status == status_)
    return db.scalars(query.order_by(LeaveRequest.id.desc())).all()


@router.post("", response_model=LeaveOut, status_code=status.HTTP_201_CREATED, summary="Submit a leave request")
def create_leave(payload: LeaveCreate, db: Session = Depends(get_db)):
    emp = db.get(Employee, payload.employee_id)
    if not emp:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Employee does not exist")
    if emp.status == EmployeeStatus.terminated:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Terminated employees cannot request leave")

    overlap = db.scalar(
        select(LeaveRequest).where(
            LeaveRequest.employee_id == emp.id,
            LeaveRequest.status != LeaveStatus.rejected,
            LeaveRequest.start_date <= payload.end_date,
            LeaveRequest.end_date >= payload.start_date,
        )
    )
    if overlap:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Overlaps with leave request #{overlap.id}")

    leave = LeaveRequest(**payload.model_dump())
    db.add(leave)
    db.commit()
    db.refresh(leave)
    return leave


@router.get("/{leave_id}", response_model=LeaveOut, summary="Get leave request")
def get_leave(leave_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, leave_id)


@router.post("/{leave_id}/approve", response_model=LeaveOut, summary="Approve a pending leave request")
def approve_leave(leave_id: int, db: Session = Depends(get_db)):
    return _decide(db, leave_id, LeaveStatus.approved)


@router.post("/{leave_id}/reject", response_model=LeaveOut, summary="Reject a pending leave request")
def reject_leave(leave_id: int, db: Session = Depends(get_db)):
    return _decide(db, leave_id, LeaveStatus.rejected)


@router.delete("/{leave_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Cancel a pending leave request")
def delete_leave(leave_id: int, db: Session = Depends(get_db)):
    leave = _get_or_404(db, leave_id)
    if leave.status != LeaveStatus.pending:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only pending requests can be cancelled")
    db.delete(leave)
    db.commit()
