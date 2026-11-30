"""Guardrail events on CrewAI's event bus, shown in the "behind the scenes" panel.

One `guardrail_check` event per guard run (input / context / tool / output /
agency / consumption) with every finding, the action taken and the time spent.
"""

from __future__ import annotations

from typing import Any, Literal

from crewai.events.base_events import BaseEvent
from crewai.events.event_bus import crewai_event_bus


class GuardrailCheckEvent(BaseEvent):
    type: Literal["guardrail_check"] = "guardrail_check"
    stage: str
    guard: str
    passed: bool
    action: str
    findings: list[dict[str, Any]] = []
    duration_ms: float | None = None
    details: dict[str, Any] = {}


def emit_check(
    stage: str,
    guard: str,
    passed: bool,
    action: str,
    findings: list[dict[str, Any]],
    duration_ms: float | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    try:
        crewai_event_bus.emit(
            None,
            GuardrailCheckEvent(
                stage=stage,
                guard=guard,
                passed=passed,
                action=action,
                findings=findings,
                duration_ms=duration_ms,
                details=details or {},
            ),
        )
    except Exception:  # noqa: BLE001  tracing must never break a guard
        pass
