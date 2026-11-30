"""A scripted OpenAI-compatible server for end-to-end tests of the guardrails without a real model.

Endpoints: /v1/chat/completions, /v1/moderations, /v1/embeddings. Every request is logged
to requests.jsonl so the exact shapes CrewAI sends can be inspected. Replies are chosen by
`script.reply(body)` (scenario logic lives in scenario.py, reloaded on every request).
"""
import hashlib
import importlib
import json
import math
import sys
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
LOG = Path(__import__("os").environ.get("FAKE_OPENAI_LOG", HERE / "requests.jsonl"))
app = FastAPI()


def _log(kind, body, reply):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), "kind": kind, "body": body, "reply": reply}, ensure_ascii=False) + "\n")


@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    import scenario

    importlib.reload(scenario)
    message = scenario.reply(body)
    reply = {
        "id": "chatcmpl-fake", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "fake"),
        "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    }
    _log("chat", body, message)
    return reply


@app.post("/v1/moderations")
async def moderations(request: Request):
    body = await request.json()
    import scenario

    importlib.reload(scenario)
    scores = scenario.moderation(body.get("input", ""))
    cats = ["harassment", "harassment/threatening", "hate", "hate/threatening", "illicit", "illicit/violent",
            "self-harm", "self-harm/intent", "self-harm/instructions", "sexual", "sexual/minors", "violence", "violence/graphic"]
    result = {"flagged": any(v >= 0.5 for v in scores.values()),
              "categories": {c: scores.get(c, 0) >= 0.5 for c in cats},
              "category_scores": {c: scores.get(c, 0.0) for c in cats},
              "category_applied_input_types": {c: ["text"] for c in cats}}
    _log("moderation", body, result)
    return {"id": "modr-fake", "model": "omni-moderation-latest", "results": [result]}


@app.post("/v1/embeddings")
async def embeddings(request: Request):
    body = await request.json()
    inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
    dim = body.get("dimensions") or 1536
    data = []
    for i, text in enumerate(inputs):
        v = [0.0] * dim
        for w in str(text).split():
            h = int(hashlib.md5(w.encode()).hexdigest(), 16)
            v[h % dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        data.append({"object": "embedding", "index": i, "embedding": [x / n for x in v]})
    return {"object": "list", "data": data, "model": body.get("model"), "usage": {"prompt_tokens": 10, "total_tokens": 10}}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765, log_level="warning")
