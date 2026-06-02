# health_rag_v6/services/query_runner.py
# Background RAG query runner + result store for the dashboard "Query" tab.

"""
services.query_runner
=====================

Bridges the dashboard "Query" tab to the modular v6 retrieval pipeline.
The legacy server (``api/server.py``) exposes ``POST /api/query`` (start),
``GET /api/query/stream`` (SSE), ``GET /api/query/result`` (poll the
last result), ``GET /api/query/article`` (fetch full article text by
title).

We re-implement the same surface on top of :mod:`services.retrieval_service`
and :mod:`services.editor_service` plus a small in-memory result store.

Public surface
--------------
- :func:`start_query` — kick a RAG run in a daemon thread, push events
  to ``event_bus.get_bus("query")``, store result in :data:`_RESULT`.
- :func:`get_result` — return the last result (or ``None``).
- :func:`fetch_article` — fetch a stored article by title (delegates to
  :mod:`adapters.vector_store_adapter`).
"""

from __future__ import annotations

import time
from typing import Any

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, make_event
from services.job_runner import JobSlot, get_runner
from services.retrieval_service import answer as rag_answer

_LAST_RESULT: dict[str, Any] | None = None
_QUERY_CHANNEL = "query"


def get_result() -> dict[str, Any] | None:
    """Return the latest query result (or ``None``)."""
    return _LAST_RESULT


def reset_result() -> None:
    """Test helper: drop the last result."""
    global _LAST_RESULT
    _LAST_RESULT = None


def start_query(
    *,
    query: str,
    topics: list[str] | None = None,
    model: str | None = None,
    n_results: int = 16,
    max_tokens: int = 8192,
    fmt: str = "detailed",
    save: bool = False,
    obsidian: bool = False,
) -> dict[str, Any]:
    """Start a RAG run in the background. Events go to bus ``query``."""
    query = (query or "").strip()
    if not query:
        return {"ok": False, "reason": "query_required"}

    bus = get_bus(_QUERY_CHANNEL)
    bus.clear()

    def _target(slot: JobSlot) -> dict[str, Any]:
        global _LAST_RESULT
        bus.publish(make_event(f"🔎 Запрос: {query[:80]}", level="info"))
        if topics:
            bus.publish(make_event(f"📚 Темы: {', '.join(topics)}", level="info"))
        if slot.should_stop():
            bus.publish(make_event("⛔ Запрос остановлен.", done=True))
            return {"answer": "", "stopped": True}
        started = time.time()
        try:
            result = rag_answer(
                question=query,
                topics=topics,
                model=model,
                n_results=n_results,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            bus.publish(make_event(f"❌ Ошибка: {exc}", level="error", done=True, error=True))
            raise

        if not result.sufficient:
            bus.publish(
                make_event(
                    f"⚠️ Недостаточно данных: {result.reason or 'unknown'}",
                    level="warn",
                )
            )

        elapsed_ms = int((time.time() - started) * 1000)
        citations_list = [
            c.to_dict() if hasattr(c, "to_dict") else dict(c) for c in result.citations
        ]
        saved_path: str | None = None
        saved_name: str | None = None
        obsidian_path: str | None = None
        if save:
            from services.export_service import save_query_result

            topic_key = (topics[0] if topics else "") or ""
            save_info = save_query_result(
                result.text,
                query=query,
                topic=topic_key,
                fmt=fmt,
                obsidian=obsidian,
            )
            if save_info.get("ok"):
                saved_path = save_info.get("saved_path")
                saved_name = save_info.get("saved_name")
                obsidian_path = save_info.get("obsidian_path")
                if obsidian_path:
                    bus.publish(
                        make_event(
                            f"📓 Obsidian: {obsidian_path}",
                            level="info",
                        )
                    )
            elif save_info.get("errors"):
                bus.publish(
                    make_event(
                        f"⚠️ Не удалось сохранить: {', '.join(save_info['errors'])}",
                        level="warn",
                    )
                )

        payload: dict[str, Any] = {
            "query": query,
            "answer": result.text,
            "result": result.text,
            "sufficient": result.sufficient,
            "reason": result.reason,
            "citations": citations_list,
            "sources": citations_list,
            "model": result.model,
            "elapsed_ms": elapsed_ms,
            "fmt": fmt,
            "topics": list(topics or []),
            "saved_path": saved_path,
            "saved_name": saved_name,
            "obsidian_path": obsidian_path,
        }
        _LAST_RESULT = payload
        done_msg = f"✅ Готово ({elapsed_ms} мс, цитаты: {len(citations_list)})"
        if saved_name:
            done_msg += f" | 💾 {saved_name}"
        bus.publish(
            make_event(
                done_msg,
                level="info",
                done=True,
                result=result.text,
                sources=citations_list,
                saved_path=saved_path,
                saved_name=saved_name,
                obsidian_path=obsidian_path,
            )
        )
        return payload

    runner = get_runner()
    try:
        runner.submit(_QUERY_CHANNEL, _target)
    except RuntimeError as exc:
        return {"ok": False, "reason": str(exc)}
    return {"ok": True, "status": "started", "channel": _QUERY_CHANNEL}


def stop_query() -> dict[str, Any]:
    runner = get_runner()
    slot = runner.slot(_QUERY_CHANNEL)
    if not slot.is_running():
        return {"ok": True, "status": "not_running"}
    slot.request_stop()
    get_bus(_QUERY_CHANNEL).publish(make_event("⛔ Остановка запрошена…", level="warn"))
    return {"ok": True, "status": "stopping"}


def fetch_article(title: str, *, fmt: str = "text") -> dict[str, Any]:
    """Fetch a document by title from the vector store.

    The dashboard uses this for the "view full article" action. We
    return the longest matching chunk concatenation as a starting
    point; the full-text reconstruction logic from the legacy server
    can be ported in a follow-up if needed.
    """
    from adapters.vector_store_adapter import search

    title = (title or "").strip()
    if not title:
        return {"ok": False, "reason": "title_required"}
    hits = search(title, n_results=20)
    matches = [h for h in hits if title.lower() in (h.title or "").lower()]
    if not matches:
        return {"ok": False, "reason": "not_found", "title": title}
    matches.sort(key=lambda h: h.distance if h.distance is not None else 1.0)
    body = "\n\n---\n\n".join(h.text for h in matches[:10] if h.text)
    return {
        "ok": True,
        "title": matches[0].title,
        "text": body,
        "fmt": fmt,
        "chunks": len(matches),
        "source": matches[0].source,
        "url": matches[0].url,
    }


__all__ = [
    "fetch_article",
    "get_result",
    "reset_result",
    "start_query",
    "stop_query",
]
