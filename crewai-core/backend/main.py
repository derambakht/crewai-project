"""Run the support system from the command line.

Examples:
    python main.py --sample database
    python main.py --sample dismissal
    python main.py --sample installments --student-id 2
    python main.py --sample hr_department   # HR question (tools from the MCP hub)
    python main.py --message "نمی‌توانم وارد حساب کاربری‌ام شوم"
    python main.py            # asks for the message interactively
    python main.py --plot     # writes the flow diagram to support_flow.html
"""

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Windows consoles default to cp1252, which breaks Persian text and CrewAI's emoji logs.
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# CrewAI looks for the `knowledge/` folder in the current directory.
BACKEND_DIR = Path(__file__).resolve().parent
os.chdir(BACKEND_DIR)
load_dotenv(BACKEND_DIR / ".env")
# CrewAI names its local storage after the current folder ("backend" would be
# shared with other projects); keep it inside this project.
os.environ.setdefault("CREWAI_STORAGE_DIR", str(BACKEND_DIR / ".crewai"))

from support_system import guardrails, observability  # noqa: E402
from support_system.flow import SupportFlow  # noqa: E402  (needs env vars loaded first)
from support_system.samples import SAMPLES  # noqa: E402


def run(message: str, student_id: str = "") -> None:
    try:
        _run(message, student_id)
    finally:
        observability.flush()  # send the Langfuse trace before the process exits


def _run(message: str, student_id: str = "") -> None:
    with (
        observability.trace_run(message, run_id="cli", client_id="cli", source="cli") as trace,
        guardrails.guard_session(client_id="cli", user_message=message) as session,
    ):
        flow = SupportFlow()
        try:
            flow.kickoff(inputs={"message": message, "student_id": student_id})
        except Exception:
            if not session.budget.exceeded:
                raise
            print(guardrails.budget_message(session.budget.exceeded))
            trace.finish(guardrails.budget_message(session.budget.exceeded),
                         f"guardrails/budget_{session.budget.exceeded}", None, session)
            return
        state = flow.state
        trace.finish(state.final_response, state.handled_by,
                     state.classification.category if state.classification else None, session)

    state = flow.state
    print("\n" + "#" * 70)
    print(f"Category    : {state.classification.category if state.classification else '-'}")
    print(f"Handled by  : {state.handled_by}")
    report = session.report.to_dict()
    if report["count"]:
        print(f"Guardrails  : {report['count']} finding(s), blocked={report['blocked']}")
        for f in report["findings"]:
            print(f"   [{f['owasp'] or '-':5}] {f['check']:<22} {f['action']:<9} {f['message'][:90]}")
    print(f"Budget      : {session.budget.snapshot()}")
    if trace.active:
        print(f"Langfuse    : {trace.url or trace.trace_id}")
    if state.student_id:
        print(f"Student ID  : {state.student_id}")
    if state.human_decision:
        print(f"Human review: {state.human_decision.decision} by {state.human_decision.reviewer}")
    print("#" * 70)
    print(state.final_response)


def plot() -> None:
    path = SupportFlow().plot("support_flow.html")
    print(f"Flow diagram written to: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="CrewAI technical & legal support system")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--message", "-m", help="Customer message to process")
    group.add_argument("--sample", "-s", choices=SAMPLES, help="Run a built-in sample message")
    group.add_argument("--plot", action="store_true", help="Generate the flow diagram")
    parser.add_argument("--student-id", default="", help="Student ID (needed for finance requests)")
    args = parser.parse_args()

    if args.plot:
        plot()
        return

    message = args.message or (SAMPLES[args.sample] if args.sample else None)
    if not message:
        message = input("Customer message: ").strip()
    run(message, args.student_id)


if __name__ == "__main__":
    main()
