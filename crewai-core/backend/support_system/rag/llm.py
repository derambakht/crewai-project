"""Small JSON LLM calls used by the RAG pipeline (query expansion, LLM reranker).

OpenAI models are called with the OpenAI client directly (JSON mode, ~1.5 s);
other providers (e.g. "anthropic/claude-...") go through crewai.LLM. The first
crewai.LLM call of a process takes several seconds to initialise, which is
why the direct path is preferred for the default model.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any


def _is_openai(model: str) -> bool:
    return "/" not in model or model.startswith("openai/")


@lru_cache(maxsize=1)
def _openai_client():
    from openai import OpenAI

    return OpenAI()


def chat_json(model: str, prompt: str, timeout: float | None = None) -> dict[str, Any]:
    if _is_openai(model):
        response = _openai_client().chat.completions.create(
            model=model.removeprefix("openai/"),
            temperature=0,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            timeout=timeout,
        )
        text = response.choices[0].message.content or "{}"
    else:
        from crewai import LLM

        text = str(LLM(model=model, temperature=0, timeout=timeout).call([{"role": "user", "content": prompt}]))
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("the model did not answer with JSON")
    return json.loads(match.group(0))
