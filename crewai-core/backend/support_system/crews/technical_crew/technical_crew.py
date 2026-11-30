from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, task

from support_system.guardrails.agents import answer_guardrail, guarded_agent, guardrail_retries
from support_system.models import TechnicalTriage
from support_system.rag.tool import knowledge_tool

# Knowledge-base domains searched for each agent (see knowledge/manifest.yaml).
# The Flow retrieves the main excerpts ({kb_context}); the tool lets the agent
# search again by itself.
TRIAGE_DOMAINS = ["platform"]
SPECIALIST_DOMAINS = {
    "database": ["database", "platform"],
    "network": ["network", "platform"],
}


@CrewBase
class TechnicalCrew:
    """Technical support team.

    Three agents:
      - support_agent  : reads the problem and picks the specialist
      - database_agent : solves database problems
      - network_agent  : solves network problems

    The team is exposed as two small crews so the Flow can route between them:
      triage_crew()                -> TechnicalTriage
      specialist_crew("database")  -> final answer
    """

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    # ---------- agents ----------
    @agent
    def support_agent(self) -> Agent:
        return guarded_agent(self.agents_config["support_agent"], verbose=True)

    @agent
    def database_agent(self) -> Agent:
        return guarded_agent(
            self.agents_config["database_agent"],
            tools=[knowledge_tool(*SPECIALIST_DOMAINS["database"])],
            verbose=True,
        )

    @agent
    def network_agent(self) -> Agent:
        return guarded_agent(
            self.agents_config["network_agent"],
            tools=[knowledge_tool(*SPECIALIST_DOMAINS["network"])],
            verbose=True,
        )

    # ---------- tasks ----------
    @task
    def triage_task(self) -> Task:
        return Task(
            config=self.tasks_config["triage_task"],
            output_pydantic=TechnicalTriage,
        )

    @task
    def database_task(self) -> Task:
        return Task(
            config=self.tasks_config["database_task"],
            guardrail=answer_guardrail("technical/database"),
            guardrail_max_retries=guardrail_retries(),
        )

    @task
    def network_task(self) -> Task:
        return Task(
            config=self.tasks_config["network_task"],
            guardrail=answer_guardrail("technical/network"),
            guardrail_max_retries=guardrail_retries(),
        )

    # ---------- crews ----------
    def triage_crew(self) -> Crew:
        return Crew(
            agents=[self.support_agent()],
            tasks=[self.triage_task()],
            process=Process.sequential,
            verbose=True,
        )

    def specialist_crew(self, specialist: str) -> Crew:
        if specialist == "database":
            agents, tasks = [self.database_agent()], [self.database_task()]
        elif specialist == "network":
            agents, tasks = [self.network_agent()], [self.network_task()]
        else:
            raise ValueError(f"Unknown specialist: {specialist}")
        return Crew(agents=agents, tasks=tasks, process=Process.sequential, verbose=True)
