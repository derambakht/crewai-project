"""Main support Flow.

    message ──► IntakeCrew (intake_agent)
                   │
     ┌─────────────┼──────────────────────────┬──────────────────────────┐
 technical      complaint                  finance                       hr
     │             │                          │                          │
TechnicalCrew   LawCrew                 ask/validate student ID       HRCrew
 support_agent (RAG) complaint_analyst        │                     hr_analyst ──► MCP hub
  ├ database ─► database_agent (RAG)      FinanceCrew                  (hr-system service)
  └ network  ─► network_agent  (RAG)       finance_analyst ──► MCP   hr_responder
                 ├ dissatisfaction ─┐       finance_advisor   (hub: local-mcp-5200
                 ├ refund_request  ─┼─► legal_advisor          or direct / mock)
                 └ instructor_dismissal ─► HUMAN REVIEW ─┘
                                 legal_advisor (RAG: policy documents)

RAG (support_system/rag): before a crew runs, the Flow step searches the
knowledge base with the student's message (hybrid semantic + keyword search,
reranked) and passes the excerpts as {kb_context}; agents can search again
with the search_knowledge_base tool.
"""

from typing import Literal

from crewai.flow.flow import Flow, listen, or_, router, start

from support_system.crews.finance_crew import FinanceCrew
from support_system.crews.hr_crew import HRCrew
from support_system.crews.hr_crew.mcp_config import hr_enabled
from support_system.crews.intake_crew import IntakeCrew
from support_system.crews.law_crew import LawCrew
from support_system.crews.law_crew.law_crew import POLICY_DOMAINS
from support_system.crews.technical_crew import TechnicalCrew
from support_system.crews.technical_crew.technical_crew import SPECIALIST_DOMAINS, TRIAGE_DOMAINS
from support_system.human_review import Reviewer, console_reviewer
from support_system.models import SupportState
from support_system.rag.formatting import retrieve_context

CONTEXT_MARKER = "\n\n[Earlier in this conversation"


def current_message(message: str) -> str:
    """The student's message without the conversation context the API appends."""
    return message.split(CONTEXT_MARKER, 1)[0].strip()
from support_system.student_identity import (
    MAX_ATTEMPTS,
    StudentIdProvider,
    console_student_id_provider,
    is_valid_student_id,
    normalize_student_id,
)


class SupportFlow(Flow[SupportState]):
    # Who takes the final decision on instructor dismissal requests.
    # Swap this for a UI/API based reviewer when the frontend is added.
    reviewer: Reviewer = console_reviewer
    # Asks the student for their ID when it was not given (finance requests).
    student_id_provider: StudentIdProvider = console_student_id_provider

    # ------------------------------------------------------------------
    # 1) Intake: technical problem, complaint, finance or HR?
    # ------------------------------------------------------------------
    @start()
    def classify_message(self):
        result = IntakeCrew().crew().kickoff(inputs={"message": self.state.message})
        self.state.classification = result.pydantic
        print(f"\n>>> Intake decision: {self.state.classification.category}")

    @router(classify_message)
    def route_message(self) -> Literal["technical", "complaint", "finance", "hr"]:
        return self.state.classification.category

    # ------------------------------------------------------------------
    # 2) Technical team
    # ------------------------------------------------------------------
    @listen("technical")
    def triage_technical(self):
        # RAG: routing rules from the platform guide (retrieve-then-generate).
        kb_context = retrieve_context(
            current_message(self.state.message), TRIAGE_DOMAINS, caller="flow:triage_technical"
        )
        result = TechnicalCrew().triage_crew().kickoff(
            inputs={"message": self.state.message, "kb_context": kb_context}
        )
        self.state.technical_triage = result.pydantic
        print(f"\n>>> Technical triage: {self.state.technical_triage.specialist}")

    @router(triage_technical)
    def route_technical(self) -> Literal["database", "network"]:
        return self.state.technical_triage.specialist

    @listen(or_("database", "network"))
    def solve_technical(self):
        triage = self.state.technical_triage
        # RAG: procedures for the chosen specialist, searched with the student's
        # own words plus the triage summary.
        kb_context = retrieve_context(
            f"{current_message(self.state.message)}\n{triage.problem_summary}",
            SPECIALIST_DOMAINS[triage.specialist],
            caller=f"flow:solve_technical/{triage.specialist}",
        )
        result = (
            TechnicalCrew()
            .specialist_crew(triage.specialist)
            .kickoff(
                inputs={
                    "message": self.state.message,
                    "problem_summary": triage.problem_summary,
                    "kb_context": kb_context,
                }
            )
        )
        self.state.handled_by = f"technical/{triage.specialist}_agent"
        self.state.final_response = result.raw
        return self.state.final_response

    # ------------------------------------------------------------------
    # 3) Law team
    # ------------------------------------------------------------------
    @listen("complaint")
    def assess_complaint(self):
        result = LawCrew().assessment_crew().kickoff(inputs={"message": self.state.message})
        self.state.complaint_assessment = result.pydantic
        print(f"\n>>> Complaint status: {self.state.complaint_assessment.complaint_type}")

    @router(assess_complaint)
    def route_complaint(
        self,
    ) -> Literal["dissatisfaction", "refund_request", "instructor_dismissal"]:
        return self.state.complaint_assessment.complaint_type

    @listen("instructor_dismissal")
    def human_review(self):
        self.state.human_decision = self.reviewer(
            self.state.message, self.state.complaint_assessment
        )
        print(f"\n>>> Human decision: {self.state.human_decision.decision}")

    @listen(or_("dissatisfaction", "refund_request", human_review))
    def write_legal_response(self):
        assessment = self.state.complaint_assessment
        decision = self.state.human_decision
        # RAG: the policy articles that apply to this complaint.
        kb_context = retrieve_context(
            f"{current_message(self.state.message)}\n{assessment.summary}",
            POLICY_DOMAINS,
            caller=f"flow:write_legal_response/{assessment.complaint_type}",
        )
        result = LawCrew().response_crew().kickoff(
            inputs={
                "kb_context": kb_context,
                "message": self.state.message,
                "complaint_type": assessment.complaint_type,
                "assessment_summary": assessment.summary,
                "key_points": "; ".join(assessment.key_points),
                "human_decision": decision.decision if decision else "N/A",
                "human_notes": (decision.notes or "-") if decision else "N/A",
            }
        )
        self.state.handled_by = f"law/{assessment.complaint_type}"
        self.state.final_response = result.raw
        return self.state.final_response

    # ------------------------------------------------------------------
    # 4) Finance team
    # ------------------------------------------------------------------
    @router("finance")
    def verify_student_id(self) -> Literal["student_verified", "student_unverified"]:
        # Priority: ID passed by the caller (e.g. logged-in user), then the one
        # written in the message, then ask the student.
        candidate = normalize_student_id(
            self.state.student_id or self.state.classification.student_id
        )
        for _ in range(MAX_ATTEMPTS):
            if is_valid_student_id(candidate):
                self.state.student_id = candidate
                print(f"\n>>> Student ID: {candidate}")
                return "student_verified"
            if candidate:
                print(f"'{candidate}' is not a valid student ID.")
            candidate = normalize_student_id(self.student_id_provider())
        return "student_unverified"

    @listen("student_verified")
    def handle_finance(self):
        report, response = FinanceCrew().run(self.state.message, self.state.student_id)
        self.state.financial_report = report
        self.state.handled_by = "finance"
        self.state.final_response = response
        return self.state.final_response

    @listen("student_unverified")
    def reject_finance(self):
        self.state.handled_by = "finance/no_student_id"
        self.state.final_response = (
            "برای مشاهده وضعیت مالی، پرداخت‌ها و اقساط، وارد کردن شماره دانشجویی معتبر الزامی است. "
            "لطفاً دوباره با شماره دانشجویی خود اقدام کنید.\n"
            "A valid student ID is required to view financial status, payments and installments."
        )
        return self.state.final_response

    # ------------------------------------------------------------------
    # 5) HR team (HR system tools from the organization's MCP hub)
    # ------------------------------------------------------------------
    @listen("hr")
    def handle_hr(self):
        if not hr_enabled():
            self.state.handled_by = "hr/not_configured"
            self.state.final_response = (
                "سیستم منابع انسانی هنوز به این دستیار متصل نشده است (MCP_HUB_URL در تنظیمات خالی است).\n"
                "The HR system is not connected yet (MCP_HUB_URL is not set)."
            )
            return self.state.final_response
        report, response = HRCrew().run(self.state.message)
        self.state.hr_report = report
        self.state.handled_by = "hr"
        self.state.final_response = response
        return self.state.final_response
