# health_rag_v6/adapters/query_rag_adapter.py
# Lazy facade for the multi-section RAG runner (shared query_rag.run()).

"""
adapters.query_rag_adapter
==========================

Thin lazy wrapper around ``health_knowledge_system/query_rag.py``'s
``run()`` function — the multi-section RAG flow (planner → sections →
sources bibliography). Reused for long-form drafts; the fast vector
single-shot lives in ``services.retrieval_service``.

Why lazy
--------
``query_rag.run`` imports HippoRAG / NetworkX / loguru at module load and
prints to stdout. We do not want that overhead during ``server_v6`` cold
start, especially in tests that never need it. ``run()`` is imported on
first call.
"""

from __future__ import annotations

from typing import Any, Callable

import bootstrap  # noqa: F401 — shared path

_RUNNER: Callable[..., tuple[str, str | None, list[dict[str, Any]]]] | None = None


def _resolve_runner() -> Callable[..., tuple[str, str | None, list[dict[str, Any]]]]:
    global _RUNNER
    if _RUNNER is None:
        from query_rag import run as _run  # imported lazily

        _RUNNER = _run
    return _RUNNER


def run_multi_section(
    query: str,
    *,
    model: str = "qwen3.5:9b",
    topic: str | None = None,
    hippo: bool = False,
    fmt: str = "detailed",
    n_results: int = 16,
    max_tokens: int = 8192,
    save: bool = False,
) -> dict[str, Any]:
    """Run the shared multi-section RAG pipeline.

    Returns
    -------
    dict with::

        {
          "text":       <full markdown>,
          "saved_path": <str | None>,
          "sources":    [<{num, source, title, url, year, journal, pmid}>, ...]
        }
    """
    runner = _resolve_runner()
    text, saved_path, sources = runner(
        query,
        model=model,
        topic=topic,
        hippo=hippo,
        fmt=fmt,
        n_results=n_results,
        max_tokens=max_tokens,
        save=save,
    )
    return {"text": text, "saved_path": saved_path, "sources": list(sources or [])}
