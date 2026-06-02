# health_rag_v6/services/utils_service.py
# Dashboard utilities — dedup, retag, debug.

"""
services.utils_service
======================

Misc utilities used by several dashboard tabs and admin actions:

- :func:`dedup_chunks` — collapse duplicate documents in ChromaDB by
  ``(source, normalised_title)``. Ported from
  ``api/server.py:/api/dedup``.
- :func:`retag_chunks` — bulk update ``topic`` metadata for all chunks
  belonging to one ``doc_id``. Ported from ``api/server.py:/api/retag``.
- :func:`debug_last_error` — return the in-memory error ring buffer.
- :func:`record_error` — push an error into the ring buffer (the
  router uses this to mirror exceptions surfaced by FastAPI).
"""

from __future__ import annotations

import re
import time
from collections import deque
from threading import RLock
from typing import Any

import bootstrap  # noqa: F401

from adapters import status_adapter


_LAST_ERRORS: deque[dict[str, Any]] = deque(maxlen=20)
_LOCK = RLock()


def record_error(message: str, *, source: str = "v6") -> None:
    with _LOCK:
        _LAST_ERRORS.append(
            {"ts": time.time(), "source": source, "message": str(message)}
        )


def debug_last_error() -> dict[str, Any]:
    with _LOCK:
        return {"errors": list(_LAST_ERRORS)}


def _vector_store():
    from knowledge_base.vector_store import get_vector_store  # type: ignore[import-not-found]

    return get_vector_store()


def retag_chunks(*, doc_id: str, topic: str) -> dict[str, Any]:
    doc_id = (doc_id or "").strip()
    topic = (topic or "").strip()
    if not doc_id:
        return {"ok": False, "reason": "doc_id_required"}
    try:
        store = _vector_store()
    except Exception as exc:
        return {"ok": False, "reason": "vector_store_missing", "error": str(exc)}
    try:
        result = store.collection.get(
            where={"doc_id": doc_id},
            include=["metadatas", "documents", "embeddings"],
        )
    except Exception as exc:
        return {"ok": False, "reason": "vector_query_failed", "error": str(exc)}
    ids = result.get("ids") or []
    if not ids:
        return {"ok": False, "reason": "doc_not_found", "doc_id": doc_id}
    new_metas = []
    for m in result.get("metadatas") or []:
        m2 = dict(m or {})
        m2["topic"] = topic
        new_metas.append(m2)
    try:
        store.collection.upsert(
            ids=ids,
            embeddings=result.get("embeddings"),
            documents=result.get("documents"),
            metadatas=new_metas,
        )
    except Exception as exc:
        return {"ok": False, "reason": "upsert_failed", "error": str(exc)}
    status_adapter.invalidate_stats_cache()
    return {
        "ok": True,
        "doc_id": doc_id,
        "topic": topic,
        "chunks_updated": len(ids),
    }


def _title_normalise(value: str) -> str:
    title = (value or "").lower().strip()
    title = re.sub(r"\s+", " ", title)
    title = re.sub(r"[^\w\s]", "", title)
    return title


def _group_key(meta: dict[str, Any]) -> str:
    src = str(meta.get("source", "")).lower().strip()
    title = _title_normalise(str(meta.get("title", "")))
    return f"{src}|{title}"


def dedup_chunks(topic: str | None = None) -> dict[str, Any]:
    """Delete duplicate documents in ChromaDB by ``(source, title)``.

    Args:
        topic: Если указан — дедупликация только по этой теме.
               Если None — по всей базе.
    """
    try:
        store = _vector_store()
    except Exception as exc:
        return {"ok": False, "reason": "vector_store_missing", "error": str(exc)}
    try:
        where = {"topic": topic} if topic else None
        kwargs: dict = {"include": ["metadatas"]}
        if where:
            kwargs["where"] = where
        all_data = store.collection.get(**kwargs)
    except Exception as exc:
        return {"ok": False, "reason": "vector_query_failed", "error": str(exc)}
    ids = all_data.get("ids") or []
    metadatas = all_data.get("metadatas") or []
    doc_chunks: dict[str, list[dict[str, Any]]] = {}
    for chunk_id, meta in zip(ids, metadatas):
        meta = meta or {}
        doc_id = meta.get("doc_id", chunk_id)
        doc_chunks.setdefault(doc_id, []).append(meta)
    key_to_docs: dict[str, list[str]] = {}
    for doc_id, metas in doc_chunks.items():
        if not metas:
            continue
        key_to_docs.setdefault(_group_key(metas[0]), []).append(doc_id)
    removed_docs = 0
    removed_chunks = 0
    duplicates: list[dict[str, Any]] = []
    for _, doc_ids in key_to_docs.items():
        if len(doc_ids) < 2:
            continue
        doc_ids_sorted = sorted(doc_ids, key=lambda d: len(doc_chunks[d]), reverse=True)
        keep = doc_ids_sorted[0]
        to_drop = doc_ids_sorted[1:]
        sample_meta = doc_chunks[keep][0]
        title = sample_meta.get("title") or keep
        source = sample_meta.get("source", "")
        dropped: list[str] = []
        for drop_id in to_drop:
            try:
                removed = int(store.delete_by_doc_id(drop_id))
            except Exception as exc:
                duplicates.append(
                    {
                        "title": str(title)[:80],
                        "source": source,
                        "kept_doc_id": keep,
                        "removed_doc_ids": [drop_id],
                        "error": str(exc),
                    }
                )
                continue
            removed_chunks += removed
            removed_docs += 1
            dropped.append(drop_id)
        duplicates.append(
            {
                "title": str(title)[:80],
                "source": source,
                "kept_doc_id": keep,
                "kept_chunks": len(doc_chunks[keep]),
                "removed_doc_ids": dropped,
            }
        )
    if removed_docs:
        status_adapter.invalidate_stats_cache()
    return {
        "ok": True,
        "removed_docs": removed_docs,
        "removed_chunks": removed_chunks,
        "duplicates": duplicates,
    }


__all__ = [
    "debug_last_error",
    "dedup_chunks",
    "record_error",
    "retag_chunks",
]
