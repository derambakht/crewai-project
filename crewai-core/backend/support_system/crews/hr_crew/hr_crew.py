from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, task

from support_system.crews.hr_crew.mcp_config import hr_mcp_server, hr_tool_names
from support_system.guardrails.agency import tool_grant
from support_system.guardrails.agents import answer_guardrail, guarded_agent, guardrail_retries
from support_system.models import HRReport


@CrewBase
class HRCrew:
    """Human resources team.

    Two agents:
      - hr_analyst   : looks the answer up in the HR system through the MCP hub
                       (departments, employees, leave requests, summary report)
      - hr_responder : writes the answer for the user
    """

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    @agent
    def hr_analyst(self) -> Agent:
        return guarded_agent(
            self.agents_config["hr_analyst"],
            mcps=[hr_mcp_server()],
            verbose=True,
        )

    @agent
    def hr_responder(self) -> Agent:
        return guarded_agent(self.agents_config["hr_responder"], verbose=True)

    @task
    def fetch_hr_data_task(self) -> Task:
        return Task(config=self.tasks_config["fetch_hr_data_task"], output_pydantic=HRReport)

    @task
    def hr_response_task(self) -> Task:
        return Task(
            config=self.tasks_config["hr_response_task"],
            guardrail=answer_guardrail("hr"),
            guardrail_max_retries=guardrail_retries(),
        )

    def crew(self) -> Crew:
        return Crew(
            agents=[self.hr_analyst(), self.hr_responder()],
            tasks=[self.fetch_hr_data_task(), self.hr_response_task()],
            process=Process.sequential,
            verbose=True,
        )

    def run(self, message: str):
        """Returns (HRReport, final response text)."""
        # RSA-signed grant: the read-only HR tools only (risk "read": hiring,
        # terminating or approving leave can never be called, even if the
        # hub exposes them), at most 10 calls, valid for this run only.
        with tool_grant("HRCrew", hr_tool_names(), agent="hr_analyst", max_calls=10, risk="read"):
            result = self.crew().kickoff(inputs={"message": message})
        return result.tasks_output[0].pydantic, result.raw
