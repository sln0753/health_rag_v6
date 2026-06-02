#!/usr/bin/env python3
# health_rag_v6/scripts/export_youtube_channel_plan.py
# Export all public YouTube channel videos into custom_topics.json via Data API v3.

"""
Usage (from health_rag_v6/, venv active, YOUTUBE_API_KEY in .env):

  .venv/bin/python scripts/export_youtube_channel_plan.py \\
    --channel https://www.youtube.com/c/systeemtheories \\
    --topic andrey_fursov \\
    --name "Андрей Фурсов — YouTube" \\
    --save

  # preview only:
  .venv/bin/python scripts/export_youtube_channel_plan.py \\
    --channel @systeemtheories --topic andrey_fursov --dry-run

Modes:
  per_video (default) — one youtube source per video (best for incremental Whisper collect)
  channel             — single channel URL source with max_videos = count
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))

# Load .env before adapter reads keys
_env = ROOT / ".env"
if _env.is_file():
    for line in _env.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, _, v = s.partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and not os.environ.get(k):
            os.environ[k] = v

import bootstrap  # noqa: E402,F401

from adapters.youtube_api_adapter import (  # noqa: E402
    YouTubeApiError,
    api_key,
    list_channel_videos,
    resolve_channel_id,
    videos_to_topic_sources,
)


def _topics_path() -> Path:
    from app_core.data_paths import custom_topics_path

    return custom_topics_path()


def _source_key(src: dict) -> str:
    return ((src.get("url") or src.get("query") or "")).strip().lower()


def merge_topic_plan(
    *,
    path: Path,
    topic_key: str,
    name_ru: str,
    emoji: str,
    new_sources: list[dict],
    replace: bool,
) -> dict:
    catalog: dict = {}
    if path.exists():
        try:
            catalog = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            catalog = {}
    record = catalog.setdefault(
        topic_key,
        {"name_ru": name_ru, "emoji": emoji, "sources": []},
    )
    record["name_ru"] = name_ru
    record["emoji"] = emoji
    existing = record.get("sources") or []
    if replace:
        merged = list(new_sources)
        added = len(new_sources)
    else:
        seen = {_source_key(s) for s in existing if isinstance(s, dict)}
        merged = list(existing)
        added = 0
        for src in new_sources:
            sig = _source_key(src)
            if not sig or sig in seen:
                continue
            merged.append(src)
            seen.add(sig)
            added += 1
        record["sources"] = merged
    if replace:
        record["sources"] = merged
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "path": str(path),
        "topic_key": topic_key,
        "total_sources": len(record["sources"]),
        "added": added,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export YouTube channel → custom_topics.json")
    parser.add_argument(
        "--channel",
        required=True,
        help="Channel URL, @handle, or UC… id (e.g. https://www.youtube.com/c/systeemtheories)",
    )
    parser.add_argument("--topic", required=True, help="Topic key in custom_topics.json")
    parser.add_argument("--name", default="", help="Display name (name_ru)")
    parser.add_argument("--emoji", default="📺")
    parser.add_argument(
        "--mode",
        choices=("per_video", "channel"),
        default="per_video",
        help="per_video: one source per video; channel: single channel URL",
    )
    parser.add_argument("--max", type=int, default=0, help="Limit videos (0 = all)")
    parser.add_argument("--dry-run", action="store_true", help="Print summary only")
    parser.add_argument("--save", action="store_true", help="Write custom_topics.json")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace all youtube sources on topic (default: merge/dedupe)",
    )
    parser.add_argument("--topics-file", default="", help="Override CUSTOM_TOPICS_FILE")
    args = parser.parse_args()

    if not api_key():
        print("❌ YOUTUBE_API_KEY не задан. Добавьте в health_rag_v6/.env")
        return 1

    try:
        channel_id, channel_title = resolve_channel_id(args.channel)
        cap = args.max if args.max > 0 else None
        videos = list_channel_videos(args.channel, max_videos=cap)
    except YouTubeApiError as exc:
        print(f"❌ YouTube API: {exc}")
        return 1

    name_ru = (args.name or channel_title or args.topic.replace("_", " ")).strip()
    sources = videos_to_topic_sources(
        videos,
        mode=args.mode,
        channel_url=args.channel if args.mode == "channel" else "",
    )

    print(f"Канал: {channel_title} ({channel_id})")
    print(f"Видео найдено: {len(videos)}")
    print(f"Режим: {args.mode} → источников в плане: {len(sources)}")
    if videos[:3]:
        print("Примеры:")
        for v in videos[:3]:
            print(f"  • {v['published_at'][:10]}  {v['title'][:70]}")
        if len(videos) > 3:
            print(f"  … ещё {len(videos) - 3}")

    if args.dry_run and not args.save:
        print("\n(dry-run — файл не изменён; добавьте --save для записи)")
        return 0

    if not args.save:
        print("\nДобавьте --save для записи в custom_topics.json")
        return 0

    path = Path(args.topics_file).expanduser() if args.topics_file else _topics_path()
    result = merge_topic_plan(
        path=path,
        topic_key=args.topic,
        name_ru=name_ru,
        emoji=args.emoji,
        new_sources=sources,
        replace=args.replace,
    )
    print(f"\n✅ Записано: {result['path']}")
    print(f"   Тема: {result['topic_key']}")
    print(f"   Источников в теме: {result['total_sources']} (+{result['added']} новых)")
    print("\nДальше: dashboard → YouTube → тема → lang=ru → max videos → ▶ Запустить сбор")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
