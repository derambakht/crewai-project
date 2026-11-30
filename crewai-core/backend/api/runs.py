"""Runs SupportFlow for chat requests and streams what happens behind the scenes.

One chat message = one *run*:

    POST /api/chat ──► RunManager.start()
                         └─ worker thread: SupportFlow(reviewer=..., student_id_provider=...).kickoff()
                               │ CrewAI events ──► TraceListener ──► Run.publish() ──► SSE subscribers
                               │
                               ├─ student ID needed?   ─► "input_requested" (kind=student_id)  ─┐
                               └─ instructor dismissal? ─► "input_requested" (kind=human_review) ─┤
                                                                                                  │
    POST /api/runs/{id}/input ─────────────────── answer ──► unblocks the worker thread ◄─────────┘

The console based `reviewer` and `student_id_provider` of SupportFlow are
replaced by functions that ask the UI and wait for the answer.
"""

from __future__ import annotations

import asyncio
import queue
import threading
import time
import traceback
from typing import Any

from crewai.events import crewai_event_bus
from crewai.events.event_context import get_current_parent_id

from api.store import ConversationStore, new_id, now, save_run
from api.trace import TraceListener, clip, current_run_id, knowledge_sources, mcp_calls
from support_system.flow import SupportFlow
from support_system.models import ComplaintAssessment, HumanDecision
from support_system.student_identity import MAX_ATTEMPTS, normalize_student_id

INPUT_TIMEOUT = 15 * 60  # seconds to wait for the student / reviewer
TERMINAL = {"run_completed", "run_failed"}
CONTEXT_TURNS = 2  # previous user/assistant exchanges given to the crews as context


class Run:
    def __init__(self, conversation_id: str, message: str, student_id: str) -> None:
        self.id = new_id()
        self.conversation_id = conversation_id
        self.message = message
        self.student_id = student_id
        self.status = "running"  # running | waiting_input | completed | failed
        self.created_at = now()
        self.events: list[dict[str, Any]] = []
        self.result: dict[str, Any] | None = None
        self.pending_input: dict[str, Any] | None = None
        self.assistant_message_id: str | None = None
        self._answers: queue.Queue[dict[str, Any]] = queue.Queue()
        self._lock = threading.Lock()
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._seq = 0

    # ---------- events ----------
    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._seq += 1
            event = {**event, "n": self._seq}
            self.events.append(event)
            subscribers = list(self._subscribers)
        for loop, q in subscribers:
            try:
                loop.call_soon_threadsafe(q.put_nowait, event)
            except RuntimeError:  # loop closed (client went away)
                pass

    def emit(self, type_: str, **data: Any) -> None:
        """Publish an event that does not come from CrewAI (run lifecycle, human input).

        When called from inside a flow method (human input), CrewAI's current
        scope is that method, so the event is nested under it in the timeline.
        """
        parent = get_current_parent_id() if type_.startswith("input_") else None
        self.publish({"id": new_id(), "parent": parent, "ts": time.time(), "type": type_, "data": data})

    def subscribe(self) -> tuple[list[dict[str, Any]], asyncio.Queue]:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subscribers.append((asyncio.get_running_loop(), q))
            return list(self.events), q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers = [(lp, sq) for lp, sq in self._subscribers if sq is not q]

    # ---------- human input ----------
    def ask(self, kind: str, prompt: dict[str, Any]) -> dict[str, Any] | None:
        """Block the flow thread until the UI answers (or timeout)."""
        request_id = new_id()
        self.pending_input = {"request_id": request_id, "kind": kind, **prompt}
        self.status = "waiting_input"
        self.emit("input_requested", **self.pending_input)
        deadline = time.time() + INPUT_TIMEOUT
        try:
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    self.emit("input_timeout", request_id=request_id, kind=kind)
                    return None
                try:
                    answer = self._answers.get(timeout=remaining)
                except queue.Empty:
                    continue
                if answer.get("request_id") == request_id:
                    return answer
        finally:
            self.pending_input = None
            self.status = "running"

    def answer(self, payload: dict[str, Any]) -> bool:
        pending = self.pending_input
        if not pending or payload.get("request_id") != pending["request_id"]:
            return False
        self._answers.put(payload)
        return True

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "message": self.message,
            "status": self.status,
            "created_at": self.created_at,
            "pending_input": self.pending_input,
            "result": self.result,
            "assistant_message_id": self.assistant_message_id,
        }


class RunManager:
    def __init__(self, conversations: ConversationStore) -> None:
        self.conversations = conversations
        self.runs: dict[str, Run] = {}
        self._lock = threading.Lock()
        TraceListener(self._on_crewai_event)

    # ---------- event routing ----------
    def _on_crewai_event(self, run_id: str | None, event: dict[str, Any]) -> None:
        run = self.runs.get(run_id) if run_id else None
        if run is None:
            # Some libraries run work in threads that do not copy the context.
            # If only one run is active the event can only belong to it.
            active = [r for r in self.runs.values() if r.status in ("running", "waiting_input")]
            run = active[0] if len(active) == 1 else None
        if run is not None:
            run.publish(event)

    # ---------- lifecycle ----------
    def start(self, conversation_id: str, message: str, student_id: str = "") -> Run:
        conv = self.conversations.get(conversation_id)
        if conv is None:
            raise KeyError(conversation_id)

        student_id = normalize_student_id(student_id or conv.get("student_id", ""))
        history = [m for m in conv["messages"] if m["role"] in ("user", "assistant") and m.get("content")]

        run = Run(conversation_id, message, student_id)
        with self._lock:
            self.runs[run.id] = run

        self.conversations.add_message(conversation_id, "user", message, run_id=run.id)
        assistant = self.conversations.add_message(
            conversation_id, "assistant", "", run_id=run.id, status="running"
        )
        run.assistant_message_id = assistant["id"]
        if not conv["messages"] and conv["title"] == "گفتگوی جدید":
            self.conversations.update(conversation_id, title=message.strip().replace("\n", " ")[:60])

        flow_message = self._with_context(message, history)
        threading.Thread(
            target=self._execute, args=(run, flow_message), name=f"run-{run.id}", daemon=True
        ).start()
        return run

    @staticmethod
    def _with_context(message: str, history: list[dict[str, Any]]) -> str:
        """Give the crews the last few turns, so follow-up questions make sense."""
        turns = history[-2 * CONTEXT_TURNS :]
        if not turns:
            return message
        lines = []
        for m in turns:
            who = "Student" if m["role"] == "user" else "Support"
            text = m["content"].strip().replace("\n", " ")
            lines.append(f"{who}: {text[:400]}{'…' if len(text) > 400 else ''}")
        return (
            f"{message}\n\n"
            "[Earlier in this conversation - context only; answer the message above]\n"
            + "\n".join(lines)
        )

    def _execute(self, run: Run, flow_message: str) -> None:
        token = current_run_id.set(run.id)
        run.emit("run_started", message=run.message, student_id=run.student_id)
        try:
            flow = SupportFlow(
                reviewer=self._ui_reviewer(run),
                student_id_provider=self._ui_student_id_provider(run),
            )
            flow.kickoff(inputs={"message": flow_message, "student_id": run.student_id})
            state = flow.state
            crewai_event_bus.flush(timeout=10)  # deliver pending events before "completed"

            run.result = clip(state.model_dump(mode="json"), 20000)
            run.result["message"] = run.message  # without the added context
            run.status = "completed"
            if state.student_id:
                self.conversations.update(run.conversation_id, student_id=state.student_id)
            self.conversations.update_message(
                run.conversation_id,
                run.assistant_message_id,
                content=state.final_response,
                status="completed",
                handled_by=state.handled_by,
                category=state.classification.category if state.classification else None,
                mcp_calls=mcp_calls(list(run.events)),
                knowledge=knowledge_sources(list(run.events)),
            )
            run.emit(
                "run_completed",
                final_response=state.final_response,
                handled_by=state.handled_by,
                state=run.result,
            )
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            crewai_event_bus.flush(timeout=5)
            run.status = "failed"
            error = f"{type(exc).__name__}: {exc}"
            self.conversations.update_message(
                run.conversation_id,
                run.assistant_message_id,
                content="",
                status="failed",
                error=error,
                mcp_calls=mcp_calls(list(run.events)),
                knowledge=knowledge_sources(list(run.events)),
            )
            run.emit("run_failed", error=error)
        finally:
            current_run_id.reset(token)
            save_run(run.id, {**run.summary(), "events": run.events})

    # ---------- human-in-the-loop replacements ----------
    @staticmethod
    def _ui_student_id_provider(run: Run):
        attempts = {"n": 0}

        def provider() -> str:
            attempts["n"] += 1
            answer = run.ask(
                "student_id",
                {
                    "attempt": attempts["n"],
                    "max_attempts": MAX_ATTEMPTS,
                    "question": "برای مشاهده اطلاعات مالی، شماره دانشجویی خود را وارد کنید.",
                },
            )
            value = str((answer or {}).get("student_id", "")).strip()
            run.emit("input_received", kind="student_id", student_id=value)
            return value

        return provider

    @staticmethod
    def _ui_reviewer(run: Run):
        def reviewer(message: str, assessment: ComplaintAssessment) -> HumanDecision:  # noqa: ARG001
            answer = run.ask(
                "human_review",
                {
                    "question": "درخواست اخراج استاد - تصمیم نهایی با انسان است.",
                    "message": run.message,
                    "assessment": assessment.model_dump(mode="json"),
                    "choices": ["approve", "reject", "investigate"],
                },
            )
            if answer is None:
                decision = HumanDecision(
                    decision="investigate", reviewer="system", notes="No reviewer answer (timeout)."
                )
            else:
                decision = HumanDecision(
                    decision=answer.get("decision", "investigate"),
                    reviewer=(answer.get("reviewer") or "unknown").strip(),
                    notes=(answer.get("notes") or "").strip(),
                )
            run.emit("input_received", kind="human_review", decision=decision.model_dump())
            return decision

        return reviewer

    def get(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)
