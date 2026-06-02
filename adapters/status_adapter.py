# health_rag_v6/adapters/status_adapter.py
# Status facade: ChromaDB via shared vector_store + topics catalog from config files.

import json
import os
import threading
import time
from pathlib import Path

import bootstrap  # noqa: F401 — shared path

from knowledge_base.vector_store import get_vector_store


_STATS_CACHE: dict = {"value": None, "expires_at": 0.0}
_STATS_LOCK = threading.Lock()


def _stats_ttl() -> float:
    try:
        return float(os.getenv("V6_STATUS_CACHE_TTL", "30"))
    except ValueError:
        return 30.0


def invalidate_stats_cache() -> None:
    """Drop the cached ``chroma_full_stats`` result (after collect / dedup)."""
    with _STATS_LOCK:
        _STATS_CACHE["value"] = None
        _STATS_CACHE["expires_at"] = 0.0


def topics_catalog_paths() -> list[Path]:
    from app_core.data_paths import custom_topics_path

    path = custom_topics_path()
    return [path] if path.exists() else []


def load_topics_catalog() -> dict[str, dict]:
    merged: dict[str, dict] = {}
    for path in topics_catalog_paths():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if k.startswith("(") or k.startswith("__"):
                        continue
                    merged[k] = v
        except Exception:
            continue
    return merged


def topics_names_from_catalog() -> dict[str, str]:
    return {
        k: v.get("name_ru", v.get("name", k))
        for k, v in load_topics_catalog().items()
    }


def chroma_chunk_count() -> tuple[int, dict[str, int], str | None]:
    """Returns (total_chunks, per_topic_chunk_counts, error).

    Convenience wrapper over :func:`chroma_full_stats` that keeps the
    legacy tuple shape used by :mod:`services.status_service`.
    """
    stats = chroma_full_stats()
    return (
        int(stats.get("db_chunks", 0)),
        dict(stats.get("topics", {})),
        stats.get("error"),
    )


_DOC_KIND_RANK = {"unknown": 0, "abstract": 1, "full": 2}

_FULLTEXT_SOURCES = frozenset(
    {"wikipedia", "pdf", "youtube", "web", "file", "habr", "github", "nber", "transcription"}
)
_ABSTRACT_SOURCES = frozenset(
    {
        "pubmed",
        "openalex",
        "semantic_scholar",
        "arxiv",
        "biorxiv",
        "doaj",
        "europe_pmc",
        "core",
        "econpapers",
    }
)


def _infer_doc_content_kind(meta: dict) -> str:
    """Classify a document as ``full``, ``abstract``, or ``unknown``.

    Uses ``index_scope`` / ``has_fulltext`` when present, otherwise falls
    back to source-type heuristics aligned with ingestion metadata.
    """
    if not isinstance(meta, dict):
        return "unknown"

    scope = str(meta.get("index_scope") or "").strip()
    if scope in {"oa_fulltext", "wiki_full"}:
        return "full"
    if scope == "abstract_only":
        return "abstract"

    if str(meta.get("has_fulltext", "")).lower() in {"true", "1"}:
        return "full"
    if str(meta.get("oa_fulltext", "")).lower() in {"true", "1"}:
        return "full"

    source = str(meta.get("source") or "").lower()
    kind = str(meta.get("kind") or meta.get("type") or "").lower()
    if source in _FULLTEXT_SOURCES or kind in {"pdf", "transcript", "wiki", "web"}:
        return "full"
    if source in _ABSTRACT_SOURCES:
        return "abstract"
    return "unknown"


def _merge_doc_kind(current: str | None, new: str) -> str:
    cur = current or "unknown"
    if _DOC_KIND_RANK.get(new, 0) > _DOC_KIND_RANK.get(cur, 0):
        return new
    return cur


def chroma_full_stats(*, use_cache: bool = True) -> dict:
    """Single-pass aggregator over ChromaDB metadata.

    Returns a dict with:

    - ``db_chunks`` — total chunk count.
    - ``topics`` — ``{topic: chunk_count}``.
    - ``topics_docs`` — ``{topic: unique_doc_count}`` (statyei).
    - ``topics_fulltext`` — ``{topic: full-text doc count}``.
    - ``topics_abstracts`` — ``{topic: abstract-only doc count}``.
    - ``topics_images`` — ``{topic: image_doc_count}`` derived from
      ``source`` / ``kind`` / ``type`` metadata fields.
    - ``error`` — string when the vector store is unreachable.

    The result is cached for ``V6_STATUS_CACHE_TTL`` seconds (30 by
    default) because the legacy dashboard polls ``/api/status`` every
    15 seconds and a fresh scan over 100k+ chunk metadatas is slow.
    Call :func:`invalidate_stats_cache` from collect / dedup paths to
    drop the cache.
    """
    if use_cache:
        now = time.time()
        with _STATS_LOCK:
            cached = _STATS_CACHE.get("value")
            if cached is not None and _STATS_CACHE.get("expires_at", 0.0) > now:
                return dict(cached)

    out: dict = {
        "db_chunks": 0,
        "topics": {},
        "topics_docs": {},
        "topics_fulltext": {},
        "topics_abstracts": {},
        "topics_images": {},
        "error": None,
    }
    try:
        store = get_vector_store()
        total = int(store.collection.count())
        out["db_chunks"] = total
        topics_chunks: dict[str, int] = {}
        topics_doc_ids: dict[str, set[str]] = {}
        topics_doc_kinds: dict[str, dict[str, str]] = {}
        topics_image_doc_ids: dict[str, set[str]] = {}
        offset = 0
        batch = 5000
        while offset < total:
            batch_data = store.collection.get(
                limit=min(batch, total - offset),
                offset=offset,
                include=["metadatas"],
            )
            metadatas = batch_data.get("metadatas") or []
            for meta in metadatas:
                meta = meta or {}
                topic = (meta.get("topic") or "").strip() or "(без темы)"
                topics_chunks[topic] = topics_chunks.get(topic, 0) + 1
                doc_id = (
                    meta.get("doc_id")
                    or meta.get("article_id")
                    or meta.get("url")
                    or meta.get("source_id")
                    or meta.get("title")
                )
                if isinstance(doc_id, str) and doc_id:
                    topics_doc_ids.setdefault(topic, set()).add(doc_id)
                    per_topic = topics_doc_kinds.setdefault(topic, {})
                    per_topic[doc_id] = _merge_doc_kind(
                        per_topic.get(doc_id),
                        _infer_doc_content_kind(meta),
                    )
                    if _is_image_meta(meta):
                        topics_image_doc_ids.setdefault(topic, set()).add(doc_id)
            ids = batch_data.get("ids") or []
            if len(ids) < batch:
                break
            offset += batch
        out["topics"] = topics_chunks
        out["topics_docs"] = {k: len(v) for k, v in topics_doc_ids.items()}
        out["topics_fulltext"] = {
            topic: sum(1 for kind in kinds.values() if kind == "full")
            for topic, kinds in topics_doc_kinds.items()
        }
        out["topics_abstracts"] = {
            topic: sum(1 for kind in kinds.values() if kind == "abstract")
            for topic, kinds in topics_doc_kinds.items()
        }
        out["topics_images"] = {k: len(v) for k, v in topics_image_doc_ids.items()}
    except Exception as exc:
        out["error"] = str(exc)
    if use_cache and out.get("error") is None:
        with _STATS_LOCK:
            _STATS_CACHE["value"] = dict(out)
            _STATS_CACHE["expires_at"] = time.time() + _stats_ttl()
    return out


def _is_image_meta(meta: dict) -> bool:
    """Heuristic: meta marks the chunk as derived from an image PDF / OCR page."""
    if not isinstance(meta, dict):
        return False
    kind = str(meta.get("kind") or meta.get("type") or "").lower()
    if kind in {"image", "ocr", "pdf_image", "image_pdf"}:
        return True
    source = str(meta.get("source") or "").lower()
    if "image" in source or "ocr" in source:
        return True
    if str(meta.get("ocr") or "").lower() in {"1", "true", "yes"}:
        return True
    return False


def chroma_dir() -> str:
    from app_core.data_paths import chroma_dir as resolve_chroma_dir

    return str(resolve_chroma_dir())
