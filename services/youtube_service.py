# health_rag_v6/services/youtube_service.py
# YouTube collect: yt-dlp search + Whisper transcription → ChromaDB.

"""
services.youtube_service
========================

Wraps the shared ``collectors.youtube_collector.YoutubeCollector`` with
URL resolution and topic-plan lookups. Ported from v5.1
``agent_tools.collect_youtube`` / ``_collect_youtube_local`` /
``_youtube_search_urls`` / ``_youtube_urls_from_topics`` /
``_ensure_youtube_in_plan``.

Two entry points
----------------
- :func:`search_youtube_urls` — ``yt-dlp ytsearch`` to discover videos by
  text query. Returns ``[(url, title), ...]``.
- :func:`collect_youtube` — full pipeline: resolve URLs (from explicit
  list, from ``custom_topics.json``, or via search) → run the collector →
  ingest via ``agents.ingestion_agent``.

External dependencies (``yt-dlp``, ``whisper``) are reached only at the
edges so unit tests can stub via the ``runner_factory`` / ``search_fn``
keyword arguments.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterable

import bootstrap  # noqa: F401 — shared path

from adapters import status_adapter


SearchFn = Callable[[str, int], list[tuple[str, str]]]
RunnerFactory = Callable[..., Any]
ProgressFn = Callable[[str], None]
StopFn = Callable[[], bool]


def _log_message(
    messages: list[str],
    msg: str,
    *,
    progress_fn: ProgressFn | None = None,
) -> None:
    messages.append(msg)
    if progress_fn:
        progress_fn(msg)


def _data_dir() -> Path:
    from app_core.data_paths import rag_data_dir

    return rag_data_dir()


def _read_custom_topics() -> dict[str, dict]:
    from app_core.data_paths import custom_topics_path

    path = custom_topics_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _writeable_topics_file() -> Path:
    from app_core.data_paths import custom_topics_path

    return custom_topics_path()


def search_youtube_urls(
    query: str,
    max_results: int = 5,
    *,
    timeout: int = 120,
) -> list[tuple[str, str]]:
    """Run ``yt-dlp ytsearch`` and return ``[(url, title), ...]``."""
    if not query.strip():
        return []
    cmd = [
        "yt-dlp",
        "--flat-playlist",
        "--print", "%(webpage_url)s\t%(title)s",
        "--playlist-end", str(max_results),
        "--no-warnings",
        "--quiet",
        f"ytsearch{max_results}:{query}",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []
    if result.returncode != 0:
        return []
    out: list[tuple[str, str]] = []
    for line in result.stdout.strip().splitlines():
        if "\t" in line:
            url, title = line.split("\t", 1)
        else:
            url, title = line.strip(), ""
        url = (url or "").strip()
        if url.startswith("http"):
            out.append((url, (title or "").strip()))
    return out[:max_results]


def fetch_youtube_video_meta(url: str, *, timeout: int = 60) -> dict[str, str] | None:
    """Return ``{url, title, video_id}`` for a single YouTube link via yt-dlp."""
    url = (url or "").strip()
    if not url:
        return None
    cmd = [
        "yt-dlp",
        "--flat-playlist",
        "--print", "%(webpage_url)s\t%(title)s\t%(id)s",
        "--playlist-end", "1",
        "--no-warnings",
        "--quiet",
        url,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
    if result.returncode != 0:
        return None
    for line in result.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            vid_url = (parts[0] or url).strip()
            title = (parts[1] or "").strip()
            video_id = (parts[2] if len(parts) > 2 else "").strip()
            if title:
                return {"url": vid_url, "title": title, "video_id": video_id}
        elif line.strip().startswith("http"):
            return {"url": line.strip(), "title": "", "video_id": ""}
    return None


def topic_key_from_video_title(title: str, *, video_id: str = "") -> str:
    """Build a stable topic key from the video title."""
    base = re.sub(r"[^\w\-]+", "_", (title or "").strip().lower(), flags=re.UNICODE)
    base = re.sub(r"_+", "_", base).strip("_")
    if not base:
        base = f"youtube_{video_id}" if video_id else "youtube_video"
    if len(base) > 80:
        base = base[:80].rstrip("_")
    return base


def _unique_topic_key(base: str, catalog: dict[str, dict], video_id: str) -> str:
    if base not in catalog:
        return base
    suffix = video_id or "yt"
    candidate = f"{base}_{suffix}"
    if candidate not in catalog:
        return candidate[:96]
    n = 2
    while f"{candidate}_{n}" in catalog:
        n += 1
    return f"{candidate}_{n}"[:96]


def ensure_topic_for_video(
    topic_key: str,
    title: str,
    url: str,
    *,
    catalog_path: Path | None = None,
) -> None:
    """Register a one-off video topic in ``custom_topics.json`` if missing."""
    path = catalog_path or _writeable_topics_file()
    custom: dict[str, dict] = {}
    if path.exists():
        try:
            custom = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            custom = {}
    if topic_key in custom:
        return
    custom[topic_key] = {
        "name_ru": title,
        "emoji": "📺",
        "sources": [{
            "type": "youtube",
            "url": url,
            "name": title[:80],
            "max_videos": 1,
        }],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(custom, ensure_ascii=False, indent=2), encoding="utf-8")
    status_adapter.invalidate_stats_cache()


def youtube_urls_from_topics(
    topics: Iterable[str],
    *,
    catalog: dict[str, dict] | None = None,
) -> tuple[list[str], list[str]]:
    """Return ``(urls, topics_without_youtube)`` — legacy flat URL list."""
    items, skipped = youtube_items_from_topics(topics, catalog=catalog)
    urls = [it["url"] for it in items if it.get("url")]
    return list(dict.fromkeys(urls)), skipped


def youtube_items_from_topics(
    topics: Iterable[str],
    *,
    catalog: dict[str, dict] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return ``(source_specs, topics_without_youtube)``.

    Each spec: ``{"url", "max_videos"?, "name"?}``.
    """
    cat = catalog if catalog is not None else _read_custom_topics()
    items: list[dict[str, Any]] = []
    skipped: list[str] = []
    seen: set[str] = set()
    for topic_key in topics:
        raw = [
            s for s in cat.get(topic_key, {}).get("sources", []) or []
            if (s.get("type") == "youtube")
        ]
        if not raw:
            skipped.append(topic_key)
            continue
        for src in raw:
            url = (src.get("url") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            spec: dict[str, Any] = {"url": url}
            mv = src.get("max_videos")
            if mv is not None and int(mv) > 0:
                spec["max_videos"] = int(mv)
            name = (src.get("name") or "").strip()
            if name:
                spec["name"] = name
            items.append(spec)
    return items, skipped


def ensure_youtube_in_plan(
    topic_key: str,
    search_query: str,
    *,
    max_videos: int = 5,
    search_fn: SearchFn | None = None,
) -> int:
    """Search YouTube and append discovered urls to ``custom_topics.json``."""
    search = search_fn or search_youtube_urls
    path = _writeable_topics_file()
    custom: dict[str, dict] = {}
    if path.exists():
        try:
            custom = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            custom = {}
    record = custom.setdefault(
        topic_key,
        {"name_ru": topic_key.replace("_", " ").strip(), "emoji": "", "sources": []},
    )
    sources = record.setdefault("sources", [])
    existing = {(s.get("type"), (s.get("url") or "").strip()) for s in sources}
    found = search(search_query, max_videos)
    added = 0
    for url, title in found:
        key = ("youtube", url)
        if key in existing:
            continue
        sources.append({
            "type": "youtube",
            "url": url,
            "name": (title or url)[:80],
            "max_videos": 1,
        })
        existing.add(key)
        added += 1
    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(custom, ensure_ascii=False, indent=2), encoding="utf-8")
    return added


def collect_youtube(
    *,
    topics: list[str] | None = None,
    youtube_urls: list[str] | None = None,
    topic: str = "",
    max_videos: int = 5,
    lang: str = "en",
    runner_factory: RunnerFactory | None = None,
    ingestion_agent: Any | None = None,
    search_fn: SearchFn | None = None,
    catalog: dict[str, dict] | None = None,
    progress_fn: ProgressFn | None = None,
    should_stop: StopFn | None = None,
    meta_fn: Callable[[str], dict[str, str] | None] | None = None,
) -> dict[str, Any]:
    """Top-level YouTube collect orchestration.

    Returns a structured result dict (see module docstring for shape).
    """
    urls = [u.strip() for u in (youtube_urls or []) if u and u.strip()]
    topics_list = [t for t in (topics or []) if isinstance(t, str) and t.strip()]
    target_topic = (topic or "").strip()
    messages: list[str] = []
    errors: list[str] = []

    if urls:
        if not target_topic:
            if len(topics_list) == 1:
                target_topic = topics_list[0]
            elif len(urls) == 1:
                fetch_meta = meta_fn or fetch_youtube_video_meta
                meta = fetch_meta(urls[0])
                title = (meta or {}).get("title", "").strip()
                video_id = (meta or {}).get("video_id", "").strip()
                if not title:
                    return _error(
                        "Не удалось получить название видео (проверьте URL и yt-dlp).",
                        topics_list,
                        urls,
                    )
                cat = catalog if catalog is not None else _read_custom_topics()
                base_key = topic_key_from_video_title(title, video_id=video_id)
                target_topic = _unique_topic_key(base_key, cat, video_id)
                ensure_topic_for_video(target_topic, title, urls[0])
                _log_message(
                    messages,
                    f"📁 Тема из названия: {title} → {target_topic}",
                    progress_fn=progress_fn,
                )
            else:
                return _error(
                    "Укажите topic (ключ темы) или topics=[…] вместе с youtube_urls.",
                    topics_list,
                    urls,
                )
        if progress_fn and len(urls) == 1:
            progress_fn(f"🔗 Видео по URL: {urls[0][:80]}")
        return _run_local_collector(
            urls=urls,
            topic_key=target_topic,
            max_videos=max_videos,
            lang=lang,
            runner_factory=runner_factory,
            ingestion_agent=ingestion_agent,
            progress_fn=progress_fn,
            should_stop=should_stop,
        )

    if not topics_list:
        return _error(
            "Укажите topics (из list_topics) или youtube_urls + topic.",
            topics_list,
            urls,
        )

    plan_items, skipped = youtube_items_from_topics(topics_list, catalog=catalog)
    plan_urls = [it["url"] for it in plan_items]
    if not plan_urls:
        # No videos in the plan — try auto-search for the first topic.
        primary = topics_list[0]
        search_q = target_topic or primary.replace("_", " ").strip()
        _log_message(
            messages,
            f"🔍 Автопоиск YouTube: «{search_q}» (до {max_videos} видео)",
            progress_fn=progress_fn,
        )
        found = (search_fn or search_youtube_urls)(search_q, max_videos)
        if not found:
            return _error(
                f"Для тем {topics_list} нет YouTube-источников; автопоиск не дал результатов.",
                topics_list,
                urls,
            )
        for url, title in found:
            label = (title or url)[:60]
            _log_message(messages, f"  • {label}", progress_fn=progress_fn)
        ensure_youtube_in_plan(primary, search_q, max_videos=max_videos, search_fn=search_fn)
        urls = [u for u, _ in found]
        result = _run_local_collector(
            urls=urls,
            topic_key=primary,
            max_videos=1,
            lang=lang,
            runner_factory=runner_factory,
            ingestion_agent=ingestion_agent,
            progress_fn=progress_fn,
            should_stop=should_stop,
        )
        if skipped:
            result["errors"] = list(result.get("errors", [])) + [
                f"topics_without_youtube:{','.join(skipped)}"
            ]
        return result

    primary = target_topic or topics_list[0]
    cat = catalog if catalog is not None else _read_custom_topics()
    topic_ru = cat.get(primary, {}).get("name_ru", primary.replace("_", " "))
    _log_message(
        messages,
        f"\n📺 [{topic_ru}] — {len(plan_urls)} источников",
        progress_fn=progress_fn,
    )
    result = _run_local_collector(
        source_specs=plan_items,
        topic_key=primary,
        max_videos=max_videos,
        lang=lang,
        runner_factory=runner_factory,
        ingestion_agent=ingestion_agent,
        progress_fn=progress_fn,
        should_stop=should_stop,
    )
    if skipped:
        errors = list(result.get("errors", [])) + [
            f"topics_without_youtube:{','.join(skipped)}"
        ]
        result["errors"] = errors
    return result


def _run_local_collector(
    *,
    urls: list[str] | None = None,
    source_specs: list[dict[str, Any]] | None = None,
    topic_key: str,
    max_videos: int,
    lang: str,
    runner_factory: RunnerFactory | None,
    ingestion_agent: Any | None,
    progress_fn: ProgressFn | None = None,
    should_stop: StopFn | None = None,
) -> dict[str, Any]:
    """Run the shared YoutubeCollector and ingest results via IngestionAgent."""
    specs: list[dict[str, Any]] = list(source_specs or [])
    if not specs and urls:
        specs = [{"url": u.strip()} for u in urls if u and u.strip()]
    clean_specs = [s for s in specs if (s.get("url") or "").strip()]

    if runner_factory is None:
        from collectors.youtube_collector import YoutubeCollector

        runner = YoutubeCollector(
            whisper_model=os.getenv("WHISPER_MODEL", "base"),
            lang=lang,
            output_dir=str(_data_dir() / "yt_cache"),
            max_videos=max_videos,
        )
    else:
        runner = runner_factory(lang=lang, max_videos=max_videos)

    if ingestion_agent is None:
        from agents.ingestion_agent import IngestionAgent

        ingestion_agent = IngestionAgent(extract_triples=False)

    messages: list[str] = []
    total_chunks = 0
    videos_ingested = 0
    failures: list[str] = []
    clean_urls = [(s.get("url") or "").strip() for s in clean_specs]

    for i, spec in enumerate(clean_specs, 1):
        url = (spec.get("url") or "").strip()
        per_max = spec.get("max_videos")
        cap = int(per_max) if per_max else max_videos
        if should_stop and should_stop():
            _log_message(messages, "⛔ Остановлено пользователем", progress_fn=progress_fn)
            return {
                "ok": total_chunks > 0,
                "mode": "local",
                "topic": topic_key,
                "urls": clean_urls,
                "messages": messages,
                "summary": f"Остановлено. Добавлено чанков: {total_chunks}",
                "added_chunks": total_chunks,
                "videos_ingested": videos_ingested,
                "errors": failures,
                "stopped": True,
            }

        _log_message(
            messages,
            f"  📺 [{i}/{len(clean_specs)}] {url[:70]} (до {cap} видео)",
            progress_fn=progress_fn,
        )
        try:
            transcriptions = runner.collect(url, topic=topic_key, max_videos=cap)
        except Exception as exc:
            _log_message(messages, f"    ❌ ошибка: {exc}", progress_fn=progress_fn)
            failures.append(f"{url}: {exc}")
            continue
        if not transcriptions:
            _log_message(
                messages,
                "    ⚠ пусто (нет видео или транскрипция не удалась)",
                progress_fn=progress_fn,
            )
            continue
        for tr in transcriptions:
            result = ingestion_agent.ingest_raw(
                text=getattr(tr, "text", ""),
                title=getattr(tr, "title", ""),
                source="youtube",
                topic=topic_key,
                url=getattr(tr, "url", ""),
                extra={"lang": getattr(tr, "lang", lang), "video_id": getattr(tr, "video_id", "")},
            )
            title = getattr(tr, "title", "")[:55]
            if getattr(result, "skipped", False):
                _log_message(messages, f"    ⏩ {title}", progress_fn=progress_fn)
            else:
                chunks = getattr(result, "chunks_added", 0)
                total_chunks += chunks
                videos_ingested += 1
                _log_message(messages, f"    ✅ {title}", progress_fn=progress_fn)

    return {
        "ok": total_chunks > 0 or not clean_specs,
        "mode": "local",
        "topic": topic_key,
        "urls": clean_urls,
        "messages": messages,
        "summary": f"YouTube-сбор завершён. Добавлено чанков: {total_chunks}",
        "added_chunks": total_chunks,
        "videos_ingested": videos_ingested,
        "errors": failures,
    }


def _error(message: str, topics: list[str], urls: list[str]) -> dict[str, Any]:
    return {
        "ok": False,
        "mode": "error",
        "topic": "",
        "topics": topics,
        "urls": urls,
        "messages": [],
        "summary": message,
        "errors": [message],
    }
