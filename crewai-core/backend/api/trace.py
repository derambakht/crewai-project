"""Behind-the-scenes trace of a request, built on CrewAI's event bus.

CrewAI emits an event for every step it takes: flow methods, crews, tasks,
agents, LLM calls, tool calls, MCP connections/tool calls and knowledge
retrieval. The RAG pipeline (support_system/rag) emits rag_search_* events on
the same bus. `TraceListener` subscribes to them, turns each one into a small
JSON-friendly dict and hands it to the run that produced it.

Which run produced an event is tracked with a ContextVar (`current_run_id`).
CrewAI copies the context into flow-method threads and into event-handler
threads, so the value set before `flow.kickoff()` is visible in the handler.
The tree structure (flow method > crew > task > agent > LLM/tool) comes from
CrewAI's own `parent_event_id` / `started_event_id` fields.
"""

from __future__ import annotations

import contextvars
import json
import os
from typing import Any, Callable

from crewai.events import BaseEventListener
from crewai.events.base_events import BaseEvent
from crewai.events.types.agent_events import (
    AgentExecutionCompletedEvent,
    AgentExecutionErrorEvent,
    AgentExecutionStartedEvent,
)
from crewai.events.types.crew_events import (
    CrewKickoffCompletedEvent,
    CrewKickoffFailedEvent,
    CrewKickoffStartedEvent,
)
from crewai.events.types.flow_events import (
    FlowFinishedEvent,
    FlowStartedEvent,
    MethodExecutionFailedEvent,
    MethodExecutionFinishedEvent,
    MethodExecutionStartedEvent,
)
from crewai.events.types.knowledge_events import (
    KnowledgeQueryFailedEvent,
    KnowledgeRetrievalCompletedEvent,
    KnowledgeRetrievalStartedEvent,
    KnowledgeSearchQueryFailedEvent,
)
from crewai.events.types.llm_events import (
    LLMCallCompletedEvent,
    LLMCallFailedEvent,
    LLMCallStartedEvent,
    LLMStreamChunkEvent,
)
from crewai.events.types.mcp_events import (
    MCPConnectionCompletedEvent,
    MCPConnectionFailedEvent,
    MCPConnectionStartedEvent,
    MCPToolExecutionCompletedEvent,
    MCPToolExecutionFailedEvent,
    MCPToolExecutionStartedEvent,
)
from crewai.events.types.task_events import TaskCompletedEvent, TaskFailedEvent, TaskStartedEvent
from crewai.events.types.tool_usage_events import (
    ToolUsageErrorEvent,
    ToolUsageFinishedEvent,
    ToolUsageStartedEvent,
)
from crewai.mcp.tool_resolver import MCPToolResolver
from crewai.utilities.string_utils import sanitize_tool_name

from support_system.crews.finance_crew.mcp_config import (
    FINANCE_TOOL_TITLES,
    finance_hub_service,
    finance_tool_names,
)
from support_system.crews.hr_crew.mcp_config import HR_TOOL_TITLES, hr_tool_names
from support_system.guardrails.config import get_settings as guardrail_settings
from support_system.guardrails.detectors.pii import minimize_tool_result, redact_fields
from support_system.guardrails.events import GuardrailCheckEvent
from support_system.rag.events import (
    RagSearchCompletedEvent,
    RagSearchFailedEvent,
    RagSearchStartedEvent,
)
from support_system.mcp_hub import (
    HUB_NAME,
    SERVICE_TITLES,
    hub_url,
    is_hub_url,
    split_tool_name,
)

# The run (chat request) that is executing in the current context.
current_run_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_run_id", default=None
)

MAX_TEXT = 4000


def clip(value: Any, limit: int = MAX_TEXT) -> Any:
    """Make a value JSON-safe and keep long strings short."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + f" … (+{len(value) - limit} chars)"
    if hasattr(value, "model_dump"):
        try:
            value = value.model_dump(mode="json")
        except Exception:  # noqa: BLE001
            return clip(str(value), limit)
    if isinstance(value, dict):
        return {str(k): clip(v, limit) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [clip(v, limit) for v in value]
    try:
        json.dumps(value)
        return value
    except TypeError:
        return clip(str(value), limit)


MAX_RESULT_JSON = 200_000  # MCP results bigger than this stay (clipped) text


def tool_result(value: Any) -> Any:
    """MCP tool results are usually JSON text: keep them as data for the UI's grids.

    Sensitive fields (salary, national code, mobile, e-mail... GUARDRAILS_SENSITIVE_FIELDS)
    are masked here too: the trace is sent to the browser and stored with the run,
    so it must not show what the agent itself was not allowed to see.
    """
    sensitive = guardrail_settings().sensitive_fields if guardrail_settings().enabled else ()
    if isinstance(value, str):
        text = value.strip()
        if text[:1] in "[{" and len(text) <= MAX_RESULT_JSON:
            try:
                data = json.loads(text)
                return redact_fields(data, sensitive)[0] if sensitive else data
            except json.JSONDecodeError:
                pass
        return clip(value)
    if sensitive and isinstance(value, (dict, list)):
        value = redact_fields(value, sensitive)[0]
    return clip(value, 20000)


def _masked_text(value: Any) -> Any:
    if isinstance(value, str) and guardrail_settings().enabled:
        return clip(minimize_tool_result(value, guardrail_settings().sensitive_fields)[0])
    return clip(value)


def _output_text(output: Any) -> str | None:
    if output is None:
        return None
    for attr in ("raw", "output"):
        if hasattr(output, attr) and isinstance(getattr(output, attr), str):
            return getattr(output, attr)
    return str(output)


def _messages(messages: Any) -> Any:
    """LLM prompt messages, trimmed for display."""
    if isinstance(messages, str):
        return [{"role": "user", "content": clip(messages, 3000)}]
    if not isinstance(messages, list):
        return None
    out = []
    for m in messages[-8:]:
        if isinstance(m, dict):
            content = m.get("content")
            if isinstance(content, list):  # multimodal parts
                content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
            out.append({"role": m.get("role", "?"), "content": clip(content or "", 3000)})
    return out


TOOL_TITLES = {**FINANCE_TOOL_TITLES, **HR_TOOL_TITLES}


def _friendly_server(name: str | None, url: str | None) -> str | None:
    """CrewAI names stdio servers after their command line; show the finance server's real name."""
    finance_url = os.getenv("FINANCE_MCP_URL", "").strip()
    text = f"{name or ''} {url or ''}"
    if "finance_server" in text or (finance_url and finance_url in text):
        return "academy-finance"
    return name


def _mcp_identity(server_name: str | None, url: str | None, tool: str | None) -> dict[str, Any]:
    """Which MCP server / hub service / tool an MCP event is about.

    Hub tools are named "<service>__<tool>": the hub is the MCP server, the
    service is the system behind it (hr-system, local-mcp-5200...).
    """
    if is_hub_url(url):
        service, short = split_tool_name(tool)
        return {
            "server": service or HUB_NAME,
            "hub": HUB_NAME,
            "service": service,
            "service_title": SERVICE_TITLES.get(service or ""),
            "tool": short,
            "tool_full": tool,
            "tool_title": TOOL_TITLES.get(short or ""),
        }
    return {
        "server": _friendly_server(server_name, url),
        "tool": tool,
        "tool_title": TOOL_TITLES.get(tool or ""),
    }


def _hub_agent_tool_names() -> dict[str, str]:
    """Name the agent sees for each hub tool -> the hub's tool name.

    CrewAI names MCP tools "<server>_<tool>" and cuts names longer than 64
    characters (adding a hash), e.g.
    localhost_3000_mcp_hr_system_get_department_departments_a848e153
    -> hr-system__get_department_departments_department_id_get
    """
    url = hub_url()
    if not url:
        return {}
    server = MCPToolResolver._extract_server_name(url)
    names = set(hr_tool_names()) | set(finance_tool_names() if finance_hub_service() else ())
    return {sanitize_tool_name(f"{server}_{sanitize_tool_name(full)}"): full for full in names}


def _mcp_tool_usage(tool_name: str | None) -> dict[str, Any] | None:
    """Recognise the hub's tools in tool_usage events."""
    if not tool_name:
        return None
    full = _hub_agent_tool_names().get(sanitize_tool_name(tool_name))
    if not full:
        return None
    service, short = split_tool_name(full)
    return {
        "hub": HUB_NAME,
        "service": service,
        "service_title": SERVICE_TITLES.get(service or ""),
        "tool": short,
        "tool_full": full,
        "tool_title": TOOL_TITLES.get(short or ""),
    }


def _task_label(task: Any) -> str | None:
    if task is None:
        return None
    return getattr(task, "name", None) or clip(getattr(task, "description", "") or "", 120)


def _details(event: BaseEvent) -> dict[str, Any]:
    """Type specific fields worth showing in the UI."""
    e: Any = event
    t = event.type
    d: dict[str, Any] = {}

    if t == "flow_started":
        d = {"flow": e.flow_name, "inputs": clip(e.inputs)}
    elif t in ("method_execution_started", "method_execution_finished", "method_execution_failed"):
        d = {"flow": e.flow_name, "method": e.method_name}
        if t == "method_execution_finished":
            d["result"] = clip(e.result, 1500)
            d["state"] = clip(e.state, 2000)
        if t == "method_execution_failed":
            d["error"] = clip(str(e.error))
    elif t == "flow_finished":
        d = {"flow": e.flow_name, "result": clip(e.result, 1500)}
    elif t.startswith("crew_kickoff"):
        d = {"crew": e.crew_name}
        if t == "crew_kickoff_completed":
            d["output"] = clip(_output_text(e.output))
            d["total_tokens"] = getattr(e, "total_tokens", None)
        if t == "crew_kickoff_failed":
            d["error"] = clip(str(e.error))
    elif t.startswith("task_"):
        task = getattr(e, "task", None)
        d = {
            "task": _task_label(task),
            "description": clip(getattr(task, "description", None), 1500),
            "expected_output": clip(getattr(task, "expected_output", None), 800),
            "agent": getattr(getattr(task, "agent", None), "role", None) or event.agent_role,
        }
        if t == "task_completed":
            d["output"] = clip(_output_text(e.output))
        if t == "task_failed":
            d["error"] = clip(str(e.error))
    elif t.startswith("agent_execution"):
        agent = getattr(e, "agent", None)
        d = {"agent": getattr(agent, "role", None) or event.agent_role}
        if t == "agent_execution_started":
            d["tools"] = [getattr(tool, "name", str(tool)) for tool in (e.tools or [])]
            d["goal"] = clip(getattr(agent, "goal", None), 800)
        if t == "agent_execution_completed":
            d["output"] = clip(_output_text(e.output))
        if t == "agent_execution_error":
            d["error"] = clip(str(e.error))
    elif t.startswith("llm_call"):
        d = {"model": e.model, "call_id": e.call_id}
        if t == "llm_call_started":
            d["messages"] = _messages(e.messages)
            d["tools"] = [
                (tool.get("function", {}) or {}).get("name") or tool.get("name")
                for tool in (e.tools or [])
                if isinstance(tool, dict)
            ]
        if t == "llm_call_completed":
            d["response"] = clip(e.response if isinstance(e.response, str) else e.response, 4000)
            d["usage"] = clip(getattr(e, "usage", None))
        if t == "llm_call_failed":
            d["error"] = clip(str(e.error))
    elif t == "llm_stream_chunk":
        d = {"call_id": e.call_id, "chunk": e.chunk}
    elif t.startswith("tool_usage"):
        d = {"tool": e.tool_name, "args": clip(e.tool_args)}
        mcp = _mcp_tool_usage(e.tool_name)
        if mcp:
            d["mcp"] = mcp
        if t == "tool_usage_finished":
            d["output"] = _masked_text(e.output)
            d["from_cache"] = e.from_cache
        if t == "tool_usage_error":
            d["error"] = clip(str(e.error))
    elif t.startswith("mcp_"):
        tool = getattr(e, "tool_name", None)
        d = {
            **_mcp_identity(e.server_name, e.server_url, tool),
            "server_id": e.server_name,
            "url": e.server_url,
            "transport": e.transport_type,
        }
        if not t.startswith("mcp_tool_execution"):
            d.pop("tool", None)
            d.pop("tool_title", None)
            if d.get("hub"):
                d["server"] = HUB_NAME
        if t.startswith("mcp_tool_execution"):
            d["args"] = clip(e.tool_args)
        if t == "mcp_tool_execution_completed":
            d["result"] = tool_result(e.result)
            d["duration_ms"] = e.execution_duration_ms
        if t == "mcp_connection_completed":
            d["duration_ms"] = e.connection_duration_ms
        if t.endswith("_failed"):
            d["error"] = clip(str(e.error))
    elif t.startswith("knowledge_"):
        d = {}
        if getattr(e, "query", None):
            d["query"] = clip(e.query, 1000)
        if t == "knowledge_search_query_completed":
            d["retrieved"] = clip(e.retrieved_knowledge, 3000)
        if getattr(e, "error", None):
            d["error"] = clip(str(e.error))
    elif t.startswith("rag_search"):
        # Our RAG pipeline (support_system/rag): query, mode, every stage.
        d = {"query": clip(e.query, 1000), "mode": e.mode}
        if t == "rag_search_started":
            d["domains"] = e.domains
            d["caller"] = e.caller
        if t == "rag_search_completed":
            details = e.details or {}
            d["caller"] = details.get("caller")
            d["results"] = [
                {**r, "text": clip(r.get("text"), 1500)} for r in details.get("results", [])
            ]
            d["diagnostics"] = clip(details.get("diagnostics"), 2000)
        if t == "rag_search_failed":
            d["error"] = clip(e.error)
    elif t == "guardrail_check":
        # support_system/guardrails: one event per guard run (input, context, tool, output, agency...)
        d = {
            "stage": e.stage,
            "guard": e.guard,
            "passed": e.passed,
            "action": e.action,
            "findings": clip(e.findings, 1500),
            "duration_ms": round(e.duration_ms, 1) if e.duration_ms is not None else None,
            "details": clip(e.details, 1500),
        }
    return d


def serialize(event: BaseEvent) -> dict[str, Any]:
    return {
        "id": event.event_id,
        "parent": event.parent_event_id,
        "start": event.started_event_id,
        "seq": event.emission_sequence,
        "ts": event.timestamp.timestamp(),
        "type": event.type,
        "agent": event.agent_role,
        "task": event.task_name if isinstance(event.task_name, str) else None,
        "data": _details(event),
    }


def mcp_calls(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every MCP tool call of a run (which hub / service / tool, status, time).

    Saved with the assistant message so the chat can always show which
    services were used to build the answer.
    """
    by_id = {ev["id"]: ev for ev in events if ev.get("id")}

    def agent_of(ev: dict[str, Any]) -> str | None:
        """MCP events carry no agent role: walk up the parents to the agent."""
        current: dict[str, Any] | None = ev
        for _ in range(30):
            if not current:
                return None
            if current.get("agent"):
                return current["agent"]
            if current.get("type") == "agent_execution_started":
                return (current.get("data") or {}).get("agent")
            current = by_id.get(current.get("parent") or "")
        return None

    calls: dict[str, dict[str, Any]] = {}
    for ev in events:
        t, d = ev.get("type"), ev.get("data") or {}
        if t == "mcp_tool_execution_started":
            calls[ev["id"]] = {
                "id": ev["id"],
                "hub": d.get("hub"),
                "server": d.get("server"),
                "service": d.get("service"),
                "service_title": d.get("service_title"),
                "tool": d.get("tool"),
                "tool_title": d.get("tool_title"),
                "args": d.get("args"),
                "agent": agent_of(ev),
                "status": "running",
            }
        elif t in ("mcp_tool_execution_completed", "mcp_tool_execution_failed") and ev.get("start") in calls:
            call = calls[ev["start"]]
            call["status"] = "done" if t.endswith("completed") else "failed"
            call["duration_ms"] = d.get("duration_ms")
            if "result" in d:
                call["result"] = d["result"]
            if d.get("error"):
                call["error"] = clip(d["error"], 500)
    return list(calls.values())


def knowledge_sources(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Knowledge-base searches of a run with their retrieved passages.

    Saved with the assistant message so the chat can show the sources ([1], [2]...)
    the answer was based on.
    """
    out = []
    for ev in events:
        if ev.get("type") != "rag_search_completed":
            continue
        d = ev.get("data") or {}
        out.append(
            {
                "id": ev.get("id"),
                "query": d.get("query"),
                "mode": d.get("mode"),
                "caller": d.get("caller"),
                "results": [
                    {k: r.get(k) for k in ("citation", "doc_id", "title", "section", "page", "text", "score", "rerank_score")}
                    for r in d.get("results") or []
                ],
            }
        )
    return out


TRACED_EVENTS: list[type[BaseEvent]] = [
    FlowStartedEvent,
    FlowFinishedEvent,
    MethodExecutionStartedEvent,
    MethodExecutionFinishedEvent,
    MethodExecutionFailedEvent,
    CrewKickoffStartedEvent,
    CrewKickoffCompletedEvent,
    CrewKickoffFailedEvent,
    TaskStartedEvent,
    TaskCompletedEvent,
    TaskFailedEvent,
    AgentExecutionStartedEvent,
    AgentExecutionCompletedEvent,
    AgentExecutionErrorEvent,
    LLMCallStartedEvent,
    LLMCallCompletedEvent,
    LLMCallFailedEvent,
    LLMStreamChunkEvent,
    ToolUsageStartedEvent,
    ToolUsageFinishedEvent,
    ToolUsageErrorEvent,
    MCPConnectionStartedEvent,
    MCPConnectionCompletedEvent,
    MCPConnectionFailedEvent,
    MCPToolExecutionStartedEvent,
    MCPToolExecutionCompletedEvent,
    MCPToolExecutionFailedEvent,
    KnowledgeRetrievalStartedEvent,
    KnowledgeRetrievalCompletedEvent,
    KnowledgeQueryFailedEvent,
    KnowledgeSearchQueryFailedEvent,
    RagSearchStartedEvent,
    RagSearchCompletedEvent,
    RagSearchFailedEvent,
    GuardrailCheckEvent,
]

# (run_id | None, serialized event) -> None
Sink = Callable[[str | None, dict[str, Any]], None]


class TraceListener(BaseEventListener):
    """Forwards CrewAI events to `sink`, tagged with the current run id."""

    def __init__(self, sink: Sink) -> None:
        self._sink = sink
        super().__init__()

    def setup_listeners(self, crewai_event_bus) -> None:  # noqa: ANN001
        for event_type in TRACED_EVENTS:
            crewai_event_bus.on(event_type)(self._handle)

    def _handle(self, source: Any, event: BaseEvent) -> None:  # noqa: ARG002
        try:
            self._sink(current_run_id.get(), serialize(event))
        except Exception as exc:  # noqa: BLE001  never break the crew because of the UI
            print(f"[trace] could not serialize {event.type}: {exc}")
