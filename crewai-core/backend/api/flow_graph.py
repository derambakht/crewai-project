"""The SupportFlow graph for the UI's schematic view.

Nodes and edges come from CrewAI itself (`build_flow_structure`, the same data
`flow.plot()` uses), so the diagram always matches the code in flow.py.
METHOD_INFO only adds human friendly labels and which crew/agents each step runs.
"""

from __future__ import annotations

from typing import Any

from crewai.flow.visualization import build_flow_structure

from support_system.crews.finance_crew.mcp_config import FINANCE_TOOLS, finance_hub_service
from support_system.crews.hr_crew.mcp_config import HR_TOOLS, hr_enabled, hr_service
from support_system.flow import SupportFlow
from support_system.mcp_hub import HUB_NAME

METHOD_INFO: dict[str, dict[str, Any]] = {
    "screen_input": {
        "label": "گاردریل ورودی",
        "team": "guardrail",
        "description": "Guardrails AI: تزریق پرامپت، جیلبریک، محتوای مضر، خروج از حوزه، حذف اطلاعات حساس و سقف طول پیام",
    },
    "input_gate": {"label": "دروازه امنیتی", "team": "router", "description": "ادامه پردازش یا پاسخ امن بدون اجرای crew"},
    "refuse_input": {
        "label": "پاسخ امن",
        "team": "guardrail",
        "description": "پیام رد شد (حمله، نامرتبط یا مضر) یا خوش‌آمدگویی: پاسخ ثابت بدون فراخوانی LLM",
    },
    "screen_output": {
        "label": "گاردریل خروجی",
        "team": "guardrail",
        "description": "نشت پرامپت، اطلاعات حساس، محتوای مضر، توهم (تطبیق با منابع) و پاک‌سازی Markdown",
    },
    "classify_message": {
        "label": "دسته‌بندی پیام",
        "team": "intake",
        "crew": "IntakeCrew",
        "agents": ["intake_agent"],
        "description": "تشخیص نوع پیام (فنی / شکایت / مالی / منابع انسانی) و استخراج شماره دانشجویی",
    },
    "route_message": {"label": "مسیریاب اصلی", "team": "router", "description": "انتخاب تیم بر اساس دسته‌بندی"},
    "triage_technical": {
        "label": "بررسی مشکل فنی",
        "team": "technical",
        "crew": "TechnicalCrew.triage_crew",
        "agents": ["support_agent"],
        "knowledge": ["platform"],
        "description": "جستجوی قوانین مسیریابی در پایگاه دانش (RAG)، خلاصه مشکل و انتخاب کارشناس دیتابیس یا شبکه",
    },
    "route_technical": {"label": "انتخاب کارشناس", "team": "router", "description": "database یا network"},
    "solve_technical": {
        "label": "حل مشکل فنی",
        "team": "technical",
        "crew": "TechnicalCrew.specialist_crew",
        "agents": ["database_agent", "network_agent"],
        "knowledge": ["database", "network", "platform"],
        "description": "بازیابی دستورالعمل‌ها از پایگاه دانش (جستجوی هیبرید + rerank) و پاسخ کارشناس با ذکر منبع",
    },
    "assess_complaint": {
        "label": "ارزیابی شکایت",
        "team": "law",
        "crew": "LawCrew.assessment_crew",
        "agents": ["complaint_analyst"],
        "description": "تعیین نوع و شدت شکایت",
    },
    "route_complaint": {"label": "نوع شکایت", "team": "router", "description": "دلخوری / بازگشت وجه / اخراج استاد"},
    "human_review": {
        "label": "بررسی انسانی",
        "team": "human",
        "description": "تصمیم نهایی درباره اخراج استاد با انسان است (approve / reject / investigate)",
    },
    "write_legal_response": {
        "label": "پاسخ حقوقی",
        "team": "law",
        "crew": "LawCrew.response_crew",
        "agents": ["legal_advisor"],
        "knowledge": ["policy"],
        "description": "بازیابی مواد آیین‌نامه از پایگاه دانش و نوشتن پاسخ رسمی با ذکر منبع",
    },
    "verify_student_id": {
        "label": "اعتبارسنجی شماره دانشجویی",
        "team": "router",
        "description": "شماره ورودی ← شماره داخل پیام ← پرسش از کاربر (حداکثر ۳ بار)",
    },
    "handle_finance": {
        "label": "تیم مالی (MCP)",
        "team": "finance",
        "crew": "FinanceCrew",
        "agents": ["finance_analyst", "finance_advisor"],
        "mcp": ["academy-finance"],
        "mcp_tools": sorted(FINANCE_TOOLS),
        "description": "دریافت داده از سرور MCP مالی و نوشتن پاسخ",
    },
    "reject_finance": {
        "label": "عدم احراز شماره دانشجویی",
        "team": "finance",
        "description": "پاسخ ثابت: شماره دانشجویی معتبر لازم است",
    },
    "handle_hr": {
        "label": "تیم منابع انسانی (MCP)",
        "team": "hr",
        "crew": "HRCrew",
        "agents": ["hr_analyst", "hr_responder"],
        "mcp": ["hr-system"],
        "mcp_tools": sorted(HR_TOOLS),
        "description": "جستجو در سیستم منابع انسانی (کارمندان، دپارتمان‌ها، مرخصی‌ها) از طریق MCP hub و نوشتن پاسخ",
    },
}


def _mcp_sources() -> dict[str, str]:
    """Where each team's MCP tools come from (shown on the diagram)."""
    finance = finance_hub_service()
    return {
        "handle_finance": f"{HUB_NAME} › {finance}" if finance else "academy-finance",
        "handle_hr": f"{HUB_NAME} › {hr_service()}" if hr_enabled() else "not configured",
    }

AGENT_TO_METHOD: dict[str, str] = {
    agent: method for method, info in METHOD_INFO.items() for agent in info.get("agents", [])
}


def flow_graph() -> dict[str, Any]:
    structure = build_flow_structure(SupportFlow())
    sources = _mcp_sources()
    nodes = []
    for name, node in structure["nodes"].items():
        info = METHOD_INFO.get(name, {})
        if name in sources:
            info = {**info, "mcp": [sources[name]]}
        nodes.append(
            {
                "id": name,
                "type": node.get("type"),
                "is_router": bool(node.get("is_router")),
                # CrewAI <=1.14: router_paths / router_path_label, >=1.15: router_events / router_event
                "router_paths": node.get("router_paths") or node.get("router_events") or [],
                "trigger_methods": node.get("trigger_methods", []),
                "label": info.get("label", name),
                **{k: v for k, v in info.items() if k != "label"},
            }
        )
    edges = []
    for e in structure["edges"]:
        label = e.get("router_path_label") or e.get("router_event")
        edges.append(
            {
                "id": f"{e['source']}->{e['target']}:{label or ''}",
                "source": e["source"],
                "target": e["target"],
                "label": label,
                "is_router_path": bool(e.get("is_router_path") or e.get("is_router_event")),
            }
        )
    return {
        "name": "SupportFlow",
        "nodes": nodes,
        "edges": edges,
        "start_methods": structure.get("start_methods", []),
        "router_methods": structure.get("router_methods", []),
    }
