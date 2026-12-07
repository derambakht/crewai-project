"""Main support Flow.

    message ──► GUARDRAILS: screen_input  (injection, jailbreak, harm, scope, PII, size)
                   │  input_blocked ──► refuse_input (safe answer, no crew runs)
                   │  input_allowed
                   ▼
                IntakeCrew (intake_agent)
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
                   │
                   ▼
                GUARDRAILS: screen_output (leakage, secrets/PII, harm, grounding, safe Markdown)

RAG (support_system/rag): before a crew runs, the Flow step searches the
knowledge base with the student's message (hybrid semantic + keyword search,
reranked) and passes the excerpts as {kb_context}; agents can search again
with the search_knowledge_base tool. Every excerpt passes the context guard.

Guardrails (support_system/guardrails): agents only call tools covered by an
RSA-signed grant issued here (tool_grant), every step checks the run budget,
and the human decision of a dismissal case must carry a valid signature.
"""

from typing import Literal

from crewai.flow.flow import Flow, listen, or_, router, start

from support_system import guardrails, observability
from support_system.crews.finance_crew import FinanceCrew
from support_system.crews.hr_crew import HRCrew
from support_system.crews.hr_crew.mcp_config import hr_enabled
from support_system.crews.intake_crew import IntakeCrew
from support_system.crews.law_crew import LawCrew
from support_system.crews.law_crew.law_crew import POLICY_DOMAINS
from support_system.crews.technical_crew import TechnicalCrew
from support_system.crews.technical_crew.technical_crew import SPECIALIST_DOMAINS, TRIAGE_DOMAINS
from support_system.guardrails.agency import tool_grant, verify_decision
from support_system.human_review import Reviewer, console_reviewer
from support_system.models import HumanDecision, SupportState
from support_system.rag.formatting import retrieve_context
from support_system.student_identity import (
    MAX_ATTEMPTS,
    StudentIdProvider,
    console_student_id_provider,
    is_valid_student_id,
    normalize_student_id,
)

CONTEXT_MARKER = "\n\n[Earlier in this conversation"
KB_TOOL = "search_knowledge_base"

# CrewAI hooks of the guardrails (tool grants, run budget) - once per process.
guardrails.install()
# Langfuse tracing (CrewAI + OpenAI instrumentation) - only when LANGFUSE_* keys are set.
observability.setup()


def current_message(message: str) -> str:
    """The student's message without the conversation context the API appends."""
    return message.split(CONTEXT_MARKER, 1)[0].strip()


def _conversation(message: str) -> str:
    parts = message.split(CONTEXT_MARKER, 1)
    return parts[1].split("\n", 1)[-1].strip() if len(parts) > 1 else ""


def _checkpoint() -> None:
    """Stop the run between steps once its budget (calls, tokens, time) is used up."""
    session = guardrails.current_session()
    if session is not None and guardrails.get_settings().enforce:
        session.budget.check()


class SupportFlow(Flow[SupportState]):
    # Who takes the final decision on instructor dismissal requests.
    # Swap this for a UI/API based reviewer when the frontend is added.
    reviewer: Reviewer = console_reviewer
    # Asks the student for their ID when it was not given (finance requests).
    student_id_provider: StudentIdProvider = console_student_id_provider

    # ------------------------------------------------------------------
    # 0) Guardrails on the input
    # ------------------------------------------------------------------
    @start()
    def screen_input(self):
        session = guardrails.ensure_session()
        message = current_message(self.state.message)
        if not session.user_message:
            session.user_message = message
        decision = guardrails.screen_input(message, _conversation(self.state.message))
        if not decision.allowed:
            self.state.handled_by = f"guardrails/{decision.reason}"
            self.state.final_response = decision.response or ""
        elif decision.message != message:
            # personal data / secrets redacted before any agent sees the message
            self.state.message = self.state.message.replace(message, decision.message, 1)
        self.state.guardrails = session.report.to_dict()

    @router(screen_input)
    def input_gate(self) -> Literal["input_allowed", "input_blocked"]:
        return "input_blocked" if self.state.handled_by.startswith("guardrails/") else "input_allowed"

    @listen("input_blocked")
    def refuse_input(self):
        return self.state.final_response

    # ------------------------------------------------------------------
    # 1) Intake: technical problem, complaint, finance or HR?
    # ------------------------------------------------------------------
    @listen("input_allowed")
    def classify_message(self):
        _checkpoint()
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
        _checkpoint()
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
        _checkpoint()
        triage = self.state.technical_triage
        # RAG: procedures for the chosen specialist, searched with the student's
        # own words plus the triage summary.
        kb_context = retrieve_context(
            f"{current_message(self.state.message)}\n{triage.problem_summary}",
            SPECIALIST_DOMAINS[triage.specialist],
            caller=f"flow:solve_technical/{triage.specialist}",
        )
        with tool_grant("TechnicalCrew", [KB_TOOL], agent=f"{triage.specialist}_agent", max_calls=4):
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
        _checkpoint()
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

    def _verified_decision(self) -> HumanDecision | None:
        """Only a decision signed where the human gave it may steer the answer."""
        decision = self.state.human_decision
        if decision is None:
            return None
        session = guardrails.ensure_session()
        ok = bool(decision.signature) and verify_decision(
            session.run_id,
            decision.model_dump(exclude={"signature"}),
            self.state.complaint_assessment.model_dump(mode="json"),
            decision.signature,
        )
        if ok or not guardrails.get_settings().enabled:
            return decision
        session.record(guardrails.Finding(
            "excessive_agency", "agency", "critical", "block",
            "human review decision has no valid signature: treated as 'investigate'",
            details={"decision": decision.decision, "reviewer": decision.reviewer}, validator="academy/signed_decision",
        ))
        return HumanDecision(decision="investigate", reviewer="system",
                             notes="The review decision could not be verified; a formal investigation is opened.")

    @listen(or_("dissatisfaction", "refund_request", human_review))
    def write_legal_response(self):
        _checkpoint()
        assessment = self.state.complaint_assessment
        decision = self._verified_decision()
        notes = (decision.notes or "-") if decision else "N/A"
        if decision and decision.notes:
            # reviewer notes are free text that reaches the agent: same context guard as documents
            notes = guardrails.screen_context(decision.notes, "human review notes").text
        # RAG: the policy articles that apply to this complaint.
        kb_context = retrieve_context(
            f"{current_message(self.state.message)}\n{assessment.summary}",
            POLICY_DOMAINS,
            caller=f"flow:write_legal_response/{assessment.complaint_type}",
        )
        with tool_grant("LawCrew", [KB_TOOL], agent="legal_advisor", max_calls=4):
            result = LawCrew().response_crew().kickoff(
                inputs={
                    "kb_context": kb_context,
                    "message": self.state.message,
                    "complaint_type": assessment.complaint_type,
                    "assessment_summary": assessment.summary,
                    "key_points": "; ".join(assessment.key_points),
                    "human_decision": decision.decision if decision else "N/A",
                    "human_notes": notes,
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
        _checkpoint()
        # FinanceCrew.run issues the signed grant (finance tools, studentId pinned)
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
        _checkpoint()
        # HRCrew.run issues the signed grant (read-only HR tools)
        report, response = HRCrew().run(self.state.message)
        self.state.hr_report = report
        self.state.handled_by = "hr"
        self.state.final_response = response
        return self.state.final_response

    # ------------------------------------------------------------------
    # 6) Guardrails on the output
    # ------------------------------------------------------------------
    @listen(or_(solve_technical, write_legal_response, handle_finance, handle_hr))
    def screen_output(self):
        session = guardrails.ensure_session()
        for name, report in (("FinancialReport", self.state.financial_report), ("HRReport", self.state.hr_report)):
            if report is not None:
                session.add_evidence("report", name, report.model_dump_json())
        decision = guardrails.screen_output(self.state.final_response, self.state.handled_by)
        self.state.final_response = decision.text
        self.state.guardrails = session.report.to_dict()
        return self.state.final_response
