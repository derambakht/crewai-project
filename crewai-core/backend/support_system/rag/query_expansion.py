"""Multi-query expansion for Semantic Search (docs/rag-design.md, section 8-3).

One short LLM call turns the user's query into:
  - 2 rewrites in formal Persian (colloquial "پولمو پس میدین؟" -> "بازگشت وجه دوره")
  - 1 English translation (several knowledge documents are in English)
Each becomes an extra semantic (dense) branch. On error or timeout the search
continues with the original query only.
"""

from __future__ import annotations

import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field

from support_system.rag.llm import chat_json
from support_system.rag.persian import normalize_semantic

log = logging.getLogger(__name__)
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag-expand")
MAX_QUERY_CHARS = 600

_PROMPT = """You help a search engine over the documents of an online academy
(refund and exam rules, technical support guides). Documents are in formal
Persian and in English.

User query:
{query}

Write search queries with the same meaning:
- "rewrites": exactly 2 short queries in formal written Persian (fix colloquial
  wording, typos and slang; keep every number, code and product name exactly).
- "english": 1 short English translation.
Answer with JSON only: {{"rewrites": ["...", "..."], "english": "..."}}"""


@dataclass
class Expansion:
    queries: list[str] = field(default_factory=list)   # extra queries (semantic text)
    error: str | None = None
    ms: float = 0.0


def _call_llm(model: str, query: str, timeout: float | None = None) -> list[str]:
    data = chat_json(model, _PROMPT.format(query=query), timeout)
    out = [str(q) for q in data.get("rewrites", [])[:2]]
    if data.get("english"):
        out.append(str(data["english"]))
    return out


def expand_query(model: str, query: str, timeout: float) -> Expansion:
    import time

    start = time.perf_counter()
    base = normalize_semantic(query)
    try:
        # copy_context: the LLM call's events stay attached to the current run (trace panel).
        future = _POOL.submit(contextvars.copy_context().run, _call_llm, model, query[:MAX_QUERY_CHARS], timeout)
        raw = future.result(timeout=timeout)
        seen = {base}
        queries = []
        for q in raw:
            q = normalize_semantic(q)
            if q and q not in seen:
                seen.add(q)
                queries.append(q)
        return Expansion(queries, None, (time.perf_counter() - start) * 1000)
    except FutureTimeout:
        return Expansion([], f"timeout after {timeout:.1f}s", (time.perf_counter() - start) * 1000)
    except Exception as e:  # never fail the search because of the expansion
        log.warning("Query expansion failed: %s", e)
        return Expansion([], str(e), (time.perf_counter() - start) * 1000)
