"""MCP servers the UI can browse and call directly.

- Built-in servers, with the same rules as the agents that use them:
  * academy-finance (FinanceCrew): only the tools in FINANCE_TOOLS, and
    `studentId` is pinned to the student ID of the caller.
  * hr-system (HRCrew, only when the MCP hub is configured): only the
    read tools in HR_TOOLS.
  Both go through the organization's MCP hub when it is configured
  (support_system/mcp_hub.py); hub tool names are "<service>__<tool>".
- Extra servers (streamable HTTP / SSE, and stdio when MCP_ALLOW_STDIO=true)
  can be added from the UI and are saved in data/mcp_servers.json.

Every operation opens a short-lived MCP session in its own thread/event loop,
so stdio servers also work on Windows regardless of the server's loop type.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any, AsyncIterator

from crewai.mcp import MCPServerHTTP, MCPServerSSE, MCPServerStdio
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamablehttp_client

from api.store import DATA_DIR, new_id
from api.trace import clip
from support_system.crews.finance_crew.mcp_config import (
    FINANCE_TOOL_TITLES,
    describe_finance_mcp,
    finance_hub_service,
    finance_mcp_server,
    finance_tool_names,
)
from support_system.crews.hr_crew.mcp_config import (
    HR_TOOL_TITLES,
    describe_hr_mcp,
    hr_enabled,
    hr_mcp_server,
    hr_service,
    hr_tool_names,
)
from support_system.guardrails.config import get_settings as guardrail_settings
from support_system.guardrails.detectors.pii import redact_fields
from support_system.mcp_hub import HUB_NAME, SERVICE_TITLES, split_tool_name
from support_system.student_identity import is_valid_student_id, normalize_student_id

SERVERS_FILE = DATA_DIR / "mcp_servers.json"
FINANCE_ID = "academy-finance"
HR_ID = "hr-system"
TOOL_TITLES = {**FINANCE_TOOL_TITLES, **HR_TOOL_TITLES}
TIMEOUT = 30


class MCPError(Exception):
    pass


def stdio_allowed() -> bool:
    return os.getenv("MCP_ALLOW_STDIO", "false").strip().lower() in ("1", "true", "yes")


def _connection(cfg: MCPServerHTTP | MCPServerSSE | MCPServerStdio) -> dict[str, Any]:
    if isinstance(cfg, MCPServerStdio):
        return {"transport": "stdio", "command": cfg.command, "args": list(cfg.args), "env": cfg.env}
    transport = "sse" if isinstance(cfg, MCPServerSSE) else "http"
    return {"transport": transport, "url": cfg.url, "headers": cfg.headers or {}}


def _finance_server() -> dict[str, Any]:
    service = finance_hub_service()
    return {
        "id": FINANCE_ID,
        "name": "academy-finance",
        "description": "سرور مالی آموزشگاه - همان سروری که agent مالی (finance_analyst) استفاده می‌کند",
        "builtin": True,
        "used_by": ["finance_analyst"],
        "location": describe_finance_mcp(),
        "hub": HUB_NAME if service else None,
        "service": service or None,
        "allowed_tools": sorted(finance_tool_names()),
        "pinned_argument": "studentId",
        **_connection(finance_mcp_server()),
    }


def _hr_server() -> dict[str, Any]:
    service = hr_service()
    return {
        "id": HR_ID,
        "name": "hr-system",
        "description": f"{SERVICE_TITLES.get(service, service)} - از طریق {HUB_NAME}؛ "
        "همان ابزارهای فقط‌خواندنی که agent منابع انسانی (hr_analyst) استفاده می‌کند",
        "builtin": True,
        "used_by": ["hr_analyst"],
        "location": describe_hr_mcp(),
        "hub": HUB_NAME,
        "service": service,
        "allowed_tools": sorted(hr_tool_names()),
        **_connection(hr_mcp_server()),
    }


def _builtin() -> dict[str, dict[str, Any]]:
    servers = {FINANCE_ID: _finance_server()}
    if hr_enabled():
        servers[HR_ID] = _hr_server()
    return servers


def _tool_title(name: str) -> str | None:
    return TOOL_TITLES.get(split_tool_name(name)[1] or name)


class MCPRegistry:
    def __init__(self, path: Path = SERVERS_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._custom: dict[str, dict[str, Any]] = {}
        if path.exists():
            try:
                self._custom = {s["id"]: s for s in json.loads(path.read_text(encoding="utf-8"))}
            except (json.JSONDecodeError, KeyError, TypeError):
                print(f"[mcp] {path} is corrupt, ignoring it")

    # ---------- registry ----------
    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps(list(self._custom.values()), ensure_ascii=False, indent=1), encoding="utf-8"
        )

    def servers(self) -> list[dict[str, Any]]:
        with self._lock:
            return [*_builtin().values(), *self._custom.values()]

    def get(self, server_id: str) -> dict[str, Any]:
        builtin = _builtin()
        if server_id in builtin:
            return builtin[server_id]
        with self._lock:
            server = self._custom.get(server_id)
        if not server:
            raise KeyError(server_id)
        return server

    def add(self, data: dict[str, Any]) -> dict[str, Any]:
        transport = data.get("transport", "http")
        name = (data.get("name") or "").strip()
        if not name:
            raise MCPError("name is required")
        server: dict[str, Any] = {
            "id": new_id(),
            "name": name,
            "description": (data.get("description") or "").strip(),
            "builtin": False,
            "transport": transport,
        }
        if transport in ("http", "sse"):
            url = (data.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                raise MCPError("url must start with http:// or https://")
            server |= {"url": url, "headers": data.get("headers") or {}}
        elif transport == "stdio":
            if not stdio_allowed():
                raise MCPError("stdio servers are disabled. Set MCP_ALLOW_STDIO=true in backend/.env")
            command = (data.get("command") or "").strip()
            if not command:
                raise MCPError("command is required")
            server |= {"command": command, "args": list(data.get("args") or []), "env": data.get("env") or None}
        else:
            raise MCPError(f"unknown transport: {transport}")
        with self._lock:
            self._custom[server["id"]] = server
            self._save()
        return server

    def remove(self, server_id: str) -> bool:
        if server_id in (FINANCE_ID, HR_ID):
            raise MCPError("built-in servers cannot be removed")
        with self._lock:
            removed = self._custom.pop(server_id, None)
            if removed:
                self._save()
        return removed is not None

    # ---------- MCP operations ----------
    def list_tools(self, server_id: str) -> dict[str, Any]:
        server = self.get(server_id)

        async def op(session: ClientSession) -> dict[str, Any]:
            init = getattr(session, "_server_info", None)
            result = await session.list_tools()
            tools = [
                {
                    "name": t.name,
                    "title": _tool_title(t.name),
                    "description": t.description or "",
                    "input_schema": t.inputSchema or {"type": "object", "properties": {}},
                }
                for t in result.tools
            ]
            if server.get("service"):  # hub: only this service's tools belong to this server
                prefix = f"{server['service']}__"
                tools = [t for t in tools if t["name"].startswith(prefix)]
            hidden: list[str] = []
            if server.get("allowed_tools"):
                hidden = [t["name"] for t in tools if t["name"] not in server["allowed_tools"]]
                tools = [t for t in tools if t["name"] in server["allowed_tools"]]
            return {"server": server_id, "tools": tools, "hidden_tools": hidden, "server_info": clip(init)}

        return _run(server, op)

    def call_tool(
        self, server_id: str, tool: str, arguments: dict[str, Any], student_id: str = ""
    ) -> dict[str, Any]:
        server = self.get(server_id)
        arguments = dict(arguments or {})
        notes: list[str] = []

        if server.get("allowed_tools") and tool not in server["allowed_tools"]:
            raise MCPError(f"tool '{tool}' is not allowed on this server")
        pinned = server.get("pinned_argument")
        if pinned:
            sid = normalize_student_id(student_id)
            if not is_valid_student_id(sid):
                raise MCPError("a valid student ID is required to call the finance tools")
            if str(arguments.get(pinned, sid)) != sid:
                notes.append(f"{pinned} was replaced with the caller's student ID ({sid})")
            arguments[pinned] = int(sid)

        # Sensitive information (OWASP LLM02): the same field policy as the agents
        # (salary, national code, mobile, e-mail... are masked before reaching the browser).
        sensitive = guardrail_settings().sensitive_fields if guardrail_settings().enabled else ()

        async def op(session: ClientSession) -> dict[str, Any]:
            result = await session.call_tool(tool, arguments)
            content = []
            masked: list[str] = []
            for item in result.content:
                if getattr(item, "type", "") == "text":
                    text = item.text
                    try:
                        value, hit = redact_fields(json.loads(text), sensitive)
                        masked += hit
                        content.append({"type": "json", "value": value})
                    except (json.JSONDecodeError, TypeError):
                        content.append({"type": "text", "value": text})
                else:
                    content.append({"type": getattr(item, "type", "unknown"), "value": clip(item)})
            structured = getattr(result, "structuredContent", None)
            if structured is not None and sensitive:
                structured = redact_fields(structured, sensitive)[0]
            if masked:
                notes.append(f"{len(set(masked))} sensitive field(s) masked by the guardrails")
            return {
                "server": server_id,
                "tool": tool,
                "title": _tool_title(tool),
                "arguments": arguments,
                "is_error": bool(result.isError),
                "content": content,
                "structured": clip(structured, 20000),
                "notes": notes,
            }

        return _run(server, op)


@asynccontextmanager
async def _session(server: dict[str, Any]) -> AsyncIterator[ClientSession]:
    transport = server["transport"]
    timeout = timedelta(seconds=TIMEOUT)
    if transport == "stdio":
        params = StdioServerParameters(
            command=server["command"],
            args=server.get("args") or [],
            env={**os.environ, **(server.get("env") or {})},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timeout) as session:
                await session.initialize()
                yield session
    elif transport == "sse":
        async with sse_client(server["url"], headers=server.get("headers") or None) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timeout) as session:
                await session.initialize()
                yield session
    else:
        async with streamablehttp_client(server["url"], headers=server.get("headers") or None) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write, read_timeout_seconds=timeout) as session:
                await session.initialize()
                yield session


def _run(server: dict[str, Any], op) -> dict[str, Any]:  # noqa: ANN001
    """Run `op(session)` in a fresh event loop on a worker thread."""
    outcome: dict[str, Any] = {}

    async def main() -> None:
        async with _session(server) as session:
            outcome["value"] = await asyncio.wait_for(op(session), TIMEOUT)

    def worker() -> None:
        loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
        try:
            loop.run_until_complete(main())
        except BaseException as exc:  # noqa: BLE001
            outcome["error"] = exc
        finally:
            loop.close()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(TIMEOUT + 15)
    if thread.is_alive():
        raise MCPError(f"timeout while talking to MCP server '{server['name']}'")
    if "error" in outcome:
        raise MCPError(_describe(outcome["error"]))
    return outcome["value"]


def _describe(exc: BaseException) -> str:
    # anyio wraps failures in ExceptionGroups; show the innermost useful message.
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return f"{type(exc).__name__}: {exc}"
