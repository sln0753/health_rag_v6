# health_rag_v6/services/collect_service.py
# Article-collect orchestration for dashboard / agent tools (:8006 only).

"""
services.collect_service
========================

Batch article collection on port **8006** only — direct in-process
collectors via :func:`services.collect_engine.run_full_collect`.
No HTTP dependency on legacy ``:8003``.
"""

from __future__ import annotations

from typing import Any, Callable

import bootstrap  # noqa: F401

from adapters.collect_adapter import COLLECT_SOURCES_ALL, DEFAULT_COLLECT_SOURCES
from services.collect_engine import run_full_collect, validate_sources


def collect_articles(
    *,
    topics: list[str] | None = None,
    pubmed_queries: list[str] | None = None,
    core_queries: list[str] | None = None,
    main_query: str | None = None,
    wiki_titles: list[str] | None = None,
    lang: str = "ru",
    core_limit: int = 100,
    max_per_query: int = 10,
    sources: list[str] | None = None,
    toc_model: str | None = None,
    triple_model: str | None = None,
    progress_fn: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    **_ignored: Any,
) -> dict[str, Any]:
    """Run a collect cycle and return a structured result dict."""
    _ = _ignored  # api_runner / local_runner — legacy test hooks, ignored

    if sources is None:
        sources = list(DEFAULT_COLLECT_SOURCES)
    sources = [s for s in sources if isinstance(s, str) and s.strip()]
    topics_list = [t for t in (topics or []) if isinstance(t, str) and t.strip()]

    unknown = validate_sources(sources)
    if unknown:
        return {
            "ok": False,
            "mode": "error",
            "summary": (
                f"Неизвестные источники: {unknown}. Доступны: {', '.join(COLLECT_SOURCES_ALL)}."
            ),
            "messages": [],
            "topics": topics_list,
            "sources": sources,
            "errors": [f"unknown_sources:{','.join(unknown)}"],
        }

    mq = (main_query or "").strip()
    if not mq and core_queries:
        mq = " ".join(q.strip() for q in core_queries if q and str(q).strip())

    return run_full_collect(
        topics=topics_list or None,
        sources=sources,
        pubmed_queries=pubmed_queries,
        wiki_titles=wiki_titles,
        main_query=mq or None,
        lang=lang,
        core_limit=core_limit,
        max_per_query=max_per_query,
        toc_model=toc_model,
        triple_model=triple_model,
        progress_fn=progress_fn,
        should_stop=should_stop,
    )
