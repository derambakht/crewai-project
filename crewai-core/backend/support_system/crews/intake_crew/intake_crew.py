from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task

from support_system.guardrails.agents import guarded_agent
from support_system.models import MessageClassification


@CrewBase
class IntakeCrew:
    """Reads the incoming message and decides: technical or complaint."""

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    @agent
    def intake_agent(self) -> Agent:
        return guarded_agent(self.agents_config["intake_agent"], verbose=True)

    @task
    def classify_message_task(self) -> Task:
        return Task(
            config=self.tasks_config["classify_message_task"],
            output_pydantic=MessageClassification,
        )

    @crew
    def crew(self) -> Crew:
        return Crew(
            agents=self.agents,
            tasks=self.tasks,
            process=Process.sequential,
            verbose=True,
        )
