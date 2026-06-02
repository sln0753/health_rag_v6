# health_rag_v6/routers/youtube.py
# Dashboard "YouTube" tab — HTTP wrappers around services/youtube_service.

"""
routers.youtube
===============

``/api/youtube/{collect,stop,stream}`` endpoints used by
``dashboard_v2.html`` YouTube tab. Wraps :mod:`services.dashboard_jobs`
which in turn delegates to :mod:`services.youtube_service`.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, sse_generator
from services import dashboard_jobs


router = APIRouter(tags=["youtube"])


class YoutubeCollectRequest(BaseModel):
    topics: list[str] = []
    youtube_urls: list[str] = []
    topic: Optional[str] = None
    max_videos: int = 5
    lang: str = "ru"
    toc_model: Optional[str] = None
    triple_model: Optional[str] = None


@router.post("/api/youtube/collect")
def youtube_collect(req: YoutubeCollectRequest) -> dict[str, Any]:
    return dashboard_jobs.start_youtube(
        topics=req.topics or None,
        youtube_urls=req.youtube_urls or None,
        topic=req.topic,
        max_videos=req.max_videos,
        lang=req.lang,
    )


@router.post("/api/youtube/stop")
def youtube_stop() -> dict[str, Any]:
    return dashboard_jobs.stop_youtube()


@router.get("/api/youtube/status")
def youtube_status_endpoint() -> dict[str, Any]:
    return dashboard_jobs.youtube_status()


@router.get("/api/youtube/stream")
async def youtube_stream():
    bus = get_bus("youtube")
    return StreamingResponse(
        sse_generator(bus, timeout=7200, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
