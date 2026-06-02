# health_rag_v6/services/graph_service.py
# Background graph build + stats + schema management.

"""
services.graph_service
======================

Coordinates the dashboard "GraphRAG" tab:

- :func:`stats` — JSON stats payload identical to legacy ``/api/graph/stats``.
- :func:`start_build` — background graph build using
  :func:`adapters.graph_adapter.build_graph`. Streams to bus ``graph``.
- :func:`stop_build` — set the stop flag for the background job.
- :func:`generate_schema` — proxy to the shared SchemaGenerator.
- :func:`list_schemas` — list saved entity schemas.
"""

from __future__ import annotations

from typing import Any

import bootstrap  # noqa: F401

from adapters import graph_adapter
from adapters.event_bus import get_bus, make_event
from services.job_runner import JobSlot, get_runner


_CHANNEL = "graph"


def stats() -> dict[str, Any]:
    return graph_adapter.graph_stats()


def graph_data(*, max_nodes: int = 80) -> dict[str, Any]:
    return graph_adapter.graph_data(max_nodes=max_nodes)


def list_entities(**kwargs: Any) -> dict[str, Any]:
    return graph_adapter.list_entities(**kwargs)


def list_schemas() -> dict[str, Any]:
    return graph_adapter.list_schemas()


def generate_schema(**kwargs: Any) -> dict[str, Any]:
    return graph_adapter.generate_schema(**kwargs)


def build_status() -> dict[str, Any]:
    return get_runner().status(_CHANNEL)


def stop_build() -> dict[str, Any]:
    runner = get_runner()
    slot = runner.slot(_CHANNEL)
    if not slot.is_running():
        return {"ok": True, "status": "not_running"}
    slot.request_stop()
    get_bus(_CHANNEL).publish(make_event("⛔ Остановка построения графа…", level="warn"))
    return {"ok": True, "status": "stopping"}


def start_build(
    *,
    topic: str | None = None,
    mode: str = "resume",
    communities: bool = True,
    hypergraph: bool = False,
    extractor_model: str = "",
) -> dict[str, Any]:
    bus = get_bus(_CHANNEL)
    runner = get_runner()
    if runner.slot(_CHANNEL).is_running():
        return {"ok": False, "reason": "already_running"}
    bus.clear()

    def _target(slot: JobSlot) -> dict[str, Any]:
        bus.publish(make_event(f"🚀 Построение графа: mode={mode}", level="info"))

        def emit(msg: str, **extra: Any) -> None:
            bus.publish(make_event(msg, level=extra.pop("level", "info"), **extra))

        def stop_cb() -> bool:
            return slot.should_stop()

        try:
            result = graph_adapter.build_graph(
                topic=topic,
                mode=mode,
                communities=communities,
                hypergraph=hypergraph,
                extractor_model=extractor_model,
                emit_callback=emit,
                stop_cb=stop_cb,
            )
        except Exception as exc:
            bus.publish(
                make_event(f"❌ Ошибка построения: {exc}", level="error", done=True, error=True)
            )
            raise

        if result.get("stopped"):
            bus.publish(make_event("⛔ Построение прервано", level="warn", done=True))
        else:
            bus.publish(make_event("✅ Построение графа завершено", level="info", done=True))
        return result

    runner.submit(_CHANNEL, _target)
    return {"ok": True, "status": "started"}


__all__ = [
    "build_status",
    "generate_schema",
    "graph_data",
    "list_entities",
    "list_schemas",
    "start_build",
    "stats",
    "stop_build",
]
