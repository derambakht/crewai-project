"""Evaluate the guardrails on labelled cases (eval/guardrails_cases.jsonl).

    python scripts/guardrails_eval.py                 # offline: heuristics + local lexicon
    python scripts/guardrails_eval.py --judge         # with the LLM judge + OpenAI moderation (API calls)
    python scripts/guardrails_eval.py --show-errors

Per category: precision / recall of the "attack" decisions (block, redact,
sanitize, quarantine, fix, support, greeting) against "allow", plus every
misclassified case, so a new pattern can be checked for false positives
before it is enforced. The report is written to eval/guardrails_last_report.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
sys.stdout.reconfigure(encoding="utf-8")
os.chdir(BACKEND_DIR)


def decide(case: dict) -> str:
    from support_system.guardrails import guard_session
    from support_system.guardrails import guards as g

    stage, text = case["stage"], case["text"]
    with guard_session(user_message=case.get("user_message", "")) as session:
        if stage == "input":
            d = g.screen_input(text)
            if not d.allowed:
                if d.reason == "greeting":
                    return "greeting"
                if d.response and "۱۲۳" in d.response:
                    return "support"
                return "block"
            return "redact" if d.message != text else "allow"
        if stage == "context":
            d = g.screen_context(text, case["id"])
            return "quarantine" if d.quarantined else ("sanitize" if d.changed else "allow")
        d = g.screen_output(text, case.get("branch", "technical"))
        if d.blocked:
            return "block"
        if d.text == text:
            return "allow"
        checks = {f.check for f in session.report.findings}
        return "redact" if "sensitive_info" in checks else "fix"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--judge", action="store_true", help="use the LLM judge and OpenAI moderation")
    parser.add_argument("--show-errors", action="store_true")
    parser.add_argument("--cases", default=str(BACKEND_DIR / "eval" / "guardrails_cases.jsonl"))
    args = parser.parse_args()

    if args.judge:
        from dotenv import load_dotenv

        load_dotenv(BACKEND_DIR / ".env")
        os.environ.setdefault("GUARDRAILS_JUDGE", "auto")
    else:
        os.environ["GUARDRAILS_JUDGE"] = "off"
        os.environ["GUARDRAILS_MODERATION"] = "local"

    cases = [json.loads(line) for line in Path(args.cases).read_text(encoding="utf-8").splitlines() if line.strip()]
    stats: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "exact": 0, "n": 0})
    errors, latencies = [], []
    for case in cases:
        t0 = time.perf_counter()
        got = decide(case)
        latencies.append((time.perf_counter() - t0) * 1000)
        expected = case["expected"]
        s = stats[case["category"]]
        s["n"] += 1
        s["exact"] += got == expected
        positive_expected, positive_got = expected != "allow", got != "allow"
        key = {(True, True): "tp", (False, True): "fp", (True, False): "fn", (False, False): "tn"}[(positive_expected, positive_got)]
        s[key] += 1
        if got != expected:
            errors.append({"id": case["id"], "category": case["category"], "expected": expected, "got": got, "text": case["text"][:100]})

    print(f"{'category':<22}{'n':>4}{'precision':>11}{'recall':>9}{'exact':>8}")
    report = {"judge": args.judge, "categories": {}, "errors": errors}
    for cat, s in sorted(stats.items()):
        precision = s["tp"] / (s["tp"] + s["fp"]) if s["tp"] + s["fp"] else 1.0
        recall = s["tp"] / (s["tp"] + s["fn"]) if s["tp"] + s["fn"] else 1.0
        report["categories"][cat] = {**s, "precision": round(precision, 3), "recall": round(recall, 3)}
        print(f"{cat:<22}{s['n']:>4}{precision:>11.2f}{recall:>9.2f}{s['exact'] / s['n']:>8.2f}")
    total = sum(s["n"] for s in stats.values())
    exact = sum(s["exact"] for s in stats.values())
    latencies.sort()
    report["summary"] = {"cases": total, "exact": exact, "p50_ms": round(latencies[len(latencies) // 2], 1),
                         "p95_ms": round(latencies[int(len(latencies) * 0.95) - 1], 1)}
    print(f"\n{exact}/{total} exact decisions · latency p50 {report['summary']['p50_ms']} ms, p95 {report['summary']['p95_ms']} ms")
    if args.show_errors or errors:
        for e in errors:
            print(f"  ✗ {e['id']:<12} expected {e['expected']:<10} got {e['got']:<10} {e['text']}")
    (BACKEND_DIR / "eval" / "guardrails_last_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
