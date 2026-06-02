# health_rag_v6/routers/utils.py
# Dashboard utilities — dedup, retag, debug.

"""
routers.utils
=============

Misc endpoints used by several dashboard tabs (Topics, Failures, Debug)
that didn't fit the other routers. Delegates to
:mod:`services.utils_service`.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from services import utils_service


router = APIRouter(tags=["utils"])


class RetagRequest(BaseModel):
    doc_id: str
    topic: str


class DedupRequest(BaseModel):
    topic: str | None = None  # None = вся база, строка = только эта тема


@router.post("/api/dedup")
def dedup_endpoint(req: DedupRequest | None = None) -> dict[str, Any]:
    topic = req.topic if req else None
    return utils_service.dedup_chunks(topic=topic)


@router.post("/api/retag")
def retag_endpoint(req: RetagRequest):
    result = utils_service.retag_chunks(doc_id=req.doc_id, topic=req.topic)
    if result.get("ok"):
        return result
    reason = result.get("reason") or ""
    if reason == "doc_id_required":
        return JSONResponse(status_code=400, content=result)
    if reason == "doc_not_found":
        return JSONResponse(status_code=404, content=result)
    return JSONResponse(status_code=500, content=result)


@router.get("/api/debug/last_error")
def debug_last_error_endpoint() -> dict[str, Any]:
    return utils_service.debug_last_error()
