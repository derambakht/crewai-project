"""HR system tools, served by the organization's MCP hub.

The hub's `hr-system` service is a REST API exposed as MCP tools (tool names
come from the API routes, e.g. `list_employees_employees_get`).

Only READ tools are given to the agent. The service can also hire, update,
terminate and delete employees, create/approve/reject leave requests and
change departments; a chat message must never be able to trigger those, so
they are left out on purpose.
"""

from __future__ import annotations

import os

from crewai.mcp import MCPServerHTTP

from support_system.mcp_hub import HUB_NAME, hub_enabled, hub_server, hub_tool_names, hub_url

HR_TOOLS = {
    "summary_reports_summary_get",  # dashboard: head count, departments, leaves...
    "list_departments_departments_get",
    "get_department_departments_department_id_get",
    "department_employees_departments_department_id_employees_get",
    "list_employees_employees_get",  # search by name/email/code/position, filters
    "get_employee_employees_employee_id_get",
    "employee_leaves_employees_employee_id_leaves_get",
    "list_leaves_leaves_get",  # filter by employee and status
    "get_leave_leaves_leave_id_get",
}


# Human friendly titles for the UI (behind-the-scenes view, MCP explorer).
HR_TOOL_TITLES = {
    "summary_reports_summary_get": "گزارش خلاصه منابع انسانی",
    "list_departments_departments_get": "لیست دپارتمان‌ها",
    "get_department_departments_department_id_get": "اطلاعات دپارتمان",
    "department_employees_departments_department_id_employees_get": "کارمندان دپارتمان",
    "list_employees_employees_get": "جستجوی کارمندان",
    "get_employee_employees_employee_id_get": "اطلاعات کارمند",
    "employee_leaves_employees_employee_id_leaves_get": "سابقه مرخصی کارمند",
    "list_leaves_leaves_get": "لیست درخواست‌های مرخصی",
    "get_leave_leaves_leave_id_get": "جزئیات درخواست مرخصی",
}


def hr_service() -> str:
    return os.getenv("HR_MCP_SERVICE", "hr-system").strip() or "hr-system"


def hr_enabled() -> bool:
    return hub_enabled()


def hr_tool_names() -> set[str]:
    return hub_tool_names(hr_service(), HR_TOOLS)


def hr_mcp_server() -> MCPServerHTTP:
    return hub_server(hr_service(), HR_TOOLS)


def describe_hr_mcp() -> str:
    if not hr_enabled():
        return "not configured (set MCP_HUB_URL in .env)"
    return f"{HUB_NAME} › {hr_service()} ({hub_url()})"
