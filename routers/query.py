# health_rag_v6/routers/query.py
# Dashboard "Query" tab — /api/query, /api/query/stream, /api/query/result, /api/query/article.

"""
routers.query
=============

Surface used by the dashboard "Query" tab:

- ``POST /api/query`` — start a RAG run in the background.
- ``GET /api/query/stream`` — SSE progress + done.
- ``GET /api/query/result`` — last result (poll after ``done``).
- ``GET /api/query/article?title=…`` — fetch a full article by title.

Delegates to :mod:`services.query_runner` (background) and
:mod:`services.retrieval_service` (synchronous fallback for tests).
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, sse_generator
from services import query_runner


router = APIRouter(tags=["query"])


class QueryRequest(BaseModel):
    query: str
    model: Optional[str] = None
    topic: Optional[str] = None
    topics: list[str] = []
    hippo: bool = False
    search_mode: str = "vector"
    save: bool = False
    obsidian: bool = False
    fmt: str = "detailed"
    n_results: int = 16
    max_tokens: int = 8192


@router.post("/api/query")
def start_query(req: QueryRequest):
    topics = list(req.topics or [])
    if req.topic and req.topic not in topics:
        topics.append(req.topic)
    if not (req.query or "").strip():
        return JSONResponse(
            status_code=400,
            content={"ok": False, "reason": "query_required"},
        )
    return query_runner.start_query(
        query=req.query,
        topics=topics or None,
        model=req.model,
        n_results=req.n_results,
        max_tokens=req.max_tokens,
        fmt=req.fmt,
        save=req.save,
        obsidian=req.obsidian,
    )


@router.post("/api/query/stop")
def stop_query() -> dict[str, Any]:
    return query_runner.stop_query()


@router.get("/api/query/stream")
async def query_stream():
    bus = get_bus("query")
    return StreamingResponse(
        sse_generator(bus, timeout=600, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/api/query/result")
def query_result():
    result = query_runner.get_result()
    if not result:
        return JSONResponse(
            status_code=404,
            content={"ok": False, "reason": "no_result"},
        )
    return result


@router.get("/api/query/article")
def query_article(title: str, fmt: str = "text"):
    result = query_runner.fetch_article(title, fmt=fmt)
    if not result.get("ok"):
        return JSONResponse(status_code=404, content=result)
    return result
