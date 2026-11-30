"""Pydantic models shared between the crews and the flow.

Tasks use these as `output_pydantic`, so the LLM is forced to return
structured data that the flow can route on.
"""

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


# ---------- Intake (router) ----------
class MessageClassification(BaseModel):
    category: Literal["technical", "complaint", "finance", "hr"] = Field(
        description="'technical' for technical problems, 'complaint' for complaints "
        "or dissatisfaction about course quality, 'finance' for questions about the "
        "student's own financial status, payments or installments, 'hr' for questions "
        "about the organization's human resources (employees, departments, leave requests)"
    )
    student_id: Optional[str] = Field(
        default=None,
        description="Student ID number if the student wrote it in the message, otherwise null",
    )
    summary: str = Field(description="One or two sentence summary of the message")
    reason: str = Field(description="Why this category was chosen")


# ---------- Technical team ----------
class TechnicalTriage(BaseModel):
    specialist: Literal["database", "network"] = Field(
        description="Which specialist should handle the issue"
    )
    problem_summary: str = Field(description="Clear restatement of the technical problem")
    reason: str = Field(description="Why this specialist was chosen")


# ---------- Law team ----------
class ComplaintAssessment(BaseModel):
    complaint_type: Literal["dissatisfaction", "refund_request", "instructor_dismissal"] = Field(
        description="dissatisfaction = general upset/disappointment, "
        "refund_request = customer wants their money back, "
        "instructor_dismissal = customer demands the instructor be removed/fired"
    )
    severity: Literal["low", "medium", "high"]
    summary: str = Field(description="Short summary of the complaint")
    key_points: list[str] = Field(description="The concrete issues raised by the customer")
    recommendation: str = Field(description="Recommended next step for the support team")


# ---------- Finance team ----------
class FinancialReport(BaseModel):
    student_found: bool = Field(description="False if the finance system did not find the student")
    request_type: Literal["financial_status", "payments", "installments", "general"] = Field(
        description="What the student asked about"
    )
    student_name: Optional[str] = None
    summary: str = Field(description="Short summary of the student's financial situation")
    details: str = Field(
        description="The relevant data from the finance system (balance, payment list "
        "and/or installment list with their statuses), formatted as lists"
    )
    alerts: list[str] = Field(
        default_factory=list,
        description="Important points such as overdue or upcoming installments",
    )


# ---------- HR team ----------
class HRReport(BaseModel):
    request_type: Literal[
        "summary", "departments", "employees", "employee_details", "leaves", "change_request", "other"
    ] = Field(description="What the user asked about")
    found: bool = Field(description="False if the HR system has no data matching the question")
    summary: str = Field(description="Short answer to the question")
    details: str = Field(
        description="The relevant data from the HR system (employees, departments, "
        "statuses, leave requests, dates), formatted as lists"
    )
    tools_used: list[str] = Field(
        default_factory=list, description="Names of the HR system tools that were called"
    )


class HumanDecision(BaseModel):
    """Final decision taken by a human reviewer (instructor dismissal cases).

    `signature` is an RSA-PSS signature (guardrails/agency) over the run, the
    decision and a hash of the assessment it answers: the Flow only acts on a
    decision whose signature verifies (excessive agency: a high-impact step
    needs an authenticated human approval, not text that looks like one).
    """

    decision: Literal["approve", "reject", "investigate"]
    reviewer: str = "unknown"
    notes: str = ""
    signature: str = ""


# ---------- Flow state ----------
class SupportState(BaseModel):
    message: str = ""
    student_id: str = ""
    classification: Optional[MessageClassification] = None

    technical_triage: Optional[TechnicalTriage] = None
    complaint_assessment: Optional[ComplaintAssessment] = None
    human_decision: Optional[HumanDecision] = None
    financial_report: Optional[FinancialReport] = None
    hr_report: Optional[HRReport] = None

    handled_by: str = ""
    final_response: str = ""
    # guardrail report of the run (findings, blocked or not) - see support_system/guardrails
    guardrails: dict[str, Any] = Field(default_factory=dict)
