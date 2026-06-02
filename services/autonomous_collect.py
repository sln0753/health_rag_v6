# health_rag_v6/services/autonomous_collect.py
# Plan → augment custom_topics.json → run collect_articles (+ optional YouTube).

"""
services.autonomous_collect
===========================

Ports v5.1's ``collect_topic_autonomous`` flow:

1. Resolve a search query from the topic key + optional user description
   (``custom_topics.json`` catalog provides the fallback display name).
2. If the topic is missing or thinly sourced in ``custom_topics.json``,
   ask the LLM (via ``adapters.llm_adapter``) for a plan and merge the
   sources into the catalog. A deterministic fallback plan covers the
   path where the LLM is unavailable.
3. Optionally add YouTube URLs via ``services.youtube_service.ensure_youtube_in_plan``.
4. Delegate to :func:`services.collect_service.collect_articles` for the
   actual collection, then optionally :func:`services.youtube_service.collect_youtube`
   for the YouTube path.

The function is dependency-injectable so unit tests can run without LLM,
yt-dlp, or ChromaDB.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable

import bootstrap  # noqa: F401 — shared path

from adapters import llm_adapter, status_adapter
from adapters.collect_adapter import COLLECT_SOURCES_ALL
from prompts.topic_planner import (
    APPEND_SOURCES_PROMPT,
    APPEND_SOURCES_SYSTEM,
    TOPIC_PLANNER_PROMPT,
    TOPIC_PLANNER_SYSTEM,
)
from services import collect_service, youtube_service


CompleteFn = Callable[..., str]
CollectFn = Callable[..., dict[str, Any]]
YoutubeFn = Callable[..., dict[str, Any]]
SearchFn = Callable[[str, int], list[tuple[str, str]]]


def _writeable_topics_file() -> Path:
    from app_core.data_paths import custom_topics_path

    return custom_topics_path()


def _humanize(topic_key: str) -> str:
    return topic_key.replace("_", " ").strip() or topic_key


def _read_topics_file(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _write_topics_file(path: Path, data: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def topic_search_query(topic_key: str, query: str | None = None) -> str:
    """Pick the best display query for ``topic_key`` (LLM prompt + YouTube search)."""
    q = (query or "").strip()
    if q:
        return q
    catalog = status_adapter.load_topics_catalog()
    info = catalog.get(topic_key, {})
    name = (info.get("name_ru") or info.get("name") or "").strip()
    if name and name != topic_key:
        return name
    return _humanize(topic_key)


def topic_key_from_query(query: str) -> str:
    """Derive a snake_case topic key from a free-text description."""
    base = re.sub(r"[^\w]+", "_", (query or "").strip().lower(), flags=re.UNICODE)
    base = re.sub(r"_+", "_", base).strip("_")
    return base[:80] or "new_topic"


def _minimal_fallback_plan(topic_key: str, search_query: str) -> dict[str, Any]:
    q = search_query
    return {
        "key": topic_key,
        "name_ru": search_query,
        "emoji": "🔬",
        "sources": [
            {"type": "core", "query": q, "limit": 20},
            {"type": "pubmed", "query": q, "limit": 10},
            {"type": "wikipedia", "query": q, "lang": "en", "limit": 5},
            {"type": "wikipedia", "query": q, "lang": "ru", "limit": 5},
            {"type": "semantic_scholar", "query": q, "limit": 10},
            {"type": "arxiv", "query": q, "limit": 10},
            {"type": "web", "query": q, "limit": 5},
        ],
    }


def _strip_json_fences(text: str) -> str:
    """Extract a JSON object from a fenced or noisy LLM response."""
    if not text:
        return ""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    return match.group(0) if match else ""


def plan_topic_via_llm(
    topic_key: str,
    search_query: str,
    *,
    complete_fn: CompleteFn | None = None,
    model: str | None = None,
) -> dict[str, Any] | None:
    """Ask the LLM for a structured source plan. Returns ``None`` on failure."""
    runner = complete_fn or llm_adapter.complete
    prompt = TOPIC_PLANNER_PROMPT.format(query=search_query, topic_key=topic_key)
    try:
        raw = runner(
            TOPIC_PLANNER_SYSTEM,
            prompt,
            model=model,
            temperature=0.2,
            max_tokens=2048,
        )
    except Exception:
        return None
    candidate = _strip_json_fences(raw or "")
    if not candidate:
        return None
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        return None
    return data


def append_sources_via_llm(
    topic_key: str,
    topic_name: str,
    search_query: str,
    *,
    complete_fn: CompleteFn | None = None,
    model: str | None = None,
) -> list[dict[str, Any]]:
    """Ask the LLM for extra sources to merge into an existing topic."""
    runner = complete_fn or llm_adapter.complete
    prompt = APPEND_SOURCES_PROMPT.format(
        topic_name=topic_name or _humanize(topic_key),
        query=search_query or topic_name or topic_key,
    )
    try:
        raw = runner(
            APPEND_SOURCES_SYSTEM,
            prompt,
            model=model,
            temperature=0.2,
            max_tokens=6000,
        )
    except Exception:
        return []
    candidate = _strip_json_fences(raw or "")
    if not candidate:
        return []
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    sources = data.get("sources")
    if not isinstance(sources, list):
        return []
    out: list[dict[str, Any]] = []
    for src in sources:
        if isinstance(src, dict) and src.get("type") != "youtube":
            out.append(src)
    return out


def merge_topic_plan(
    topic_key: str,
    plan: dict[str, Any],
    *,
    path: Path | None = None,
) -> dict[str, Any]:
    """Merge a plan into ``custom_topics.json`` (returns the updated topic record)."""
    target_path = path or _writeable_topics_file()
    catalog = _read_topics_file(target_path)
    name_ru = (plan.get("name_ru") or _humanize(topic_key)).strip()
    emoji = plan.get("emoji") or ""
    new_sources = [s for s in (plan.get("sources") or []) if isinstance(s, dict)]

    if topic_key in catalog:
        existing = catalog[topic_key].get("sources", []) or []
        seen: set[tuple[str, str]] = set()
        merged: list[dict[str, Any]] = []
        for src in list(existing) + new_sources:
            stype = (src.get("type") or "").strip()
            key = (
                stype,
                (
                    src.get("query")
                    or src.get("url")
                    or json.dumps(src.get("repos", ""), sort_keys=True)
                    or ""
                ).strip(),
            )
            if key in seen:
                continue
            seen.add(key)
            merged.append(src)
        catalog[topic_key]["name_ru"] = name_ru
        if emoji:
            catalog[topic_key]["emoji"] = emoji
        catalog[topic_key]["sources"] = merged
    else:
        catalog[topic_key] = {
            "name_ru": name_ru,
            "emoji": emoji,
            "sources": new_sources,
        }

    _write_topics_file(target_path, catalog)
    return catalog[topic_key]


def ensure_topic_plan(
    topic_key: str,
    query: str | None = None,
    *,
    include_youtube: bool = True,
    replan: bool = False,
    complete_fn: CompleteFn | None = None,
    model: str | None = None,
    search_fn: SearchFn | None = None,
) -> list[str]:
    """LLM-plan + optional YouTube auto-discovery. Returns log lines."""
    lines: list[str] = []
    search_query = topic_search_query(topic_key, query)
    path = _writeable_topics_file()
    catalog = _read_topics_file(path)
    record = catalog.get(topic_key) or {}
    source_count = len(record.get("sources", []) or [])
    need_plan = replan or topic_key not in catalog or source_count < 5

    if need_plan:
        lines.append(f"📋 Планирование источников: «{search_query}»")
        plan = plan_topic_via_llm(
            topic_key,
            search_query,
            complete_fn=complete_fn,
            model=model,
        )
        if plan is None:
            lines.append("  ⚠️ LLM-план недоступен — использую минимальный fallback.")
            plan = _minimal_fallback_plan(topic_key, search_query)
        merged = merge_topic_plan(topic_key, plan, path=path)
        lines.append(f"  План сохранён: {len(merged.get('sources', []))} источников.")
    else:
        lines.append(f"📋 План «{topic_key}» уже существует ({source_count} источников).")

    if include_youtube:
        has_yt = any(
            (s.get("type") == "youtube" and (s.get("url") or "").strip())
            for s in (_read_topics_file(path).get(topic_key, {}).get("sources") or [])
        )
        if not has_yt:
            lines.append(f"🔍 Автопоиск YouTube: «{search_query}»")
            try:
                added = youtube_service.ensure_youtube_in_plan(
                    topic_key,
                    search_query,
                    max_videos=5,
                    search_fn=search_fn,
                )
            except Exception as exc:
                added = 0
                lines.append(f"  ⚠️ yt-dlp недоступен: {exc}")
            if added:
                lines.append(f"  YouTube: добавлено {added} видео.")
            else:
                lines.append("  YouTube: ничего не добавлено (yt-dlp не вернул результатов).")

    return lines


def collect_topic_autonomous(
    *,
    topic: str,
    query: str | None = None,
    sources: list[str] | None = None,
    include_youtube: bool = True,
    max_per_query: int = 10,
    max_videos: int = 5,
    replan: bool = False,
    complete_fn: CompleteFn | None = None,
    collect_fn: CollectFn | None = None,
    youtube_fn: YoutubeFn | None = None,
    search_fn: SearchFn | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Autonomous plan → collect cycle.

    Returns a structured dict::

        {
          "ok":            bool,
          "topic":         str,
          "plan_log":      list[str],
          "collect":       <dict from collect_service.collect_articles>,
          "youtube":       <dict from youtube_service.collect_youtube> | None,
          "errors":        list[str],
          "summary":       str,
        }
    """
    topic_key = (topic or "").strip()
    if not topic_key:
        return {
            "ok": False,
            "topic": "",
            "plan_log": [],
            "collect": None,
            "youtube": None,
            "errors": ["topic_required"],
            "summary": "Ошибка: укажите topic (ключ темы из list_topics).",
        }

    plan_log = ensure_topic_plan(
        topic_key,
        query,
        include_youtube=include_youtube,
        replan=replan,
        complete_fn=complete_fn,
        model=model,
        search_fn=search_fn,
    )

    if sources is None:
        sources = [s for s in COLLECT_SOURCES_ALL if s != "youtube"]
        if include_youtube:
            sources = list(sources) + ["youtube"]

    article_sources = [s for s in sources if s != "youtube"]
    collect = (collect_fn or collect_service.collect_articles)(
        topics=[topic_key],
        max_per_query=max_per_query,
        sources=article_sources,
    )

    youtube_result: dict[str, Any] | None = None
    if include_youtube and "youtube" in sources:
        youtube_result = (youtube_fn or youtube_service.collect_youtube)(
            topics=[topic_key],
            max_videos=max_videos,
            search_fn=search_fn,
        )

    summary_bits = [collect.get("summary", "")] if isinstance(collect, dict) else []
    if isinstance(youtube_result, dict):
        summary_bits.append(youtube_result.get("summary", ""))
    summary = " | ".join([s for s in summary_bits if s]) or f"Автономный сбор «{topic_key}» завершён."

    errors: list[str] = []
    if isinstance(collect, dict):
        errors.extend(collect.get("errors") or [])
    if isinstance(youtube_result, dict):
        errors.extend(youtube_result.get("errors") or [])

    return {
        "ok": bool((collect or {}).get("ok")),
        "topic": topic_key,
        "plan_log": plan_log,
        "collect": collect,
        "youtube": youtube_result,
        "errors": errors,
        "summary": summary,
    }
