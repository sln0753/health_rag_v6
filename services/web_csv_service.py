# health_rag_v6/services/web_csv_service.py
# Ingest title/url CSV exports into ChromaDB via WebCollector.

"""
services.web_csv_service
========================

Reads a CSV with ``title,url`` (and optional region/year), scrapes pages,
ingests via :class:`agents.ingestion_agent.IngestionAgent`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import bootstrap  # noqa: F401

ProgressFn = Callable[[str], None]
StopFn = Callable[[], bool]


def preview_web_csv(file_path: str) -> dict[str, Any]:
    from collectors.web_csv_collector import parse_web_url_csv

    path = Path(file_path).expanduser()
    if not path.exists():
        return _error(f"Файл не найден: {path}")
    if path.suffix.lower() != ".csv":
        return _error(f"Ожидается .csv: {path}")
    try:
        rows = parse_web_url_csv(path)
    except ValueError as exc:
        return _error(str(exc))
    except Exception as exc:
        return _error(f"Ошибка чтения CSV: {exc}")

    sample = [
        {"title": r.title[:100], "url": r.url[:120], "year": r.year, "region": r.region}
        for r in rows[:8]
    ]
    return {
        "ok": True,
        "file_path": str(path),
        "total": len(rows),
        "sample": sample,
    }


def ingest_web_csv(
    *,
    file_path: str,
    topic: str = "",
    extract_toc: bool = True,
    progress_fn: ProgressFn | None = None,
    should_stop: StopFn | None = None,
) -> dict[str, Any]:
    from collectors.web_collector import WebCollector
    from collectors.web_csv_collector import parse_web_url_csv

    path = Path(file_path).expanduser()
    if not path.exists():
        return _error(f"Файл не найден: {path}")

    try:
        rows = parse_web_url_csv(path)
    except ValueError as exc:
        return _error(str(exc))
    except Exception as exc:
        return _error(f"Ошибка чтения CSV: {exc}")

    if not rows:
        return _error("CSV пуст или нет валидных URL")

    topic_key = (topic or "general").strip() or "general"
    from agents.ingestion_agent import IngestionAgent

    agent = IngestionAgent(extract_triples=False, extract_toc=extract_toc)
    web = WebCollector(delay=1.0)

    messages: list[str] = [
        f"Web CSV: {path.name} → тема «{topic_key}» ({len(rows)} URL)",
    ]
    if progress_fn:
        progress_fn(messages[0])

    total_chunks = 0
    ingested = 0
    skipped = 0
    failed = 0
    errors: list[str] = []

    for i, row in enumerate(rows, 1):
        if should_stop and should_stop():
            messages.append("⛔ Остановлено пользователем")
            if progress_fn:
                progress_fn("⛔ Остановлено пользователем")
            break

        head = f"[{i}/{len(rows)}]"
        label = row.title[:55] or row.url[:55]
        if progress_fn:
            progress_fn(f"{head} 🌐 {label}")

        art = web.fetch(row.url, topic=topic_key, name=row.title)
        if not art:
            failed += 1
            err = web.last_error or "нет контента"
            errors.append(f"{row.url}: {err}")
            if progress_fn:
                progress_fn(f"  ⚠ {head}: {err}")
            continue

        extra: dict[str, str] = {}
        if row.year:
            extra["year"] = row.year
        if row.region:
            extra["region"] = row.region

        try:
            result = agent.ingest_raw(
                text=art.text,
                title=art.title or row.title,
                source="web",
                topic=topic_key,
                url=row.url,
                extra=extra,
            )
        except Exception as exc:
            failed += 1
            errors.append(f"{row.url}: {exc}")
            if progress_fn:
                progress_fn(f"  ❌ {head}: ingest {exc}")
            continue

        if getattr(result, "skipped", False):
            skipped += 1
            if progress_fn:
                progress_fn(f"  ⏩ {head}: уже в базе")
        else:
            chunks = getattr(result, "chunks_added", 0)
            total_chunks += chunks
            ingested += 1
            if progress_fn:
                progress_fn(f"  ✅ {head}: +{chunks} чанков ({len(art.text)} симв.)")

    summary = (
        f"Web CSV: добавлено {ingested} страниц ({total_chunks} чанков), "
        f"skip {skipped}, fail {failed} из {len(rows)}"
    )
    messages.append(summary)
    if progress_fn:
        progress_fn(f"✅ {summary}")

    return {
        "ok": ingested > 0 or (skipped > 0 and failed == 0),
        "mode": "local",
        "summary": summary,
        "messages": messages,
        "added_chunks": total_chunks,
        "pages_ingested": ingested,
        "skipped": skipped,
        "failed": failed,
        "total_rows": len(rows),
        "errors": errors,
        "stopped": bool(should_stop and should_stop()),
    }


def _error(message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "mode": "error",
        "summary": message,
        "messages": [],
        "errors": [message],
    }
