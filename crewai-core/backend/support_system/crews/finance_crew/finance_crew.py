from contextvars import ContextVar

from crewai import Agent, Crew, Process, Task
from crewai.hooks import ToolCallHookContext, register_before_tool_call_hook
from crewai.project import CrewBase, agent, task

from support_system.crews.finance_crew.mcp_config import finance_mcp_server, finance_tool_names
from support_system.guardrails.agency import tool_grant
from support_system.guardrails.agents import answer_guardrail, guarded_agent, guardrail_retries
from support_system.models import FinancialReport

# The student ID verified by the flow for the crew that is currently running.
_verified_student_id: ContextVar[str | None] = ContextVar("verified_student_id", default=None)


def _pin_student_id(context: ToolCallHookContext) -> bool | None:
    """Force every finance tool call to use the verified student ID.

    The agent fills in tool arguments itself, so a message like
    "show me the installments of student 3" could make it look up
    someone else. This hook overwrites `studentId` before the call, and
    blocks the call if no verified ID is set.

    The guardrails enforce the same rule through the signed grant
    (constraint studentId == verified id); this hook stays as an independent
    safety net that works even with GUARDRAILS_ENABLED=false.
    """
    if "studentId" not in context.tool_input:
        return None
    verified = _verified_student_id.get()
    if verified is None:
        return False
    requested = context.tool_input.get("studentId")
    context.tool_input["studentId"] = int(verified)
    if str(requested).strip() != str(verified):
        _report_pinned(requested, verified, context)
    return None


def _report_pinned(requested, verified, context: ToolCallHookContext) -> None:  # noqa: ANN001
    """The agent asked for another student's data: keep the evidence (finding, audit, trace).

    This hook runs before the guardrails' grant check and already corrects the
    value, so without this the attempt would leave no trace in the report.
    """
    try:
        from support_system.guardrails import Finding, current_session
        from support_system.guardrails.agency.audit import audit
        from support_system.guardrails.events import emit_check

        session = current_session()
        tool = getattr(getattr(context.tool, "_original_tool", None), "original_tool_name", None) or context.tool_name
        details = {"tool": tool, "requested_student_id": requested, "verified_student_id": verified}
        if session is not None:
            finding = session.record(Finding(
                "excessive_agency", "agency", "high", "fix",
                f"the agent asked for student {requested!r}; the call was pinned to the verified student {verified}",
                details=details, validator="finance/pin_student_id",
            ))
            emit_check("agency", "tool_authorization", True, "fix", [finding.to_dict()], details=details)
        audit("student_id_pinned", run_id=session.run_id if session else None, **details)
    except Exception:  # noqa: BLE001  reporting must never break the tool call
        pass


register_before_tool_call_hook(_pin_student_id)


@CrewBase
class FinanceCrew:
    """Finance team.

    Two agents:
      - finance_analyst : fetches the data from the finance MCP server
                          (financial status, payments, installments)
      - finance_advisor : writes the answer for the student
    """

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    @agent
    def finance_analyst(self) -> Agent:
        return guarded_agent(
            self.agents_config["finance_analyst"],
            mcps=[finance_mcp_server()],
            verbose=True,
        )

    @agent
    def finance_advisor(self) -> Agent:
        return guarded_agent(self.agents_config["finance_advisor"], verbose=True)

    @task
    def fetch_financial_data_task(self) -> Task:
        return Task(
            config=self.tasks_config["fetch_financial_data_task"],
            output_pydantic=FinancialReport,
        )

    @task
    def finance_response_task(self) -> Task:
        return Task(
            config=self.tasks_config["finance_response_task"],
            guardrail=answer_guardrail("finance"),
            guardrail_max_retries=guardrail_retries(),
        )

    def crew(self) -> Crew:
        return Crew(
            agents=[self.finance_analyst(), self.finance_advisor()],
            tasks=[self.fetch_financial_data_task(), self.finance_response_task()],
            process=Process.sequential,
            verbose=True,
        )

    def run(self, message: str, student_id: str):
        """Run the crew with tool access locked to `student_id`.

        Returns (FinancialReport, final response text).
        """
        token = _verified_student_id.set(student_id)
        try:
            # RSA-signed grant: only the 3 finance read tools, only this student,
            # at most 6 calls, valid for this run only.
            with tool_grant(
                "FinanceCrew",
                finance_tool_names(),
                agent="finance_analyst",
                constraints={"*": {"studentId": {"equals": int(student_id)}}},
                max_calls=6,
            ):
                result = self.crew().kickoff(inputs={"message": message, "student_id": student_id})
        finally:
            _verified_student_id.reset(token)
        return result.tasks_output[0].pydantic, result.raw
