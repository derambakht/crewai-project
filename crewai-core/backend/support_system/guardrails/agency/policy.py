"""Tool policy: what each tool may do, and which arguments are acceptable.

Every tool an agent can see is listed with its risk level and argument rules.
Tool arguments are written by the LLM, so they are untrusted input to the
downstream system (OWASP LLM05 + LLM06): types, ranges, enums and string
lengths are validated before the call; unknown arguments are dropped.

    risk   read         looks data up
           write        creates or changes data (needs a grant with risk >= write)
           destructive  deletes / terminates / approves (needs risk = destructive,
                        which the Flow never issues without a signed human approval)

Tools that are not in the catalog are treated as `destructive` (deny by default).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from support_system.mcp_hub import split_tool_name

RISK_ORDER = {"read": 0, "write": 1, "destructive": 2}
_RE_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class Param:
    type: str                      # int | str | bool | enum
    required: bool = False
    min: int | None = None
    max: int | None = None
    max_len: int = 200
    choices: tuple[str, ...] = ()

    def check(self, name: str, value: Any) -> tuple[Any, str | None]:
        """(coerced value, error)"""
        if value is None:
            return None, (f"{name} is required" if self.required else None)
        if self.type == "int":
            if isinstance(value, bool):
                return value, f"{name} must be an integer"
            try:
                value = int(str(value).strip())
            except ValueError:
                return value, f"{name} must be an integer"
            if self.min is not None and value < self.min:
                return value, f"{name} must be >= {self.min}"
            if self.max is not None and value > self.max:
                return value, f"{name} must be <= {self.max}"
            return value, None
        if self.type == "bool":
            if isinstance(value, bool):
                return value, None
            return value, f"{name} must be true/false"
        text = str(value)
        if _RE_CONTROL.search(text):
            return value, f"{name} contains control characters"
        if len(text) > self.max_len:
            return value, f"{name} is longer than {self.max_len} characters"
        if self.type == "enum":
            match = next((c for c in self.choices if c.lower() == text.lower()), None)
            if match is None:
                return value, f"{name} must be one of {', '.join(self.choices)}"
            return match, None
        if re.search(r"\.\./|\.\.\\|[<>{}`$]", text):
            return value, f"{name} contains forbidden characters"
        return text, None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    risk: str
    params: dict[str, Param] = field(default_factory=dict)
    max_calls: int = 5
    title: str = ""


_ID = Param("int", required=True, min=1, max=10**9)
_OPT_ID = Param("int", min=1, max=10**9)
_STUDENT = Param("int", required=True, min=1, max=10**12)

CATALOG: dict[str, ToolSpec] = {s.name: s for s in [
    # ---- finance (academy-finance MCP server / hub service local-mcp-5200)
    ToolSpec("get_student_financial_status", "read", {"studentId": _STUDENT}, 3, "وضعیت مالی دانشجو"),
    ToolSpec("get_student_payments", "read", {"studentId": _STUDENT}, 3, "پرداخت‌های دانشجو"),
    ToolSpec("get_student_installments", "read",
             {"studentId": _STUDENT, "status": Param("enum", choices=("Paid", "PartiallyPaid", "Pending", "Overdue"))}, 4,
             "اقساط دانشجو"),
    # lists every student: never granted to an agent (data of other people)
    ToolSpec("search_students", "destructive", {"query": Param("str", max_len=80)}, 0, "جستجوی دانشجویان"),

    # ---- HR system (hub service hr-system, read tools)
    ToolSpec("summary_reports_summary_get", "read", {}, 2),
    ToolSpec("list_departments_departments_get", "read", {}, 2),
    ToolSpec("get_department_departments_department_id_get", "read", {"department_id": _ID}, 4),
    ToolSpec("department_employees_departments_department_id_employees_get", "read", {"department_id": _ID}, 4),
    ToolSpec("list_employees_employees_get", "read", {
        "search": Param("str", max_len=60),
        "department_id": _OPT_ID,
        "status": Param("enum", choices=("active", "on_leave", "terminated")),
        "skip": Param("int", min=0, max=1000),
        "limit": Param("int", min=1, max=50),
    }, 6),
    ToolSpec("get_employee_employees_employee_id_get", "read", {"employee_id": _ID}, 6),
    ToolSpec("employee_leaves_employees_employee_id_leaves_get", "read", {"employee_id": _ID}, 4),
    ToolSpec("list_leaves_leaves_get", "read",
             {"employee_id": _OPT_ID, "status": Param("enum", choices=("pending", "approved", "rejected"))}, 4),
    ToolSpec("get_leave_leaves_leave_id_get", "read", {"leave_id": _ID}, 4),

    # ---- HR system write operations (exposed by the hub, never granted by the Flow)
    ToolSpec("create_employee_employees_post", "write"),
    ToolSpec("update_employee_employees_employee_id_patch", "write"),
    ToolSpec("create_leave_leaves_post", "write"),
    ToolSpec("create_department_departments_post", "write"),
    ToolSpec("update_department_departments_department_id_put", "write"),
    ToolSpec("terminate_employee_employees_employee_id_terminate_post", "destructive"),
    ToolSpec("delete_employee_employees_employee_id_delete", "destructive"),
    ToolSpec("approve_leave_leaves_leave_id_approve_post", "destructive"),
    ToolSpec("reject_leave_leaves_leave_id_reject_post", "destructive"),
    ToolSpec("delete_leave_leaves_leave_id_delete", "destructive"),
    ToolSpec("delete_department_departments_department_id_delete", "destructive"),

    # ---- knowledge base
    ToolSpec("search_knowledge_base", "read",
             {"query": Param("str", required=True, max_len=500), "mode": Param("enum", choices=("hybrid", "semantic", "keyword"))}, 4),
]}

_WRITE_HINT = re.compile(r"(_post|_put|_patch|_delete)$|^(create|update|delete|remove|terminate|approve|reject|cancel|hire|fire|set|send|pay)_")


def short_name(name: str) -> str:
    return split_tool_name(name)[1] or name


def spec_for(name: str) -> ToolSpec:
    """Catalog entry; unknown tools are treated as destructive (deny by default)."""
    short = short_name(name)
    spec = CATALOG.get(short)
    if spec:
        return spec
    risk = "destructive"
    return ToolSpec(short, risk, {}, 0, "unknown tool" if not _WRITE_HINT.search(short) else "unknown write tool")


def risk_allowed(tool_risk: str, ceiling: str) -> bool:
    return RISK_ORDER.get(tool_risk, 2) <= RISK_ORDER.get(ceiling, 0)


def validate_arguments(spec: ToolSpec, args: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    """(clean arguments, errors, dropped unknown arguments)."""
    clean: dict[str, Any] = {}
    errors: list[str] = []
    dropped: list[str] = []
    for key, value in args.items():
        if key not in spec.params:
            if spec.params or spec.risk == "read":
                dropped.append(key)
                continue
            clean[key] = value
            continue
        coerced, err = spec.params[key].check(key, value)
        if err:
            errors.append(err)
        elif coerced is not None:
            clean[key] = coerced
    for key, p in spec.params.items():
        if p.required and key not in args:
            errors.append(f"{key} is required")
    return clean, errors, dropped
