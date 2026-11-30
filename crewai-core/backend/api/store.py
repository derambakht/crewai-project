"""Very small JSON-file storage for conversations and run traces.

    data/conversations.json   all conversations with their messages
    data/runs/<run_id>.json   the full trace (events + final state) of a request

Good enough for a single-process demo; swap for a database in production.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
RUNS_DIR = DATA_DIR / "runs"
CONVERSATIONS_FILE = DATA_DIR / "conversations.json"
INTERRUPTED = "پردازش این پیام با توقف سرور قطع شد؛ دوباره ارسال کنید. (interrupted: the server was stopped)"


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now() -> float:
    return time.time()


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)


class ConversationStore:
    def __init__(self, path: Path = CONVERSATIONS_FILE) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._items: dict[str, dict[str, Any]] = {}
        if path.exists():
            try:
                self._items = {c["id"]: c for c in json.loads(path.read_text(encoding="utf-8"))}
            except (json.JSONDecodeError, KeyError, TypeError):
                print(f"[store] {path} is corrupt, starting with an empty history")
        self._fail_interrupted_runs()

    def _fail_interrupted_runs(self) -> None:
        """Runs live in memory: a message still "running" at startup belongs to a run
        that died with the previous server process. Mark it failed so the UI stops
        waiting for it and offers a retry."""
        changed = False
        for conv in self._items.values():
            for msg in conv.get("messages", []):
                if msg.get("role") == "assistant" and msg.get("status") in ("running", "waiting_input"):
                    msg["status"] = "failed"
                    msg["error"] = INTERRUPTED
                    changed = True
        if changed:
            self._save()

    def _save(self) -> None:
        _write_json(self._path, list(self._items.values()))

    # ---------- conversations ----------
    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            items = [
                {k: v for k, v in c.items() if k != "messages"} | {"message_count": len(c["messages"])}
                for c in self._items.values()
            ]
        return sorted(items, key=lambda c: c["updated_at"], reverse=True)

    def get(self, conversation_id: str) -> dict[str, Any] | None:
        with self._lock:
            conv = self._items.get(conversation_id)
            return json.loads(json.dumps(conv, default=str)) if conv else None

    def create(self, title: str = "گفتگوی جدید", student_id: str = "") -> dict[str, Any]:
        with self._lock:
            conv = {
                "id": new_id(),
                "title": title,
                "student_id": student_id,
                "created_at": now(),
                "updated_at": now(),
                "messages": [],
            }
            self._items[conv["id"]] = conv
            self._save()
            return dict(conv)

    def update(self, conversation_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            conv = self._items.get(conversation_id)
            if not conv:
                return None
            conv.update({k: v for k, v in fields.items() if k in ("title", "student_id")})
            conv["updated_at"] = now()
            self._save()
            return self.get(conversation_id)

    def delete(self, conversation_id: str) -> bool:
        with self._lock:
            removed = self._items.pop(conversation_id, None)
            if removed:
                self._save()
            return removed is not None

    # ---------- messages ----------
    def add_message(self, conversation_id: str, role: str, content: str, **extra: Any) -> dict[str, Any]:
        with self._lock:
            conv = self._items[conversation_id]
            msg = {"id": new_id(), "role": role, "content": content, "created_at": now(), **extra}
            conv["messages"].append(msg)
            conv["updated_at"] = now()
            self._save()
            return dict(msg)

    def update_message(self, conversation_id: str, message_id: str, **fields: Any) -> None:
        with self._lock:
            conv = self._items.get(conversation_id)
            if not conv:
                return
            for msg in conv["messages"]:
                if msg["id"] == message_id:
                    msg.update(fields)
                    break
            conv["updated_at"] = now()
            self._save()


def save_run(run_id: str, data: dict[str, Any]) -> None:
    _write_json(RUNS_DIR / f"{run_id}.json", data)


def load_run(run_id: str) -> dict[str, Any] | None:
    if not run_id.isalnum():
        return None
    path = RUNS_DIR / f"{run_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
