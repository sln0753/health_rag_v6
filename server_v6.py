# health_rag_v6/server_v6.py
# FastAPI application surface for the modular v5.1 release (single port).

import json
import logging
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)

import bootstrap  # noqa: F401
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from app_core.config import reload_settings
from orchestration.session_store import session_store
from orchestrator.mode_router import classify as classify_mode
from orchestrator.planner import stream_turn
from orchestrator.tool_registry import execute, list_tool_names, list_tools
from routers import collect as collect_router
from routers import graph as graph_router
from routers import ingest as ingest_router
from routers import iterative as iterative_router
from routers import monitor as monitor_router
from routers import process as process_router
from routers import query as query_router
from routers import stats as stats_router
from routers import topics_admin as topics_admin_router
from routers import utils as utils_router
from routers import youtube as youtube_router
from services import publish_service
from services.chat_service import handle_chat
from services.status_service import build_health_payload, get_status
from version import APPLICATION_VERSION

# Settings are built after .env is loaded so values are visible to all modules.
SETTINGS = reload_settings()

AGENT_NAME = SETTINGS.application_name or "HealthRAG"
PORT = SETTINGS.application_port
VERSION = APPLICATION_VERSION

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(
    title=AGENT_NAME,
    description="Health RAG modular orchestration layer (v5.1 release)",
    version=VERSION,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(collect_router.router)
app.include_router(youtube_router.router)
app.include_router(ingest_router.router)
app.include_router(topics_admin_router.router)
app.include_router(query_router.router)
app.include_router(stats_router.router)
app.include_router(graph_router.router)
app.include_router(monitor_router.router)
app.include_router(iterative_router.router)
app.include_router(utils_router.router)
app.include_router(process_router.router)


_DASHBOARD_NEW_CANDIDATES = [
    BASE_DIR / "static" / "dashboard.html",
]
_DASHBOARD_LEGACY_CANDIDATES = [
    BASE_DIR / "static" / "dashboard_v2.html",
    BASE_DIR.parent / "dashboard_v2.html",
]


def _first_existing(paths: list[Path]) -> Path | None:
    for path in paths:
        if path.exists():
            return path
    return None


def _dashboard_html_response(path: Path) -> FileResponse:
    return FileResponse(
        str(path),
        media_type="text/html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/", include_in_schema=False)
def root_dashboard():
    """Serve the full-feature dashboard (v2 parity + v6 status fields).

    ``dashboard.html`` is the canonical UI at ``/`` and ``/dashboard.html``.
    ``/dashboard_v2.html`` serves the same file for bookmark compatibility.
    """
    path = _first_existing(_DASHBOARD_NEW_CANDIDATES) or _first_existing(
        _DASHBOARD_LEGACY_CANDIDATES
    )
    if path is None:
        return JSONResponse(
            {
                "error": "dashboard.html не найден",
                "candidates": [
                    str(p) for p in _DASHBOARD_NEW_CANDIDATES + _DASHBOARD_LEGACY_CANDIDATES
                ],
            },
            status_code=404,
        )
    return _dashboard_html_response(path)


@app.get("/dashboard.html", include_in_schema=False)
def serve_dashboard_new():
    return root_dashboard()


@app.get("/dashboard_v2.html", include_in_schema=False)
def serve_dashboard_legacy():
    path = _first_existing(_DASHBOARD_LEGACY_CANDIDATES)
    if path is None:
        return JSONResponse(
            {
                "error": "dashboard_v2.html не найден",
                "candidates": [str(p) for p in _DASHBOARD_LEGACY_CANDIDATES],
            },
            status_code=404,
        )
    return _dashboard_html_response(path)


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    topics: list[str] | None = None          # фильтр по темам
    file_context: str | None = None          # текст прикреплённого файла (клиент читает сам)


class SessionCreateRequest(BaseModel):
    client: str = "http"


class DraftCreateRequest(BaseModel):
    text: str
    title: str = ""
    topic: str = ""
    query: str = ""
    tags: list[str] = []
    citations: list[dict] = []
    provenance: dict = {}
    draft_id: str | None = None


class DraftReviewRequest(BaseModel):
    reviewer: str = ""


class DraftPublishRequest(BaseModel):
    obsidian: bool = True


@app.get("/api/health")
def health():
    payload = build_health_payload(AGENT_NAME, VERSION, PORT)
    payload["application_version"] = APPLICATION_VERSION
    if not payload["chroma"]["reachable"]:
        raise HTTPException(status_code=503, detail=payload)
    return payload


@app.get("/api/status")
def status():
    status_payload = get_status()
    return {
        "application_version": APPLICATION_VERSION,
        "v6": {
            "name": AGENT_NAME,
            "version": VERSION,
            "port": PORT,
            "tools": list_tool_names(),
        },
        "status": status_payload,
        # Legacy dashboard expects these fields at the top level
        # (see dashboard_v2.html:1434+). Mirror them for parity.
        **{
            k: v
            for k, v in status_payload.items()
            if k
            in {
                "db_chunks",
                "topics",
                "topics_docs",
                "topics_fulltext",
                "topics_abstracts",
                "topics_images",
                "topics_names",
                "topics_defined",
                "chroma_dir",
                "mode",
                "server_ok",
                "collect",
                "query",
                "youtube",
                "transcribe",
                "graph",
                "iterative",
                "telegram",
                "timestamp",
                "ts",
            }
        },
    }


@app.get("/api/tools")
def tools_discovery():
    return {"tools": list_tools()}


@app.get("/api/topics")
def topics():
    """Legacy-compatible topic catalog.

    The v4 dashboard reads topics as a dict keyed by topic key (e.g.
    ``d.yoga.name_ru``). We mirror that exact shape by reading the
    on-disk catalog directly instead of going through the tool
    registry (which returns an array form).
    """
    from adapters import status_adapter as _status_adapter
    from services import topics_admin_service

    topics_admin_service.sync_chroma_topics_to_catalog()
    catalog = _status_adapter.load_topics_catalog()
    if not catalog:
        result = execute("list_topics", {})
        if not result.ok:
            raise HTTPException(
                status_code=500,
                detail={
                    "error": result.error_code or "tool_error",
                    "message": result.text,
                },
            )
        items = result.data.get("topics") if isinstance(result.data, dict) else None
        if isinstance(items, list):
            catalog = {
                item["key"]: {
                    "name_ru": item.get("name_ru") or item.get("key"),
                    "emoji": item.get("emoji", ""),
                    "sources": item.get("sources", []),
                    "builtin": False,
                }
                for item in items
                if isinstance(item, dict) and item.get("key")
            }
    return catalog


@app.post("/api/session")
def create_session(req: SessionCreateRequest | None = None):
    client = (req.client if req else "http") or "http"
    record = session_store.create(client=client)
    return {"session_id": record.session_id, "created_at": record.created_at}


@app.get("/api/session/{session_id}/history")
def session_history(session_id: str):
    record = session_store.get(session_id)
    if not record:
        raise HTTPException(status_code=404, detail="session not found")
    return {
        "session_id": record.session_id,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "messages": record.messages,
        "agent_state": record.agent_state.to_dict(),
    }


@app.post("/api/session/{session_id}/clear")
def session_clear(session_id: str):
    if not session_store.clear(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    record = session_store.get(session_id)
    return {"status": "cleared", "session_id": session_id, "updated_at": record.updated_at}


@app.post("/api/chat")
def chat(req: ChatRequest):
    message = req.message
    if req.file_context:
        message = f"[Контекст из файла]\n{req.file_context}\n\n{message}"
    status_code, body = handle_chat(
        message,
        req.session_id,
        topics=req.topics or None,
    )
    return JSONResponse(status_code=status_code, content=body)


# ──────────────────────────────────────────────────────────────────────────────
# Draft endpoints (PR-E publish FSM)
# ──────────────────────────────────────────────────────────────────────────────


def _draft_response(result: dict) -> JSONResponse:
    """Map publish_service results to HTTP responses with stable error codes."""
    if result.get("ok"):
        return JSONResponse(status_code=200, content=result)
    reason = (result.get("reason") or "").strip()
    if reason in {"draft_not_found"}:
        status_code = 404
    elif reason in {"invalid_transition", "invalid_state_for_overwrite", "invalid_state_filter"}:
        status_code = 409
    elif reason in {"empty_text", "invalid_args"}:
        status_code = 400
    else:
        status_code = 500
    return JSONResponse(status_code=status_code, content=result)


@app.post("/api/draft")
def create_draft(req: DraftCreateRequest):
    result = publish_service.save_draft(
        text=req.text,
        title=req.title,
        topic=req.topic,
        query=req.query,
        tags=list(req.tags or []),
        citations=list(req.citations or []),
        provenance=dict(req.provenance or {}),
        draft_id=req.draft_id,
    )
    return _draft_response(result)


@app.get("/api/draft/{draft_id}")
def read_draft(draft_id: str):
    result = publish_service.get_draft(draft_id)
    return _draft_response(result)


@app.get("/api/draft")
def list_drafts(state: str | None = None):
    result = publish_service.list_drafts(state=state)
    return JSONResponse(status_code=200 if result.get("ok") else 400, content=result)


@app.post("/api/draft/{draft_id}/review")
def review_draft(draft_id: str, req: DraftReviewRequest | None = None):
    result = publish_service.mark_reviewed(
        draft_id=draft_id,
        reviewer=(req.reviewer if req else ""),
    )
    return _draft_response(result)


@app.post("/api/draft/{draft_id}/publish")
def publish_draft(draft_id: str, req: DraftPublishRequest | None = None):
    obsidian = True if req is None else bool(req.obsidian)
    result = publish_service.publish_note(draft_id=draft_id, obsidian=obsidian)
    return _draft_response(result)


@app.post("/api/draft/{draft_id}/export")
def export_draft_pdf(draft_id: str):
    result = publish_service.export_pdf(draft_id=draft_id)
    return _draft_response(result)


@app.post("/api/chat/stream")
def chat_stream(req: ChatRequest):
    """SSE stream of planner steps for a single user turn.

    Events are JSON lines prefixed with ``data:``; the stream terminates
    after the ``final`` event. The session history is NOT mutated here —
    streaming is advisory; callers that need persistence should also
    POST to ``/api/chat`` for a synchronous turn.
    """

    message = (req.message or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="message must not be empty")

    history: list[dict] | None = None
    if req.session_id:
        record = session_store.get(req.session_id)
        if record is not None:
            history = list(record.messages)

    mode = classify_mode(message).to_dict()

    def _generator():
        yield "data: " + json.dumps({"type": "mode", **mode}, ensure_ascii=False) + "\n\n"
        try:
            for event in stream_turn(message, history=history):
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        except Exception as exc:
            yield "data: " + json.dumps(
                {"type": "error", "error": str(exc)},
                ensure_ascii=False,
            ) + "\n\n"

    return StreamingResponse(
        _generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    logger.info("Starting %s on port %s", AGENT_NAME, PORT)
    uvicorn.run(app, host="0.0.0.0", port=PORT)
