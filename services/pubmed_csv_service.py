# health_rag_v6/services/pubmed_csv_service.py
# Ingest PubMed CSV exports into ChromaDB.

"""
services.pubmed_csv_service
=============================

Reads a PubMed citation-manager CSV, fetches abstracts (and optional PMC
full text), ingests via :class:`agents.ingestion_agent.IngestionAgent`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import bootstrap  # noqa: F401

ProgressFn = Callable[[str], None]
StopFn = Callable[[], bool]


def preview_pubmed_csv(file_path: str) -> dict[str, Any]:
    from collectors.pubmed_csv_collector import parse_pubmed_csv

    path = Path(file_path).expanduser()
    if not path.exists():
        return _error(f"Файл не найден: {path}")
    if path.suffix.lower() != ".csv":
        return _error(f"Ожидается .csv: {path}")
    try:
        rows = parse_pubmed_csv(path)
    except ValueError as exc:
        return _error(str(exc))
    except Exception as exc:
        return _error(f"Ошибка чтения CSV: {exc}")

    with_pmc = sum(1 for r in rows if r.pmcid)
    sample = [
        {
            "pmid": r.pmid,
            "title": r.title[:120],
            "year": r.year,
            "journal": r.journal,
            "pmcid": r.pmcid,
            "doi": r.doi,
        }
        for r in rows[:8]
    ]
    return {
        "ok": True,
        "file_path": str(path),
        "total": len(rows),
        "with_pmcid": with_pmc,
        "sample": sample,
    }


def ingest_pubmed_csv(
    *,
    file_path: str,
    topic: str = "",
    fetch_pmc_fulltext: bool = True,
    progress_fn: ProgressFn | None = None,
    should_stop: StopFn | None = None,
    collector_factory: Callable[..., Any] | None = None,
    ingestion_agent: Any | None = None,
) -> dict[str, Any]:
    from collectors.pubmed_csv_collector import PubMedCsvCollector, parse_pubmed_csv

    path = Path(file_path).expanduser()
    if not path.exists():
        return _error(f"Файл не найден: {path}")

    try:
        rows = parse_pubmed_csv(path)
    except ValueError as exc:
        return _error(str(exc))
    except Exception as exc:
        return _error(f"Ошибка чтения CSV: {exc}")

    if not rows:
        return _error("CSV пуст или нет валидных PMID")

    topic_key = (topic or "general").strip() or "general"
    if collector_factory is None:
        collector = PubMedCsvCollector(fetch_pmc_fulltext=fetch_pmc_fulltext)
    else:
        collector = collector_factory(fetch_pmc_fulltext=fetch_pmc_fulltext)

    if ingestion_agent is None:
        from agents.ingestion_agent import IngestionAgent

        ingestion_agent = IngestionAgent(extract_triples=False)

    messages: list[str] = [
        f"PubMed CSV: {path.name} → тема «{topic_key}» ({len(rows)} статей)",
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

        head = f"[{i}/{len(rows)}] PMID {row.pmid}"
        label = row.title[:55] or row.pmid
        if progress_fn:
            progress_fn(f"{head}: {label}")

        try:
            record = collector.fetch_row(row, topic=topic_key)
        except Exception as exc:
            failed += 1
            errors.append(f"{row.pmid}: {exc}")
            if progress_fn:
                progress_fn(f"  ❌ {head}: {exc}")
            continue

        if not record:
            failed += 1
            if progress_fn:
                progress_fn(f"  ⚠ {head}: нет текста")
            continue

        try:
            result = ingestion_agent.ingest_raw(
                text=record["text"],
                title=record["title"],
                source="pubmed",
                topic=topic_key,
                url=record["url"],
                extra=record.get("extra") or {},
            )
        except Exception as exc:
            failed += 1
            errors.append(f"{row.pmid}: {exc}")
            if progress_fn:
                progress_fn(f"  ❌ {head}: ingest {exc}")
            continue

        if getattr(result, "skipped", False):
            skipped += 1
            if progress_fn:
                progress_fn(f"  ⏩ {head}: дубликат")
        else:
            chunks = getattr(result, "chunks_added", 0)
            total_chunks += chunks
            ingested += 1
            ft = (record.get("extra") or {}).get("has_fulltext") == "True"
            tag = "PMC full" if ft else "abstract"
            if progress_fn:
                progress_fn(f"  ✅ {head}: +{chunks} чанков ({tag})")

    summary = (
        f"PubMed CSV: добавлено {ingested} статей ({total_chunks} чанков), "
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
        "articles_ingested": ingested,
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
