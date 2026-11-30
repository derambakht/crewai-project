"""The organization's MCP hub.

One MCP endpoint (default http://localhost:3000/mcp) exposes the tools of
several services. Tool names are namespaced as "<service>__<tool>", e.g.

    hr-system__list_employees_employees_get
    local-mcp-5200__get_student_installments

Settings in `.env`:

    MCP_HUB_URL=http://localhost:3000/mcp
    MCP_HUB_TOKEN=...                 # sent as "Authorization: Bearer <token>"
    HR_MCP_SERVICE=hr-system          # service used by the HR team
    FINANCE_MCP_SERVICE=local-mcp-5200  # service used by the finance team

`hub_server(service, tools)` gives an agent only the listed tools of one
service, so each team sees its own tools and nothing else.
"""

from __future__ import annotations

import os
from typing import Any, Iterable

from crewai.mcp import MCPServerHTTP

HUB_NAME = "org-mcp-hub"
SEPARATOR = "__"

# Titles of the hub services (the hub describes them in its MCP instructions).
SERVICE_TITLES = {
    "hr-system": "سیستم منابع انسانی",
    "local-mcp-5200": "سیستم مالی آموزشگاه",
}


def hub_url() -> str:
    return os.getenv("MCP_HUB_URL", "").strip()


def hub_enabled() -> bool:
    return bool(hub_url())


def hub_headers() -> dict[str, str] | None:
    token = os.getenv("MCP_HUB_TOKEN", "").strip()
    return {"Authorization": f"Bearer {token}"} if token else None


def split_tool_name(name: str | None) -> tuple[str | None, str | None]:
    """'hr-system__list_leaves_leaves_get' -> ('hr-system', 'list_leaves_leaves_get')."""
    if not name or SEPARATOR not in name:
        return None, name
    service, tool = name.split(SEPARATOR, 1)
    return service, tool


def hub_tool_names(service: str, tools: Iterable[str]) -> set[str]:
    return {f"{service}{SEPARATOR}{tool}" for tool in tools}


def hub_server(service: str, tools: Iterable[str]) -> MCPServerHTTP:
    """The hub as a CrewAI MCP server, limited to `tools` of `service`."""
    allowed = hub_tool_names(service, tools)

    def only_allowed(tool: dict[str, Any]) -> bool:
        return tool.get("original_name", tool.get("name")) in allowed

    return MCPServerHTTP(url=hub_url(), headers=hub_headers(), tool_filter=only_allowed)


def is_hub_url(url: str | None) -> bool:
    base = hub_url()
    return bool(base and url and url.rstrip("/") == base.rstrip("/"))
