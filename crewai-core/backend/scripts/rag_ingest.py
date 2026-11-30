"""Index the knowledge base and try searches from the command line.

    python scripts/rag_ingest.py                     # index new/changed documents
    python scripts/rag_ingest.py --force             # re-index everything
    python scripts/rag_ingest.py --status            # backend, documents, chunks
    python scripts/rag_ingest.py --search "پولمو پس میدین؟" [--mode semantic] [--domain policy]
                                 [--no-rerank] [--no-expand] [--top-k 5]
    python scripts/rag_ingest.py --reset             # delete the collection

In development the vector store is a local folder that only one process can
open: stop the API server first, or use POST /api/rag/ingest while it runs.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
os.chdir(BACKEND_DIR)
sys.path.insert(0, str(BACKEND_DIR))
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")
os.environ.setdefault("CREWAI_STORAGE_DIR", str(BACKEND_DIR / ".crewai"))

from support_system.rag.config import RagConfigError  # noqa: E402
from support_system.rag.service import get_rag_service  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="re-index every document")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--reset", action="store_true", help="delete the collection")
    parser.add_argument("--search")
    parser.add_argument("--mode", choices=["hybrid", "semantic", "keyword"])
    parser.add_argument("--domain", action="append", help="limit to a domain (repeatable)")
    parser.add_argument("--top-k", type=int)
    parser.add_argument("--no-rerank", action="store_true")
    parser.add_argument("--no-expand", action="store_true")
    parser.add_argument("--json", action="store_true", help="print raw JSON")
    args = parser.parse_args()

    try:
        service = get_rag_service()
    except RagConfigError as e:
        print(f"error: {e}")
        return 2

    if args.reset:
        service.store.drop_collection()
        print(f"deleted collection {service.settings.collection}")
        return 0

    if args.status:
        print(json.dumps({**service.status(), "documents": service.documents()}, ensure_ascii=False, indent=2))
        return 0

    if args.search:
        response = service.search(
            args.search,
            domains=args.domain,
            mode=args.mode,
            top_k=args.top_k,
            rerank=not args.no_rerank,
            expand=False if args.no_expand else None,
            caller="cli",
        )
        if args.json:
            print(json.dumps(response.to_dict(), ensure_ascii=False, indent=2))
            return 0
        d = response.diagnostics
        print(f"mode={response.mode}  backend={d['backend']}  reranker={d.get('reranker')}  timings={d['timings']}")
        print(f"normalized: {d['normalized_query']}")
        print(f"keyword terms: {d['keyword_terms']}")
        if d.get("expansions"):
            print("expansions:", *d["expansions"], sep="\n  - ")
        if d.get("rerank_error"):
            print("rerank error:", d["rerank_error"])
        for i, r in enumerate(response.results, start=1):
            print(
                f"\n[{i}] score={r.score:.3f} rerank={r.rerank_score} semantic#{r.semantic_rank} "
                f"keyword#{r.keyword_rank} fused#{r.fused_rank}\n    {r.citation}\n    {r.text[:300]}"
            )
        if not response.results:
            print("\n(no passage passed the threshold)")
        return 0

    report = service.ingest(force=args.force)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
