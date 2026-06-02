# health_rag_v6/services/topics_admin_service.py
# CRUD operations on data/custom_topics.json for the dashboard Topics tab.

"""
services.topics_admin_service
=============================

Read/write helpers for ``data/custom_topics.json`` used by the
dashboard "Topics" tab:

- :func:`create_topic` — add a new topic with a source plan.
- :func:`delete_topic` — drop a topic by its key.
- :func:`rename_topic` — change ``name_ru`` for an existing key.
- :func:`append_sources_to_topic` — merge LLM-suggested sources into
  an existing topic.

Everything else (LLM planning, autonomous collection) already lives in
:mod:`services.autonomous_collect`; this module is the deliberate
side-effects layer that mutates the topic catalog on disk.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import bootstrap  # noqa: F401 — shared path bootstrap


def _topics_path() -> Path:
    from app_core.data_paths import custom_topics_path

    return custom_topics_path()


def _load_topics() -> dict[str, Any]:
    path = _topics_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _write_topics(topics: dict[str, Any]) -> None:
    path = _topics_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_suffix(
            path.suffix + f".bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        )
        try:
            shutil.copy2(path, backup)
        except OSError:
            pass
    path.write_text(
        json.dumps(topics, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _humanize_topic_key(key: str) -> str:
    """Turn ``snake_case`` keys into a readable Russian/ASCII title."""
    return (key or "").replace("_", " ").strip() or key


def sync_chroma_topics_to_catalog() -> dict[str, Any]:
    """Ensure every topic present in Chroma exists in ``custom_topics.json``.

    Topics are the same entity in the catalog and the vector store; if ingest
    created chunks under a key that was never persisted, we add a catalog row
    (preserving ``name_ru`` / ``sources`` when found in any merged catalog file).
    """
    from adapters import status_adapter

    stats = status_adapter.chroma_full_stats()
    chroma_keys = [
        k
        for k in (stats.get("topics") or {})
        if isinstance(k, str) and k.strip() and not k.startswith("(")
    ]
    merged = status_adapter.load_topics_catalog()
    topics = _load_topics()
    added: list[str] = []

    for key in sorted(chroma_keys):
        if key in topics:
            continue
        src = merged.get(key) if isinstance(merged.get(key), dict) else {}
        topics[key] = {
            "name_ru": (src.get("name_ru") if src else None) or _humanize_topic_key(key),
            "emoji": (src.get("emoji") if src else None) or "📚",
            "sources": list((src.get("sources") if src else None) or []),
        }
        added.append(key)

    if added:
        _write_topics(topics)
        status_adapter.invalidate_stats_cache()

    return {"ok": True, "added": added, "added_count": len(added), "total": len(topics)}


def list_topics() -> dict[str, Any]:
    """Return the topic catalog (raw dict)."""
    return _load_topics()


def create_topic(
    *,
    key: str,
    name_ru: str,
    emoji: str = "",
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Add a new topic. Returns ``{"ok": bool, "reason": str, "topic": dict | None}``."""
    key = (key or "").strip()
    name_ru = (name_ru or "").strip()
    if not key:
        return {"ok": False, "reason": "key_required", "topic": None}
    if not name_ru:
        return {"ok": False, "reason": "name_ru_required", "topic": None}
    topics = _load_topics()
    if key in topics:
        return {"ok": False, "reason": "key_exists", "topic": None}
    topic = {
        "name_ru": name_ru,
        "emoji": emoji or "📚",
        "sources": list(sources or []),
    }
    topics[key] = topic
    _write_topics(topics)
    return {"ok": True, "reason": "created", "topic": {"key": key, **topic}}


def delete_topic(*, key: str) -> dict[str, Any]:
    """Remove a topic by key."""
    key = (key or "").strip()
    if not key:
        return {"ok": False, "reason": "key_required"}
    topics = _load_topics()
    if key not in topics:
        return {"ok": False, "reason": "not_found"}
    topics.pop(key)
    _write_topics(topics)
    return {"ok": True, "reason": "deleted", "key": key}


def rename_topic(*, key: str, name_ru: str) -> dict[str, Any]:
    """Update ``name_ru`` of an existing topic."""
    key = (key or "").strip()
    name_ru = (name_ru or "").strip()
    if not key:
        return {"ok": False, "reason": "key_required"}
    if not name_ru:
        return {"ok": False, "reason": "name_ru_required"}
    topics = _load_topics()
    if key not in topics:
        return {"ok": False, "reason": "not_found"}
    topics[key]["name_ru"] = name_ru
    _write_topics(topics)
    return {"ok": True, "reason": "renamed", "key": key, "name_ru": name_ru}


def append_sources_to_topic(
    *,
    key: str,
    new_sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Append source entries to an existing topic, deduping by (type, query|title|url)."""
    key = (key or "").strip()
    if not key:
        return {"ok": False, "reason": "key_required", "added": 0}
    if not new_sources:
        return {"ok": False, "reason": "empty_sources", "added": 0}
    topics = _load_topics()
    if key not in topics:
        return {"ok": False, "reason": "not_found", "added": 0}
    existing = topics[key].setdefault("sources", [])
    seen: set[tuple[str, str]] = set()
    for src in existing:
        if isinstance(src, dict):
            seen.add((str(src.get("type", "")), _source_signature(src)))
    added = 0
    added_sources: list[dict[str, Any]] = []
    for src in new_sources:
        if not isinstance(src, dict):
            continue
        sig = (str(src.get("type", "")), _source_signature(src))
        if sig in seen:
            continue
        existing.append(src)
        seen.add(sig)
        added += 1
        added_sources.append(src)
    if added:
        _write_topics(topics)
    return {
        "ok": True,
        "reason": "appended",
        "added": added,
        "total": len(existing),
        "new_sources": added_sources,
    }


def _source_signature(src: dict[str, Any]) -> str:
    """Pick the best identifying field for dedup."""
    for k in ("query", "title", "url", "channel", "playlist"):
        v = src.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return json.dumps(src, ensure_ascii=False, sort_keys=True)


__all__ = [
    "append_sources_to_topic",
    "create_topic",
    "delete_topic",
    "list_topics",
    "rename_topic",
    "sync_chroma_topics_to_catalog",
]
