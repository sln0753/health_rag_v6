# health_rag_v6/services/collect_engine.py
# Full in-process collect on :8006 via shared api.server.run_collect_job.

"""
services.collect_engine
=======================

Runs the complete multi-source collect pipeline inside the v6 process
(direct ``collectors.*`` imports). No HTTP to legacy ``:8003``.
"""

from __future__ import annotations

from typing import Any, Callable

import bootstrap  # noqa: F401

from adapters.collect_adapter import COLLECT_SOURCES_ALL
from api.server import CollectRequest, run_collect_job


def run_full_collect(
    *,
    topics: list[str] | None,
    sources: list[str],
    pubmed_queries: list[str] | None = None,
    wiki_titles: list[str] | None = None,
    main_query: str | None = None,
    lang: str = "ru",
    core_limit: int = 100,
    max_per_query: int = 5,
    toc_model: str | None = None,
    triple_model: str | None = None,
    progress_fn: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Execute full collect and return a structured result dict."""
    messages: list[str] = []

    def emit(msg: str, **kwargs: Any) -> None:
        _ = kwargs
        messages.append(msg)
        if progress_fn is not None:
            try:
                progress_fn(msg)
            except Exception:
                pass

    req = CollectRequest(
        topics=list(topics or []),
        sources=list(sources),
        pubmed_queries=list(pubmed_queries or []),
        wiki_titles=list(wiki_titles or []),
        max_per_query=max_per_query,
        lang=lang,
        core_limit=core_limit,
        main_query=(main_query or "").strip() or None,
        toc_model=toc_model,
        triple_model=triple_model,
    )

    try:
        total = run_collect_job(req, emit=emit, should_stop=should_stop)
    except Exception as exc:
        return {
            "ok": False,
            "mode": "error",
            "summary": str(exc),
            "messages": messages,
            "topics": list(topics or []),
            "sources": list(sources),
            "added_chunks": 0,
            "added": 0,
            "errors": [str(exc)],
        }

    if should_stop and should_stop():
        return {
            "ok": True,
            "mode": "local",
            "summary": f"Сбор остановлен. Добавлено чанков: {total}",
            "messages": messages,
            "topics": list(topics or []),
            "sources": list(sources),
            "added_chunks": total,
            "added": total,
            "stopped": True,
            "errors": [],
        }

    return {
        "ok": True,
        "mode": "local",
        "summary": f"Сбор завершён. Добавлено чанков: {total}",
        "messages": messages,
        "topics": list(topics or []),
        "sources": list(sources),
        "added_chunks": total,
        "added": total,
        "errors": [],
    }


def validate_sources(sources: list[str]) -> list[str]:
    """Return unknown source type names, if any."""
    known = set(COLLECT_SOURCES_ALL)
    return [s for s in sources if s not in known]
