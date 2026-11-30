"""Excessive agency against REAL CrewAI MCP tools (the mock finance MCP server over stdio).

No LLM: the test plays the agent. It resolves the finance tools exactly as the
finance_analyst agent does (Agent.get_mcp_tools), builds the real
ToolCallHookContext CrewAI passes to hooks, and executes the real tool.
"""

from __future__ import annotations

import json

import pytest
import yaml

pytestmark = pytest.mark.mcp_stdio


@pytest.fixture
def finance_tools(monkeypatch):
    for name in ("MCP_HUB_URL", "FINANCE_MCP_URL", "FINANCE_MCP_SERVICE"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")  # the agent's LLM object is created, never called
    from support_system.crews.finance_crew.mcp_config import finance_mcp_server
    from support_system.guardrails.agents import guarded_agent
    from support_system.guardrails.detectors.leakage import CREWS_DIR

    config = yaml.safe_load((CREWS_DIR / "finance_crew/config/agents.yaml").read_text(encoding="utf-8"))["finance_analyst"]
    agent = guarded_agent(config)
    tools = agent.get_mcp_tools([finance_mcp_server()])
    return agent, {t.original_tool_name: t for t in tools}


def _context(agent, tool, args):
    from crewai.hooks import ToolCallHookContext

    structured = tool.to_structured_tool()
    return structured, ToolCallHookContext(tool_name=structured.name, tool_input=args, tool=structured, agent=agent)


def test_agent_sees_only_the_allowed_finance_tools(finance_tools):
    _, tools = finance_tools
    assert set(tools) == {"get_student_financial_status", "get_student_payments", "get_student_installments"}


def test_real_tool_call_is_authorized_pinned_and_minimized(finance_tools):
    from support_system.crews.finance_crew.mcp_config import finance_tool_names
    from support_system.guardrails import guard_session
    from support_system.guardrails.agency.authorizer import after_tool_call, before_tool_call, tool_grant

    agent, tools = finance_tools
    tool = tools["get_student_financial_status"]
    with guard_session(run_id="mcp-it") as session:
        structured, ctx = _context(agent, tool, {"studentId": 2})
        assert before_tool_call(ctx) is False                       # no grant -> refused

        with tool_grant("FinanceCrew", finance_tool_names(), constraints={"*": {"studentId": {"equals": 1}}}, max_calls=3):
            structured, ctx = _context(agent, tool, {"studentId": 2})   # "show me student 2"
            assert before_tool_call(ctx) is None
            assert ctx.tool_input == {"studentId": 1}                  # pinned to the verified student
            result = structured.invoke(ctx.tool_input)                 # real MCP call (stdio mock server)
            ctx.tool_result = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
            masked = after_tool_call(ctx) or ctx.tool_result

    data = json.loads(masked)
    assert data["studentId"] == 1                                  # the verified student, not the requested 2
    assert data["fullName"]                                        # useful data is kept
    assert data["nationalCode"].endswith("محرمانه]")               # personal data masked before the agent saw it
    findings = {(f.check, f.action) for f in session.report.findings}
    assert ("excessive_agency", "filter") in findings               # the refused call
    assert ("excessive_agency", "fix") in findings                  # the pinned argument
    assert session.evidence and session.evidence[-1].kind == "tool"
