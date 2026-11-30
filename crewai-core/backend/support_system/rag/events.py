"""RAG events on CrewAI's event bus (shown in the "behind the scenes" panel).

They are not part of CrewAI's scope pairs, so the completed/failed event is
linked to its started event by hand (started_event_id, same parent).
"""

from __future__ import annotations

from typing import Any, Literal

from crewai.events.base_events import BaseEvent
from crewai.events.event_bus import crewai_event_bus


class RagSearchStartedEvent(BaseEvent):
    type: Literal["rag_search_started"] = "rag_search_started"
    query: str
    mode: str
    domains: list[str] | None = None
    caller: str | None = None


class RagSearchCompletedEvent(BaseEvent):
    type: Literal["rag_search_completed"] = "rag_search_completed"
    query: str
    mode: str
    details: dict[str, Any]


class RagSearchFailedEvent(BaseEvent):
    type: Literal["rag_search_failed"] = "rag_search_failed"
    query: str
    mode: str
    error: str


def emit_started(source: Any, query: str, mode: str, domains: list[str] | None, caller: str | None) -> RagSearchStartedEvent:
    event = RagSearchStartedEvent(query=query, mode=mode, domains=domains, caller=caller)
    _emit(source, event)
    return event


def emit_finished(source: Any, started: RagSearchStartedEvent, event: BaseEvent) -> None:
    event.parent_event_id = started.parent_event_id
    event.started_event_id = started.event_id
    _emit(source, event)


def _emit(source: Any, event: BaseEvent) -> None:
    try:
        crewai_event_bus.emit(source, event)
    except Exception:  # noqa: BLE001  tracing must never break a search
        pass
