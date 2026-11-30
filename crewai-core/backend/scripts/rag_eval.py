"""Retrieval evaluation on the Persian golden set (docs/rag-design.md, section 12-2).

    python scripts/rag_eval.py                 # all configurations
    python scripts/rag_eval.py --only default  # just hybrid + expansion + rerank

Reports Recall@1, Recall@5, MRR@10, nDCG@5 and latency for:
    keyword | semantic | semantic+exp | hybrid | hybrid+rerank | hybrid+exp+rerank (default)
per query category, plus the rerank-score distribution used to calibrate
RAG_MIN_SCORE. Writes eval/last_report.json. Ranking metrics are computed
without a score threshold; the threshold is evaluated separately.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
os.chdir(BACKEND_DIR)
sys.path.insert(0, str(BACKEND_DIR))
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")
os.environ.setdefault("CREWAI_STORAGE_DIR", str(BACKEND_DIR / ".crewai"))

import support_system.rag.service as service_module  # noqa: E402
from support_system.rag.persian import normalize_display  # noqa: E402
from support_system.rag.service import RagService, get_rag_service  # noqa: E402

GOLDEN = BACKEND_DIR / "eval" / "rag_golden_fa.jsonl"
REPORT = BACKEND_DIR / "eval" / "last_report.json"

CONFIGS = {
    "keyword": dict(mode="keyword", rerank=False, expand=False),
    "semantic": dict(mode="semantic", rerank=False, expand=False),
    "semantic+exp": dict(mode="semantic", rerank=False, expand=True),
    "hybrid": dict(mode="hybrid", rerank=False, expand=False),
    "hybrid+rerank": dict(mode="hybrid", rerank=True, expand=False),
    "default": dict(mode="hybrid", rerank=True, expand=True),
}

# Expansion is an LLM call: do it once per query for every configuration.
_expansion_cache: dict[str, object] = {}
_original_expand = service_module.expand_query


def _cached_expand(model, query, timeout):
    if query not in _expansion_cache:
        _expansion_cache[query] = _original_expand(model, query, timeout)
    return _expansion_cache[query]


service_module.expand_query = _cached_expand


def is_relevant(result, relevant) -> bool:
    section = normalize_display(result.section)
    return any(r["doc"] == result.doc_id and normalize_display(r["section"]) in section for r in relevant)


def metrics(flags: list[bool], n_relevant: int) -> dict[str, float]:
    first = next((i for i, f in enumerate(flags[:10], start=1) if f), None)
    dcg = sum(1 / math.log2(i + 1) for i, f in enumerate(flags[:5], start=1) if f)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(n_relevant, 5) + 1))
    return {
        "R@1": float(any(flags[:1])),
        "R@5": float(any(flags[:5])),
        "MRR@10": 1 / first if first else 0.0,
        "nDCG@5": dcg / ideal if ideal else 0.0,
    }


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=list(CONFIGS))
    args = parser.parse_args()

    base = get_rag_service()
    base.ingest()
    # No threshold while ranking, so every configuration returns 10 results.
    svc = RagService(
        replace(base.settings, min_score=0.0, semantic_min_score=-1.0),
        store=base.store, embedder=base.embedder, reranker=base.reranker,
    )
    svc.ready = True
    golden = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    configs = {args.only: CONFIGS[args.only]} if args.only else CONFIGS

    report: dict[str, dict] = {}
    rerank_scores = {"relevant_top": [], "irrelevant_top": [], "nonrelevant": []}
    for name, cfg in configs.items():
        per_cat: dict[str, list[dict]] = defaultdict(list)
        latencies: list[float] = []
        failures: list[str] = []
        for item in golden:
            response = svc.search(item["q"], domains=item.get("domains"), top_k=10, caller="eval", **cfg)
            latencies.append(response.diagnostics["timings"]["total_ms"])
            flags = [is_relevant(r, item["relevant"]) for r in response.results]
            if item["relevant"]:
                m = metrics(flags, len(item["relevant"]))
                per_cat[item["category"]].append(m)
                if not m["R@5"]:
                    failures.append(item["q"])
            if name == "default":
                scores = [r.rerank_score for r in response.results if r.rerank_score is not None]
                if not item["relevant"]:
                    rerank_scores["irrelevant_top"].append(max(scores, default=0.0))
                else:
                    rel = [r.rerank_score for r, f in zip(response.results, flags) if f and r.rerank_score is not None]
                    if rel:
                        rerank_scores["relevant_top"].append(max(rel))
                    rerank_scores["nonrelevant"] += [
                        r.rerank_score for r, f in zip(response.results, flags) if not f and r.rerank_score is not None
                    ]
        all_m = [m for ms in per_cat.values() for m in ms]
        summary = {k: round(statistics.mean(m[k] for m in all_m), 3) for k in ("R@1", "R@5", "MRR@10", "nDCG@5")}
        summary["p50_ms"] = round(percentile(latencies, 0.5))
        summary["p95_ms"] = round(percentile(latencies, 0.95))
        report[name] = {
            "overall": summary,
            "by_category": {
                c: {k: round(statistics.mean(m[k] for m in ms), 3) for k in ("R@5", "MRR@10")} | {"n": len(ms)}
                for c, ms in sorted(per_cat.items())
            },
            "misses_at_5": failures,
        }
        print(f"{name:18} " + "  ".join(f"{k}={v}" for k, v in summary.items()), flush=True)

    # ---- tables -----------------------------------------------------------------
    print("\nRecall@5 / MRR@10 by category:")
    cats = sorted({c for r in report.values() for c in r["by_category"]})
    print(f"{'config':18}" + "".join(f"{c:>20}" for c in cats))
    for name, r in report.items():
        row = "".join(
            f"{r['by_category'][c]['R@5']:>9.2f} / {r['by_category'][c]['MRR@10']:<8.2f}" if c in r["by_category"] else f"{'-':>20}"
            for c in cats
        )
        print(f"{name:18}{row}")
    for name, r in report.items():
        if r["misses_at_5"]:
            print(f"\n{name} misses @5: {r['misses_at_5']}")

    if rerank_scores["relevant_top"]:
        print("\nRerank scores (default config), for RAG_MIN_SCORE calibration:")
        for k, v in rerank_scores.items():
            if v:
                print(f"  {k:15} n={len(v):3}  min={min(v):.3f}  p10={percentile(v, 0.1):.3f}  "
                      f"median={percentile(v, 0.5):.3f}  max={max(v):.3f}")
        threshold = base.settings.min_score
        kept = sum(s >= threshold for s in rerank_scores["relevant_top"]) / len(rerank_scores["relevant_top"])
        dropped = sum(s < threshold for s in rerank_scores["irrelevant_top"]) / max(1, len(rerank_scores["irrelevant_top"]))
        print(f"  with RAG_MIN_SCORE={threshold}: relevant queries keeping a relevant passage={kept:.0%}, "
              f"irrelevant queries with no result={dropped:.0%}")
        report["_rerank_scores"] = {k: sorted(v) for k, v in rerank_scores.items()}

    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nreport: {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
