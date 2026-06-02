# health_rag_v6/routers/collect.py
# Dashboard "Collect" tab — HTTP wrappers around services/dashboard_jobs + collect_service.

"""
routers.collect
===============

Wraps the modular collect/ingest stack into the legacy
``/api/collect[...]`` surface that ``dashboard_v2.html`` knows. The
implementation delegates to:

- :mod:`services.dashboard_jobs` for the background runner + stop flag.
- :mod:`adapters.event_bus` for the SSE stream.
- ``collectors.failure_logger`` (shared) for the failure log.

SSE contract: ``data: {"msg", "level", "done", "error", "ts"}`` —
identical to the legacy ``api/server.py`` so the dashboard JS works
unchanged.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, sse_generator
from services import dashboard_jobs


router = APIRouter(tags=["collect"])


class CollectRequest(BaseModel):
    sources: list[str] | None = None
    topics: list[str] = []
    wiki_titles: list[str] = []
    pubmed_queries: list[str] = []
    core_queries: list[str] = []
    max_per_query: int = 5
    core_limit: int = 100
    lang: str = "ru"
    main_query: Optional[str] = None
    toc_model: Optional[str] = None
    triple_model: Optional[str] = None


@router.post("/api/collect")
def start_collect(req: CollectRequest) -> dict[str, Any]:
    core_q = list(req.core_queries or [])
    if req.main_query and req.main_query.strip():
        core_q.append(req.main_query.strip())
    return dashboard_jobs.start_collect(
        topics=req.topics or None,
        sources=req.sources,
        pubmed_queries=req.pubmed_queries or None,
        wiki_titles=req.wiki_titles or None,
        core_queries=core_q or None,
        main_query=req.main_query,
        lang=req.lang,
        core_limit=req.core_limit,
        max_per_query=req.max_per_query,
        toc_model=req.toc_model,
        triple_model=req.triple_model,
    )


@router.post("/api/collect/stop")
def stop_collect() -> dict[str, Any]:
    return dashboard_jobs.stop_collect()


@router.get("/api/collect/log")
def collect_log() -> dict[str, Any]:
    return {"messages": get_bus("collect").replay()}


@router.get("/api/collect/status")
def collect_status() -> dict[str, Any]:
    return dashboard_jobs.collect_status()


@router.get("/api/collect/failures")
def get_failures(limit: int = 500) -> dict[str, Any]:
    try:
        from collectors.failure_logger import read_failures  # type: ignore[import-not-found]

        return {"failures": read_failures(limit=limit)}
    except ImportError as exc:
        return {"failures": [], "error": f"failure_logger_missing: {exc}"}


@router.delete("/api/collect/failures")
def clear_failures_endpoint() -> dict[str, Any]:
    try:
        from collectors.failure_logger import clear_failures  # type: ignore[import-not-found]

        count = clear_failures()
        return {"cleared": count}
    except ImportError as exc:
        return {"cleared": 0, "error": f"failure_logger_missing: {exc}"}


@router.get("/api/collect/stream")
async def collect_stream():
    bus = get_bus("collect")
    return StreamingResponse(
        sse_generator(bus, timeout=600, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
