from contextvars import ContextVar

from crewai import Agent, Crew, Process, Task
from crewai.hooks import ToolCallHookContext, register_before_tool_call_hook
from crewai.project import CrewBase, agent, task

from support_system.crews.finance_crew.mcp_config import finance_mcp_server
from support_system.models import FinancialReport

# The student ID verified by the flow for the crew that is currently running.
_verified_student_id: ContextVar[str | None] = ContextVar("verified_student_id", default=None)


def _pin_student_id(context: ToolCallHookContext) -> bool | None:
    """Force every finance tool call to use the verified student ID.

    The agent fills in tool arguments itself, so a message like
    "show me the installments of student 3" could make it look up
    someone else. This hook overwrites `studentId` before the call, and
    blocks the call if no verified ID is set.
    """
    if "studentId" not in context.tool_input:
        return None
    verified = _verified_student_id.get()
    if verified is None:
        return False
    context.tool_input["studentId"] = int(verified)
    return None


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
        return Agent(
            config=self.agents_config["finance_analyst"],
            mcps=[finance_mcp_server()],
            verbose=True,
        )

    @agent
    def finance_advisor(self) -> Agent:
        return Agent(config=self.agents_config["finance_advisor"], verbose=True)

    @task
    def fetch_financial_data_task(self) -> Task:
        return Task(
            config=self.tasks_config["fetch_financial_data_task"],
            output_pydantic=FinancialReport,
        )

    @task
    def finance_response_task(self) -> Task:
        return Task(config=self.tasks_config["finance_response_task"])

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
            result = self.crew().kickoff(inputs={"message": message, "student_id": student_id})
        finally:
            _verified_student_id.reset(token)
        return result.tasks_output[0].pydantic, result.raw
