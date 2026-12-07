"""Check the Langfuse connection and send a test trace (docs/langfuse.md).

    python scripts/langfuse_check.py            # keys + server + one test trace (no LLM call)
    python scripts/langfuse_check.py --llm      # ... plus one small OpenAI call (a "generation" with tokens)

Reads backend/.env. Exit code 0 = the trace was accepted, 1 = configuration or connection problem.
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
    parser = argparse.ArgumentParser(description="Langfuse connection check")
    parser.add_argument("--llm", action="store_true", help="also make one small OpenAI call (costs a few tokens)")
    args = parser.parse_args()

    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        print("✗ LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are not set in backend/.env")
        return 1
    status = observability.status(check_auth=True)
    print(f"  server      : {status['base_url']}")
    print(f"  environment : {status['environment']}")
    print(f"  PII masking : {'on' if status['mask_pii'] else 'OFF'}")
    if not status["ready"]:
        print(f"✗ setup failed: {status['error']}")
        return 1
    if not status.get("auth_ok") and "ConnectError" in str(status.get("error")):
        print(f"✗ no Langfuse server at {status['base_url']} - is it running?")
        if "localhost" in (status["base_url"] or "") or "127.0.0.1" in (status["base_url"] or ""):
            print("  start it:  docker compose -f docker/langfuse/docker-compose.yml up -d   (from the repository root)")
        return 1
    if not status.get("auth_ok"):
        print(f"✗ authentication failed - check the keys and LANGFUSE_BASE_URL ({status.get('error') or 'rejected'})")
        return 1
    print("✓ keys accepted")

    run_id = "check-" + uuid.uuid4().hex[:8]
    message = "تست اتصال Langfuse - شماره موبایل 09121234567 باید ماسک شود"
    with observability.trace_run(message, run_id=run_id, session_id="langfuse-check", client_id="check",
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
    if trace.url:
        print(f"  open it     : {trace.url}")
    print("  In Langfuse: Tracing → Traces → name 'support-chat', tag 'check' (session 'langfuse-check').")
    return 0


if __name__ == "__main__":
    sys.exit(main())
