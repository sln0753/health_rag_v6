# health_rag_v6/services/monitor_service.py
# Monitor tab — query history + entities + graph-data snapshots.

"""
services.monitor_service
========================

Backs the dashboard "Monitor" tab:

- :func:`record_query` — append a query/result/timing dict to the
  in-memory ring buffer. Called by :func:`services.query_runner.start_query`
  (and could be called by the chat path as well).
- :func:`query_history` — last N records (default 50).
- :func:`entities` — proxy to :func:`adapters.graph_adapter.list_entities`.
- :func:`graph_data` — proxy to :func:`adapters.graph_adapter.graph_data`.
"""

from __future__ import annotations

import time
from collections import deque
from threading import RLock
from typing import Any

import bootstrap  # noqa: F401

from adapters import graph_adapter


_HISTORY_MAX = 200
_HISTORY: deque[dict[str, Any]] = deque(maxlen=_HISTORY_MAX)
_LOCK = RLock()


def record_query(record: dict[str, Any]) -> None:
    """Append a query record to the in-memory history."""
    if not isinstance(record, dict):
        return
    enriched = dict(record)
    enriched.setdefault("ts", time.time())
    with _LOCK:
        _HISTORY.append(enriched)


def query_history(*, limit: int = 50) -> dict[str, Any]:
    with _LOCK:
        items = list(_HISTORY)
    items.reverse()
    return {"history": items[: max(0, int(limit))]}


def clear_history() -> dict[str, Any]:
    with _LOCK:
        n = len(_HISTORY)
        _HISTORY.clear()
    return {"cleared": n}


def entities(*, type: str = "", search: str = "", limit: int = 300) -> dict[str, Any]:
    return graph_adapter.list_entities(type=type, search=search, limit=limit)


def graph_data(*, max_nodes: int = 80) -> dict[str, Any]:
    return graph_adapter.graph_data(max_nodes=max_nodes)


__all__ = [
    "clear_history",
    "entities",
    "graph_data",
    "query_history",
    "record_query",
]
