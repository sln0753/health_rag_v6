# health_rag_v6/routers/monitor.py
# Dashboard "Monitor" tab — query history + entities + graph-data.

"""
routers.monitor
===============

Endpoints for the dashboard "Monitor" tab. All read-only, all delegate
to :mod:`services.monitor_service` (which in turn calls
:mod:`adapters.graph_adapter` for graph-derived payloads).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

import bootstrap  # noqa: F401

from services import monitor_service


router = APIRouter(tags=["monitor"])


@router.get("/api/monitor/query-history")
def monitor_query_history(limit: int = 50) -> dict[str, Any]:
    return monitor_service.query_history(limit=limit)


@router.post("/api/monitor/query-history/clear")
def monitor_query_history_clear() -> dict[str, Any]:
    return monitor_service.clear_history()


@router.get("/api/monitor/entities")
def monitor_entities(
    type: str = "",
    search: str = "",
    limit: int = 300,
) -> dict[str, Any]:
    return monitor_service.entities(type=type, search=search, limit=limit)


@router.get("/api/monitor/graph-data")
def monitor_graph_data(max_nodes: int = 80) -> dict[str, Any]:
    return monitor_service.graph_data(max_nodes=max_nodes)
