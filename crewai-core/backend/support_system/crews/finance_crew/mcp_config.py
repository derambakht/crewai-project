"""Connection settings for the Finance MCP server.

Three options, in this order (see `.env`):

1. Through the organization's MCP hub (support_system/mcp_hub.py):

    MCP_HUB_URL=http://localhost:3000/mcp
    MCP_HUB_TOKEN=...
    FINANCE_MCP_SERVICE=local-mcp-5200   # hub service that holds the finance tools

2. Directly:

    FINANCE_MCP_URL=http://localhost:5200/mcp
    FINANCE_MCP_TRANSPORT=http        # or "sse" if the server uses Server-Sent Events
    FINANCE_MCP_TOKEN=...             # optional, sent as "Authorization: Bearer <token>"

3. If both are empty, the local mock server (mcp_mock/finance_server.py)
is started over stdio instead, so the crew can be developed offline.
"""

import os
import sys
from pathlib import Path
from typing import Any

from crewai.mcp import MCPServerHTTP, MCPServerSSE, MCPServerStdio

from support_system.mcp_hub import HUB_NAME, hub_enabled, hub_server, hub_tool_names, hub_url

MOCK_SERVER = Path(__file__).resolve().parents[3] / "mcp_mock" / "finance_server.py"

# Only these tools are given to the agent. The server also has `search_students`,
# which can list every student, so it is deliberately left out.
FINANCE_TOOLS = {
    "get_student_financial_status",
    "get_student_payments",
    "get_student_installments",
}


FINANCE_TOOL_TITLES = {
    "get_student_financial_status": "وضعیت مالی دانشجو",
    "get_student_payments": "پرداخت‌های دانشجو",
    "get_student_installments": "اقساط دانشجو",
    "search_students": "جستجوی دانشجویان",
}


def _only_finance_tools(tool: dict[str, Any]) -> bool:
    return tool.get("original_name", tool.get("name")) in FINANCE_TOOLS


def _mock_server_stdio() -> MCPServerStdio:
    """The mock server, started with a short command line.

    CrewAI names stdio servers "<command>_<args>" and prefixes every tool name
    with it (max 64 chars, longer names get cut and hashed). With full paths the
    agent would see tools like "d_fad_ai_course_..._c7faaa35" instead of
    "python_mcp_mock_finance_server_py_get_student_installments", so we run
    `python mcp_mock/finance_server.py` and make sure "python" is the current
    interpreter (same as activating the venv).
    """
    python_dir = os.path.dirname(sys.executable)
    path = os.environ.get("PATH", "")
    if not path.lower().startswith(python_dir.lower() + os.pathsep):
        os.environ["PATH"] = python_dir + os.pathsep + path
    try:
        script = os.path.relpath(MOCK_SERVER)  # entry points run from backend/
    except ValueError:  # different drive on Windows
        script = str(MOCK_SERVER)
    return MCPServerStdio(
        command="python", args=[script.replace("\\", "/")], tool_filter=_only_finance_tools
    )


def finance_hub_service() -> str:
    """The hub service of the finance tools, or "" when the hub is not used."""
    return os.getenv("FINANCE_MCP_SERVICE", "").strip() if hub_enabled() else ""


def finance_tool_names() -> set[str]:
    """Allowed tool names as the server reports them (hub tools are prefixed)."""
    service = finance_hub_service()
    return hub_tool_names(service, FINANCE_TOOLS) if service else set(FINANCE_TOOLS)


def finance_mcp_server() -> MCPServerHTTP | MCPServerSSE | MCPServerStdio:
    service = finance_hub_service()
    if service:
        return hub_server(service, FINANCE_TOOLS)

    url = os.getenv("FINANCE_MCP_URL", "").strip()
    if not url:
        return _mock_server_stdio()

    token = os.getenv("FINANCE_MCP_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else None

    if os.getenv("FINANCE_MCP_TRANSPORT", "http").strip().lower() == "sse":
        return MCPServerSSE(url=url, headers=headers, tool_filter=_only_finance_tools)
    return MCPServerHTTP(url=url, headers=headers, tool_filter=_only_finance_tools)


def describe_finance_mcp() -> str:
    service = finance_hub_service()
    if service:
        return f"{HUB_NAME} › {service} ({hub_url()})"
    return os.getenv("FINANCE_MCP_URL", "").strip() or f"mock (stdio: {MOCK_SERVER.name})"
