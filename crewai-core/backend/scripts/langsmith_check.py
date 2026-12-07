"""Check the LangSmith connection and send a test trace (docs/langsmith.md).

    python scripts/langsmith_check.py            # key + server + one test trace (no LLM call)
    python scripts/langsmith_check.py --llm      # ... plus one small OpenAI call (an "llm" run with tokens)

Reads backend/.env. Exit code 0 = the trace was sent, 1 = configuration or connection problem.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
os.chdir(BACKEND_DIR)
load_dotenv(BACKEND_DIR / ".env")

from support_system import observability  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="LangSmith connection check")
    parser.add_argument("--llm", action="store_true", help="also make one small OpenAI call (costs a few tokens)")
    args = parser.parse_args()

    if not os.getenv("LANGSMITH_API_KEY"):
        print("✗ LANGSMITH_API_KEY is not set in backend/.env")
        return 1
    status = observability.langsmith_status(check_auth=True)
    print(f"  endpoint    : {status['endpoint']}")
    print(f"  project     : {status['project']}")
    print(f"  PII masking : {'on' if status['mask_pii'] else 'OFF'}")
    if not status["enabled"]:
        print("✗ LangSmith is turned off (LANGSMITH_ENABLED=false)")
        return 1
    if not status["ready"]:
        print(f"✗ setup failed: {status['error']}")
        return 1
    if not status.get("auth_ok"):
        print(f"✗ the key was not accepted - check LANGSMITH_API_KEY and LANGSMITH_ENDPOINT ({status.get('error')})")
        return 1
    print("✓ key accepted")

    run_id = "check-" + uuid.uuid4().hex[:8]
    message = "تست اتصال LangSmith - شماره موبایل 09121234567 باید ماسک شود"
    with observability.trace_run(message, run_id=run_id, session_id="langsmith-check", client_id="check",
                                 source="check") as trace:
        with observability.observe("rag.retrieve", "retriever", input="تست بازیابی") as obs:
            time.sleep(0.05)
            observability.update(obs, output="[چند بخش نمونه از پایگاه دانش]")
        if args.llm:
            from openai import OpenAI

            reply = OpenAI().chat.completions.create(
                model=(os.getenv("MODEL") or "gpt-4o-mini").removeprefix("openai/"),
                messages=[{"role": "user", "content": "در سه کلمه سلام کن"}],
                max_tokens=20,
            )
            answer = reply.choices[0].message.content or ""
        else:
            answer = "پاسخ آزمایشی (بدون فراخوانی مدل)"
        trace.finish(answer, "check", "technical", None)
    observability.flush()
    print(f"✓ test trace sent: {trace.trace_id}")
    print(f"  In LangSmith: Tracing Projects → '{status['project']}' → run 'support-chat' (tag 'check').")
    return 0


if __name__ == "__main__":
    sys.exit(main())
