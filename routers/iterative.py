# health_rag_v6/routers/iterative.py
# Dashboard "Iterative RAG" tab — start/select/stop/status/stream.

"""
routers.iterative
=================

HTTP surface for the dashboard "Iterative RAG" tab. Delegates to
:mod:`services.iterative_rag_service` and shares the SSE channel
``iterative`` with that service.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, sse_generator
from services import iterative_rag_service


router = APIRouter(tags=["iterative"])


class IterativeStartRequest(BaseModel):
    query: str
    model: Optional[str] = None
    topic: Optional[str] = None
    sources: list[str] = ["pubmed", "arxiv"]
    max_per_query: int = 10
    n_results: int = 64
    max_tokens: int = 8192


class IterativeSelectRequest(BaseModel):
    questions: list[str] = []


@router.post("/api/iterative/start")
def iterative_start(req: IterativeStartRequest):
    result = iterative_rag_service.start(
        query=req.query,
        topic=req.topic,
        sources=req.sources,
        model=req.model,
        max_per_query=req.max_per_query,
        n_results=req.n_results,
        max_tokens=req.max_tokens,
    )
    if result.get("ok"):
        return result
    reason = result.get("reason", "")
    if reason == "query_required":
        return JSONResponse(status_code=400, content=result)
    if reason == "already_running":
        return JSONResponse(status_code=409, content=result)
    return JSONResponse(status_code=400, content=result)


@router.post("/api/iterative/select")
def iterative_select(req: IterativeSelectRequest) -> dict[str, Any]:
    return iterative_rag_service.select_questions(req.questions)


@router.post("/api/iterative/stop")
def iterative_stop() -> dict[str, Any]:
    return iterative_rag_service.stop()


@router.get("/api/iterative/status")
def iterative_status() -> dict[str, Any]:
    return iterative_rag_service.status()


@router.get("/api/iterative/stream")
async def iterative_stream():
    bus = get_bus("iterative")
    return StreamingResponse(
        sse_generator(bus, timeout=7200, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
