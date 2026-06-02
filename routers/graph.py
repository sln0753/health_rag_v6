# health_rag_v6/routers/graph.py
# Dashboard "GraphRAG" tab — /api/graph/{stats,build,stop,stream,schema/*}.

"""
routers.graph
=============

HTTP surface for the dashboard "GraphRAG" tab. Delegates to
:mod:`services.graph_service` which in turn calls
:mod:`adapters.graph_adapter` (the shared collectors/knowledge_base
stack).
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, sse_generator
from services import graph_service


router = APIRouter(tags=["graph"])


class GraphBuildRequest(BaseModel):
    topic: Optional[str] = None
    mode: str = "resume"  # resume | rebuild
    communities: bool = True
    hypergraph: bool = False
    extractor_model: str = ""


class SchemaGenerateRequest(BaseModel):
    topic: str
    schema_model: str = ""
    n_samples: int = 200


@router.get("/api/graph/stats")
def graph_stats_endpoint() -> dict[str, Any]:
    return graph_service.stats()


@router.post("/api/graph/build")
def graph_build_endpoint(req: GraphBuildRequest) -> dict[str, Any]:
    return graph_service.start_build(
        topic=req.topic,
        mode=req.mode,
        communities=req.communities,
        hypergraph=req.hypergraph,
        extractor_model=req.extractor_model,
    )


@router.post("/api/graph/stop")
def graph_stop_endpoint() -> dict[str, Any]:
    return graph_service.stop_build()


@router.get("/api/graph/status")
def graph_build_status_endpoint() -> dict[str, Any]:
    return graph_service.build_status()


@router.get("/api/graph/stream")
async def graph_stream_endpoint():
    bus = get_bus("graph")
    return StreamingResponse(
        sse_generator(bus, timeout=3600, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/graph/schema/generate")
def graph_schema_generate(req: SchemaGenerateRequest) -> dict[str, Any]:
    return graph_service.generate_schema(
        topic=req.topic,
        schema_model=req.schema_model,
        n_samples=req.n_samples,
    )


@router.get("/api/graph/schema/list")
def graph_schema_list() -> dict[str, Any]:
    return graph_service.list_schemas()
