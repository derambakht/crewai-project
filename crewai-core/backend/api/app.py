"""HTTP API for the React frontend.

    GET    /api/health                         status + model + finance MCP location
    GET    /api/samples                        built-in sample messages
    GET    /api/flow/graph                     SupportFlow nodes/edges (schematic view)

    GET    /api/conversations                  list
    POST   /api/conversations                  create
    GET    /api/conversations/{id}             conversation with messages
    PATCH  /api/conversations/{id}             rename / set student ID
    DELETE /api/conversations/{id}

    POST   /api/chat                           send a message -> starts a run
    GET    /api/runs/{id}                      run summary + all events
    GET    /api/runs/{id}/stream               live events (Server-Sent Events)
    POST   /api/runs/{id}/input                answer a human-input request

    GET    /api/mcp/servers                    MCP servers (built-in finance & HR + custom)
    POST   /api/mcp/servers                    add a server
    DELETE /api/mcp/servers/{id}
    GET    /api/mcp/servers/{id}/tools         connect and list tools
    POST   /api/mcp/servers/{id}/call          call a tool

    GET    /api/rag/status                     knowledge base: backend, models, readiness
    GET    /api/rag/documents                  indexed documents
    POST   /api/rag/search                     search (hybrid / semantic / keyword) with diagnostics
    POST   /api/rag/ingest                     re-index (localhost or X-RAG-Admin-Token)
    GET    /api/rag/uploads/config             allowed types, size limit, OCR engines
    POST   /api/rag/documents                  upload (multipart: file, domains, title, ocr) -> job
    GET    /api/rag/jobs[/{id}]                upload jobs: extracting / ocr page x of y / indexing / done
    GET    /api/rag/preview?doc_id=            extracted text per page + extraction report
    POST   /api/rag/reprocess                  extract again (e.g. with another OCR engine)
    DELETE /api/rag/documents?doc_id=          delete an uploaded document
    POST   /api/rag/documents/url              add a web page (SSRF-safe fetch, hidden text removed)

    GET    /api/guardrails                     guardrail settings, limits, public signing key
    GET    /api/guardrails/audit/verify        verify the signed audit log (localhost / admin token)
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from api import auth
from api.flow_graph import flow_graph
from api.mcp_registry import MCPError, MCPRegistry, stdio_allowed
from api.runs import TERMINAL, RunManager
from api.store import ConversationStore, load_run
from support_system import guardrails, observability
from support_system.crews.finance_crew.mcp_config import describe_finance_mcp
from support_system.crews.hr_crew.mcp_config import describe_hr_mcp
from support_system.mcp_hub import HUB_NAME, hub_url
from support_system.rag.config import RagConfigError
from support_system.rag.service import get_rag_service, rag_enabled
from support_system.rag.uploads import UploadError, get_upload_manager
from support_system.samples import SAMPLE_TITLES, SAMPLES

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

app = FastAPI(title="CrewAI Support System API", version="1.0.0")
# send buffered Langfuse traces before the server stops (no-op without Langfuse)
app.router.on_shutdown.append(observability.shutdown)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip()
        for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
        if o.strip()
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

conversations = ConversationStore()
runs = RunManager(conversations)
mcp_registry = MCPRegistry()
_graph_cache: dict[str, Any] = {}

# Building the graph instantiates SupportFlow (a few seconds the first time):
# warm it up in the background so the first page load is fast.
threading.Thread(target=lambda: _graph_cache.update(flow_graph()), daemon=True).start()


# ---------------------------------------------------------------- schemas
class ConversationCreate(BaseModel):
    title: str = "گفتگوی جدید"
    student_id: str = ""


class ConversationPatch(BaseModel):
    title: str | None = None
    student_id: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None
    student_id: str = ""


class InputAnswer(BaseModel):
    request_id: str = Field(max_length=64)
    student_id: str | None = Field(default=None, max_length=32)
    decision: Literal["approve", "reject", "investigate"] | None = None
    reviewer: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)


class MCPServerCreate(BaseModel):
    name: str
    transport: Literal["http", "sse", "stdio"] = "http"
    description: str = ""
    url: str | None = None
    headers: dict[str, str] | None = None
    command: str | None = None
    args: list[str] | None = None
    env: dict[str, str] | None = None


class MCPCall(BaseModel):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    student_id: str = ""
    conversation_id: str | None = None


# ---------------------------------------------------------------- general
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "model": os.getenv("MODEL", "gpt-4o-mini"),
        "openai_key": bool(os.getenv("OPENAI_API_KEY")),
        "finance_mcp": describe_finance_mcp(),
        "hr_mcp": describe_hr_mcp(),
        "mcp_hub": {"name": HUB_NAME, "url": hub_url()} if hub_url() else None,
        "mcp_allow_stdio": stdio_allowed(),
        "rag": _rag_health(),
        "guardrails": guardrails_summary(),
        "langfuse": observability.status(),
        "langsmith": observability.langsmith_status(),
        "auth": {"enabled": auth.enabled()},
    }


def guardrails_summary() -> dict[str, Any]:
    from support_system.guardrails.guards import settings_snapshot

    return settings_snapshot()


def _rag_health() -> dict[str, Any] | None:
    if not rag_enabled():
        return None
    try:
        service = get_rag_service()
        return {"backend": service.store.backend, "ready": service.ready, "error": _rag_startup_error}
    except RagConfigError as exc:
        return {"backend": None, "ready": False, "error": str(exc)}


@app.get("/api/samples")
def samples() -> list[dict[str, str]]:
    return [{"key": k, "title": SAMPLE_TITLES.get(k, k), "message": v} for k, v in SAMPLES.items()]


@app.get("/api/flow/graph")
def graph() -> dict[str, Any]:
    if not _graph_cache:
        _graph_cache.update(flow_graph())
    return _graph_cache


# ---------------------------------------------------------------- conversations
@app.get("/api/conversations")
def list_conversations() -> list[dict[str, Any]]:
    return conversations.list()


@app.post("/api/conversations")
def create_conversation(body: ConversationCreate) -> dict[str, Any]:
    return conversations.create(body.title, body.student_id)


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: str) -> dict[str, Any]:
    conv = conversations.get(conversation_id)
    if not conv:
        raise HTTPException(404, "conversation not found")
    # Messages of runs that are still active carry their live status.
    for msg in conv["messages"]:
        run = runs.get(msg.get("run_id", "")) if msg["role"] == "assistant" else None
        if run and run.status in ("running", "waiting_input"):
            msg["status"] = run.status
    return conv


@app.patch("/api/conversations/{conversation_id}")
def patch_conversation(conversation_id: str, body: ConversationPatch) -> dict[str, Any]:
    conv = conversations.update(conversation_id, **body.model_dump(exclude_none=True))
    if not conv:
        raise HTTPException(404, "conversation not found")
    return conv


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: str) -> dict[str, bool]:
    if not conversations.delete(conversation_id):
        raise HTTPException(404, "conversation not found")
    return {"deleted": True}


# ---------------------------------------------------------------- guardrails (LLM10: limits per client)
LIMIT_MESSAGES = {
    "rate_per_minute": "تعداد پیام‌های شما در یک دقیقه از حد مجاز گذشته است. لطفاً کمی صبر کنید.",
    "rate_per_day": "سقف تعداد پیام‌های امروز شما پر شده است. لطفاً فردا دوباره تلاش کنید.",
    "daily_token_quota": "سقف مصرف روزانه شما پر شده است. لطفاً فردا دوباره تلاش کنید.",
    "concurrent_per_client": "درخواست قبلی شما هنوز در حال پردازش است. لطفاً تا پایان آن صبر کنید.",
    "server_busy": "سرور در حال حاضر مشغول است. لطفاً چند ثانیه دیگر دوباره تلاش کنید.",
}


def client_id(request: Request) -> str:
    """Who the limits apply to: the client's IP (behind a trusted proxy: X-Forwarded-For)."""
    if os.getenv("GUARDRAILS_TRUST_PROXY", "false").strip().lower() in ("1", "true", "yes"):
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


# Public deployment: landing page + login form + session cookie (off without APP_AUTH_PASSWORD_HASH)
auth.install(app, client_id)


def _too_many(decision) -> HTTPException:  # noqa: ANN001
    return HTTPException(
        429,
        detail={"reason": decision.reason, "retry_after": decision.retry_after, "limit": decision.limit,
                "message": LIMIT_MESSAGES.get(decision.reason, "تعداد درخواست‌ها بیش از حد مجاز است.")},
        headers={"Retry-After": str(max(1, decision.retry_after))},
    )


_search_rate = guardrails.RateLimiter(
    guardrails.get_settings().rate_per_minute * 3, guardrails.get_settings().rate_per_day * 3
)


@app.get("/api/guardrails")
def guardrails_status(request: Request) -> dict[str, Any]:
    info = guardrails.status()
    cid = client_id(request)
    info["you"] = {"client": cid, "active_runs": runs.concurrency.active().get(cid, 0),
                   "tokens_today": runs.quota.used(cid)}
    return info


@app.get("/api/guardrails/audit/verify")
def guardrails_audit_verify(request: Request) -> dict[str, Any]:
    token = os.getenv("RAG_ADMIN_TOKEN", "").strip()
    local = request.client is not None and request.client.host in ("127.0.0.1", "::1", "localhost")
    if not (local or (token and request.headers.get("x-rag-admin-token") == token)):
        raise HTTPException(403, "allowed from localhost or with X-RAG-Admin-Token")
    from support_system.guardrails.agency.audit import verify_audit_log

    return verify_audit_log()


# ---------------------------------------------------------------- chat & runs
@app.post("/api/chat")
def chat(body: ChatRequest, request: Request) -> dict[str, Any]:
    cid = client_id(request)
    admitted = runs.admit(cid)  # rate limit, daily token quota, concurrency slot
    if not admitted.allowed:
        raise _too_many(admitted)
    try:
        conversation_id = body.conversation_id
        if not conversation_id or not conversations.get(conversation_id):
            conversation_id = conversations.create(student_id=body.student_id)["id"]
        if body.student_id:
            conversations.update(conversation_id, student_id=body.student_id)
        run = runs.start(conversation_id, body.message.strip(), body.student_id, client_id=cid)
    except Exception:
        runs.concurrency.release(cid)
        raise
    return {"run": run.summary(), "conversation": conversations.get(conversation_id)}


def _run_data(run_id: str) -> dict[str, Any]:
    run = runs.get(run_id)
    if run:
        return {**run.summary(), "events": list(run.events)}
    saved = load_run(run_id)
    if not saved:
        raise HTTPException(404, "run not found")
    return saved


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return _run_data(run_id)


@app.get("/api/runs/{run_id}/stream")
async def stream_run(run_id: str) -> StreamingResponse:
    run = runs.get(run_id)

    async def finished_run():
        for event in _run_data(run_id)["events"]:
            yield _sse(event)
        yield "event: end\ndata: {}\n\n"

    if run is None:
        _run_data(run_id)  # 404 if unknown
        return StreamingResponse(finished_run(), media_type="text/event-stream")

    async def live():
        backlog, queue = run.subscribe()
        try:
            for event in backlog:
                yield _sse(event)
                if event["type"] in TERMINAL:
                    yield "event: end\ndata: {}\n\n"
                    return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield _sse(event)
                if event["type"] in TERMINAL:
                    yield "event: end\ndata: {}\n\n"
                    return
        finally:
            run.unsubscribe(queue)

    return StreamingResponse(
        live(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


@app.post("/api/runs/{run_id}/input")
def answer_input(run_id: str, body: InputAnswer) -> dict[str, bool]:
    run = runs.get(run_id)
    if not run or not run.pending_input:
        raise HTTPException(409, "this run is not waiting for input")
    kind = run.pending_input["kind"]
    if kind == "human_review" and not body.decision:
        raise HTTPException(422, "decision is required")
    if not run.answer(body.model_dump()):
        raise HTTPException(409, "the input request has expired")
    return {"accepted": True}


# ---------------------------------------------------------------- MCP
def _public(server: dict[str, Any]) -> dict[str, Any]:
    """Never send secrets (headers / env values) to the browser."""
    out = {k: v for k, v in server.items() if k not in ("headers", "env")}
    out["headers"] = sorted((server.get("headers") or {}).keys())
    out["env"] = sorted((server.get("env") or {}).keys())
    return out


@app.get("/api/mcp/servers")
def mcp_servers() -> dict[str, Any]:
    return {"servers": [_public(s) for s in mcp_registry.servers()], "allow_stdio": stdio_allowed()}


@app.post("/api/mcp/servers")
def mcp_add_server(body: MCPServerCreate) -> dict[str, Any]:
    try:
        return _public(mcp_registry.add(body.model_dump()))
    except MCPError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/mcp/servers/{server_id}")
def mcp_remove_server(server_id: str) -> dict[str, bool]:
    try:
        if not mcp_registry.remove(server_id):
            raise HTTPException(404, "server not found")
    except MCPError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"deleted": True}


@app.get("/api/mcp/servers/{server_id}/tools")
def mcp_tools(server_id: str) -> dict[str, Any]:
    try:
        return mcp_registry.list_tools(server_id)
    except KeyError as exc:
        raise HTTPException(404, "server not found") from exc
    except MCPError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.post("/api/mcp/servers/{server_id}/call")
def mcp_call(server_id: str, body: MCPCall) -> dict[str, Any]:
    try:
        result = mcp_registry.call_tool(server_id, body.tool, body.arguments, body.student_id)
    except KeyError as exc:
        raise HTTPException(404, "server not found") from exc
    except MCPError as exc:
        raise HTTPException(400 if "required" in str(exc) or "not allowed" in str(exc) else 502, str(exc)) from exc

    # Called from the chat: keep the call in the conversation history.
    if body.conversation_id and conversations.get(body.conversation_id):
        server = mcp_registry.get(server_id)
        conversations.add_message(
            body.conversation_id,
            "tool",
            "",
            tool_call={
                "server": server["name"],
                "server_id": server_id,
                "hub": server.get("hub"),
                "service": server.get("service"),
                "tool": body.tool,
                "tool_title": result.get("title"),
                "arguments": result["arguments"],
                "is_error": result["is_error"],
                "content": result["content"],
                "notes": result["notes"],
            },
        )
    return result


# ---------------------------------------------------------------- RAG (knowledge base)
class RagSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    mode: Literal["hybrid", "semantic", "keyword"] | None = None
    domains: list[str] | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    rerank: bool = True
    expand: bool | None = None


class RagIngestRequest(BaseModel):
    force: bool = False


def _rag():
    if not rag_enabled():
        raise HTTPException(503, "RAG is disabled (RAG_ENABLED=false)")
    try:
        return get_rag_service()
    except RagConfigError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/api/rag/status")
def rag_status() -> dict[str, Any]:
    if not rag_enabled():
        return {"enabled": False}
    try:
        return {"enabled": True, **get_rag_service().status(), "startup_error": _rag_startup_error}
    except RagConfigError as exc:
        return {"enabled": True, "ready": False, "error": str(exc)}


@app.get("/api/rag/documents")
def rag_documents() -> list[dict[str, Any]]:
    return _rag().documents()


@app.post("/api/rag/search")
def rag_search(body: RagSearchRequest, request: Request) -> dict[str, Any]:
    if guardrails.get_settings().enabled:
        limited = _search_rate.hit(client_id(request))
        if not limited.allowed:
            raise _too_many(limited)
    try:
        response = _rag().search(
            body.query, domains=body.domains or None, mode=body.mode, top_k=body.top_k,
            rerank=body.rerank, expand=body.expand, caller="api",
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return response.to_dict()


def _require_admin(request: Request, service) -> None:
    token = service.settings.admin_token
    local = request.client is not None and request.client.host in ("127.0.0.1", "::1", "localhost")
    if not (local or (token and request.headers.get("x-rag-admin-token") == token)):
        raise HTTPException(403, "changing the knowledge base is allowed from localhost or with X-RAG-Admin-Token")


@app.post("/api/rag/ingest")
def rag_ingest(body: RagIngestRequest, request: Request) -> dict[str, Any]:
    service = _rag()
    _require_admin(request, service)
    return service.ingest(force=body.force)


# ---- uploads (docs/rag-upload-design.md) ----
def _uploads():
    _rag()
    return get_upload_manager()


@app.get("/api/rag/uploads/config")
def rag_upload_config() -> dict[str, Any]:
    return _uploads().config()


@app.post("/api/rag/documents")
async def rag_upload(
    request: Request,
    file: UploadFile = File(...),
    domains: str = Form(...),
    title: str = Form(""),
    ocr: str = Form("auto"),
) -> dict[str, Any]:
    manager = _uploads()
    _require_admin(request, manager.service)
    data = await file.read(manager.max_bytes + 1)
    try:
        job = await asyncio.to_thread(
            manager.submit, file.filename or "document", data, domains.split(","), title or None, ocr
        )
    except UploadError as exc:
        raise HTTPException(413 if "حجم" in str(exc) else 400, str(exc)) from exc
    return job.to_dict()


class RagUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    domains: list[str] = Field(min_length=1, max_length=8)
    title: str = Field(default="", max_length=200)


@app.post("/api/rag/documents/url")
async def rag_upload_url(body: RagUrlRequest, request: Request) -> dict[str, Any]:
    """Add a web page to the knowledge base (indirect-injection and SSRF guarded)."""
    manager = _uploads()
    _require_admin(request, manager.service)
    try:
        job = await asyncio.to_thread(manager.submit_url, body.url.strip(), body.domains, body.title or None)
    except UploadError as exc:
        raise HTTPException(400, str(exc)) from exc
    return job.to_dict()


@app.get("/api/rag/jobs")
def rag_jobs() -> list[dict[str, Any]]:
    return [j.to_dict() for j in _uploads().jobs()]


@app.get("/api/rag/jobs/{job_id}")
def rag_job(job_id: str) -> dict[str, Any]:
    job = _uploads().job(job_id)
    if not job:
        raise HTTPException(404, "job not found")
    return job.to_dict()


@app.get("/api/rag/preview")
def rag_preview(doc_id: str) -> dict[str, Any]:
    try:
        return _rag().preview(doc_id)
    except KeyError as exc:
        raise HTTPException(404, "document not found") from exc


class RagReprocessRequest(BaseModel):
    doc_id: str
    ocr: Literal["auto", "local", "cloud", "off"] | None = None


@app.post("/api/rag/reprocess")
def rag_reprocess(body: RagReprocessRequest, request: Request) -> dict[str, Any]:
    manager = _uploads()
    _require_admin(request, manager.service)
    try:
        return manager.reprocess(body.doc_id, body.ocr).to_dict()
    except KeyError as exc:
        raise HTTPException(404, "document not found") from exc
    except UploadError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/rag/documents")
def rag_delete(doc_id: str, request: Request) -> dict[str, bool]:
    manager = _uploads()
    _require_admin(request, manager.service)
    try:
        manager.delete(doc_id)
    except KeyError as exc:
        raise HTTPException(404, "document not found") from exc
    except UploadError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"deleted": True}


_rag_startup_error: str | None = None


def _start_rag() -> None:
    """Validate the RAG settings now; index and load the reranker in the background.

    Production (APP_ENV=production) must not start with a broken vector store,
    so configuration errors stop the server there. In development the API
    starts anyway and /api/rag/status shows the error.
    """
    global _rag_startup_error
    if not rag_enabled():
        return
    try:
        service = get_rag_service()
    except RagConfigError as exc:
        if os.getenv("APP_ENV", "development").strip().lower() == "production":
            raise
        _rag_startup_error = str(exc)
        print(f"[rag] disabled: {exc}")
        return

    def warm() -> None:
        global _rag_startup_error
        try:
            with observability.untraced():  # indexing / warm-up calls are not user requests
                service.warm_up()
            print(f"[rag] ready: {service.store.backend} {service.settings.collection}")
        except Exception as exc:  # noqa: BLE001
            _rag_startup_error = str(exc)
            print(f"[rag] warm-up failed: {exc}")

    threading.Thread(target=warm, name="rag-warmup", daemon=True).start()


_start_rag()


# ---------------------------------------------------------------- frontend (production build)
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        file = (FRONTEND_DIST / path).resolve()
        if path and file.is_file() and FRONTEND_DIST.resolve() in file.parents:
            return FileResponse(file)
        # index.html must not be cached, or browsers keep loading an old build
        return FileResponse(FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})
