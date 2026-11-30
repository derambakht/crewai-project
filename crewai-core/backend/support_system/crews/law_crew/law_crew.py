from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, task

from support_system.guardrails.agents import answer_guardrail, guarded_agent, guardrail_retries
from support_system.models import ComplaintAssessment
from support_system.rag.tool import knowledge_tool

# Knowledge-base domains of the legal advisor (see knowledge/manifest.yaml).
POLICY_DOMAINS = ["policy"]


@CrewBase
class LawCrew:
    """Legal / student-rights team.

    Two agents:
      - complaint_analyst : classifies the complaint status
                            (dissatisfaction / refund_request / instructor_dismissal)
      - legal_advisor     : writes the official response

    Exposed as two crews so the Flow can put a human reviewer in between
    for instructor dismissal cases:
      assessment_crew() -> ComplaintAssessment
      response_crew()   -> final answer
    """

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    @agent
    def complaint_analyst(self) -> Agent:
        return guarded_agent(self.agents_config["complaint_analyst"], verbose=True)

    @agent
    def legal_advisor(self) -> Agent:
        return guarded_agent(
            self.agents_config["legal_advisor"],
            tools=[knowledge_tool(*POLICY_DOMAINS)],
            verbose=True,
        )

    @task
    def assess_complaint_task(self) -> Task:
        return Task(
            config=self.tasks_config["assess_complaint_task"],
            output_pydantic=ComplaintAssessment,
        )

    @task
    def legal_response_task(self) -> Task:
        return Task(
            config=self.tasks_config["legal_response_task"],
            guardrail=answer_guardrail("law"),
            guardrail_max_retries=guardrail_retries(),
        )

    def assessment_crew(self) -> Crew:
        return Crew(
            agents=[self.complaint_analyst()],
            tasks=[self.assess_complaint_task()],
            process=Process.sequential,
            verbose=True,
        )

    def response_crew(self) -> Crew:
        return Crew(
            agents=[self.legal_advisor()],
            tasks=[self.legal_response_task()],
            process=Process.sequential,
            verbose=True,
        )
