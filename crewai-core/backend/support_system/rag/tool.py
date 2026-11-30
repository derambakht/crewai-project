"""CrewAI tool: lets an agent run extra knowledge-base searches by itself."""

from __future__ import annotations

from typing import Literal

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from support_system.rag.formatting import format_context
from support_system.rag.service import get_rag_service


class SearchKnowledgeBaseInput(BaseModel):
    query: str = Field(
        ...,
        description="What to look for, preferably in formal Persian or English keywords "
        "(e.g. 'کارمزد بازگشت وجه دوره قسطی' or 'video buffering 720p').",
    )
    mode: Literal["hybrid", "semantic", "keyword"] = Field(
        "hybrid",
        description="hybrid (default) = meaning + exact words; semantic = meaning only; "
        "keyword = exact words, numbers and error codes only.",
    )


class SearchKnowledgeBaseTool(BaseTool):
    name: str = "search_knowledge_base"
    description: str = (
        "Search the academy's official documents (refund and exam rules, technical guides; "
        "Persian and English). Returns numbered excerpts with their source. Use it when the "
        "excerpts you already have do not answer the question."
    )
    args_schema: type[BaseModel] = SearchKnowledgeBaseInput
    domains: list[str] = Field(default_factory=list)

    def _run(self, query: str, mode: str = "hybrid") -> str:
        try:
            response = get_rag_service().search(
                query, domains=self.domains or None, mode=mode, caller=f"tool:{self.name}"
            )
        except Exception as e:  # noqa: BLE001
            return f"Knowledge base search failed: {e}"
        return format_context(response, caller=f"tool:{self.name}")


def knowledge_tool(*domains: str) -> SearchKnowledgeBaseTool:
    return SearchKnowledgeBaseTool(domains=list(domains))
