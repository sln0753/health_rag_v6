# health_rag_v6/adapters/vector_store_adapter.py
# Thin facade over shared knowledge_base.vector_store.VectorStore for retrieval.

"""
adapters.vector_store_adapter
=============================

Provides a small, typed surface for querying the shared ChromaDB-backed
``VectorStore`` used by every health_rag_* version. Retrieval services in
``services/`` depend on this module instead of importing
``knowledge_base.vector_store`` directly, so we can swap the backend or stub
it in tests without touching business logic.

Public API
----------
- ``search(query, topics=None, n_results=20) -> list[RetrievedChunk]``

Why a thin adapter
------------------
* The shared ``VectorStore.search`` already encodes the embedding query and
  applies a topic filter; this adapter just normalises the result into
  ``RetrievedChunk`` instances and supports a *list* of topics (Chroma ``$in``).
* Multi-topic filtering is not exposed by the shared helper today; we build
  the ``where`` clause here so retrieval can target several topics at once.

Failure modes
-------------
* If the underlying store is unreachable (Chroma misconfigured, etc.) the
  exception is allowed to propagate — the retrieval service wraps it into
  a structured error.
"""

from __future__ import annotations

from typing import Any

import bootstrap  # noqa: F401 — shared path

from knowledge_base.vector_store import VectorStore, get_vector_store
from models.provenance import RetrievedChunk


def _build_where(topics: list[str] | None) -> dict[str, Any] | None:
    """Translate a list of topic keys into a ChromaDB ``where`` clause."""
    if not topics:
        return None
    cleaned = [t for t in topics if isinstance(t, str) and t.strip()]
    if not cleaned:
        return None
    if len(cleaned) == 1:
        return {"topic": cleaned[0]}
    return {"topic": {"$in": cleaned}}


def search(
    query: str,
    *,
    topics: list[str] | None = None,
    n_results: int = 20,
    store: VectorStore | None = None,
) -> list[RetrievedChunk]:
    """Run a semantic search and return typed chunks.

    Args:
        query: User question / search string.
        topics: Optional list of topic keys to filter on.
        n_results: Maximum number of hits to return.
        store: Optional injected store (for tests). Defaults to the shared singleton.

    Returns:
        List of ``RetrievedChunk``. Empty if the store has nothing matching.
    """
    vs = store or get_vector_store()
    where = _build_where(topics)

    if where and len(topics or []) > 1:
        # Multi-topic: VectorStore.search supports only a single ``topic_filter``,
        # so we call the underlying collection directly with a $in clause.
        hits = _search_with_where(vs, query=query, where=where, n_results=n_results)
    else:
        topic_filter = (topics[0] if topics else None) if topics else None
        hits = vs.search(query, n_results=n_results, topic_filter=topic_filter)

    return [RetrievedChunk.from_search_hit(h) for h in hits]


def _search_with_where(
    vs: VectorStore,
    *,
    query: str,
    where: dict[str, Any],
    n_results: int,
) -> list[dict[str, Any]]:
    """Multi-topic search that mirrors VectorStore.search's output shape."""
    q_emb = vs.embedder.embed(query)
    # Pull the available count under the same filter so n_results is never larger.
    available_ids = vs.collection.get(where=where, include=[]).get("ids", [])
    available = len(available_ids)
    safe_n = min(n_results, available or 1)

    results = vs.collection.query(
        query_embeddings=[q_emb],
        n_results=safe_n,
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    documents = results.get("documents") or [[]]
    metadatas = results.get("metadatas") or [[]]
    distances = results.get("distances") or [[]]
    if not documents or not documents[0]:
        return []

    hits: list[dict[str, Any]] = []
    for doc, meta, dist in zip(documents[0], metadatas[0], distances[0]):
        hits.append(
            {
                "text": doc,
                "score": round(1 - dist, 4),
                "metadata": meta or {},
            }
        )
    return hits
