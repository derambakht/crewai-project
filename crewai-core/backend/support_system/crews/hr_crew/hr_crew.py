from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, task

from support_system.crews.hr_crew.mcp_config import hr_mcp_server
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
        return Agent(
            config=self.agents_config["hr_analyst"],
            mcps=[hr_mcp_server()],
            verbose=True,
        )

    @agent
    def hr_responder(self) -> Agent:
        return Agent(config=self.agents_config["hr_responder"], verbose=True)

    @task
    def fetch_hr_data_task(self) -> Task:
        return Task(config=self.tasks_config["fetch_hr_data_task"], output_pydantic=HRReport)

    @task
    def hr_response_task(self) -> Task:
        return Task(config=self.tasks_config["hr_response_task"])

    def crew(self) -> Crew:
        return Crew(
            agents=[self.hr_analyst(), self.hr_responder()],
            tasks=[self.fetch_hr_data_task(), self.hr_response_task()],
            process=Process.sequential,
            verbose=True,
        )

    def run(self, message: str):
        """Returns (HRReport, final response text)."""
        result = self.crew().kickoff(inputs={"message": message})
        return result.tasks_output[0].pydantic, result.raw
