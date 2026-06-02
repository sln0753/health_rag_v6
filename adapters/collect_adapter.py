# health_rag_v6/adapters/collect_adapter.py
# Collect helpers: source constants + lightweight local runner for tests.

"""
adapters.collect_adapter
========================

Constants and a minimal local runner used in unit tests.
Production collect on v6 goes through ``services.collect_engine.run_full_collect``
(direct ``api.server.run_collect_job`` — all sources, no HTTP to :8003).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import bootstrap  # noqa: F401 — shared path
import requests

from adapters.sse_reader import read_sse_stream

COLLECT_SOURCES_ALL: tuple[str, ...] = (
    "core", "pubmed", "wikipedia", "semantic_scholar", "arxiv", "web",
    "openalex", "europe_pmc", "biorxiv", "doaj", "econpapers", "nber",
    "habr", "github", "huggingface", "paperswithcode", "youtube",
)
COLLECT_SOURCES_LOCAL: frozenset[str] = frozenset({"core", "pubmed", "wikipedia"})
DEFAULT_COLLECT_SOURCES: tuple[str, ...] = (
    "core", "pubmed", "wikipedia", "semantic_scholar", "arxiv", "web",
)

_TIMEOUT_SHORT = 30
_TIMEOUT_STREAM = 600
_PING_TTL = 30.0


@dataclass
class _PingCache:
    ts: float = 0.0
    ok: bool = False
    err: str = ""


_PING = _PingCache()


def _rag_server_url() -> str:
    return os.getenv("RAG_SERVER_URL", "").rstrip("/")


def ping_rag_server(*, force: bool = False) -> tuple[bool, str]:
    """Return ``(reachable, error_text)``; cached for 30s to avoid spam."""
    url = _rag_server_url()
    if not url:
        return False, "RAG_SERVER_URL is not set"
    now = time.time()
    if not force and now - _PING.ts < _PING_TTL:
        return _PING.ok, _PING.err
    try:
        r = requests.get(f"{url}/api/status", timeout=2)
        r.raise_for_status()
        _PING.ts = now
        _PING.ok = True
        _PING.err = ""
        return True, ""
    except Exception as exc:  # pragma: no cover — network branch
        _PING.ts = now
        _PING.ok = False
        _PING.err = str(exc)
        return False, str(exc)


def reset_ping_cache() -> None:
    """Test helper: force the next ``ping_rag_server`` to hit the network."""
    _PING.ts = 0.0
    _PING.ok = False
    _PING.err = ""


@dataclass
class CollectOutcome:
    """Aggregated result of a collect run."""

    mode: str  # "api" | "local" | "skipped"
    messages: list[str] = field(default_factory=list)
    summary: str = ""
    error: str = ""
    added_chunks: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "messages": list(self.messages),
            "summary": self.summary,
            "error": self.error,
            "added_chunks": self.added_chunks,
            "added": self.added_chunks,
        }


def collect_via_api(
    payload: dict[str, Any],
    *,
    post_path: str = "/api/collect",
    stream_path: str = "/api/collect/stream",
    job_label: str = "Сбор",
    timeout_short: int = _TIMEOUT_SHORT,
    timeout_stream: int = _TIMEOUT_STREAM,
    on_progress: Callable[[str], None] | None = None,
) -> CollectOutcome | None:
    """Try the optional legacy RAG server. Returns ``None`` if unreachable."""
    url = _rag_server_url()
    if not url:
        return None
    ok, _ = ping_rag_server()
    if not ok:
        return None
    try:
        r = requests.post(f"{url}{post_path}", json=payload, timeout=timeout_short)
        r.raise_for_status()
    except Exception as exc:  # pragma: no cover — network branch
        return CollectOutcome(mode="api", error=str(exc))

    msgs = read_sse_stream(
        f"{url}{stream_path}",
        timeout=timeout_stream,
        on_message=on_progress,
    )
    summary = (
        f"{job_label} завершён. {msgs[-1]}"
        if msgs
        else f"{job_label} завершён без сообщений."
    )
    return CollectOutcome(mode="api", messages=msgs, summary=summary)


def collect_local(
    *,
    topics: list[str] | None,
    pubmed_queries: list[str] | None,
    core_queries: list[str] | None,
    wiki_queries: list[tuple[str, str]] | None,
    max_per_query: int,
    sources: list[str],
    default_topic: str | None = None,
    ingestion_agent: Any | None = None,
    collectors: dict[str, Any] | None = None,
    progress_fn: Callable[[str], None] | None = None,
) -> CollectOutcome:
    """Direct in-process collection via ``collectors.*`` + ``IngestionAgent``.

    Args:
        topics, pubmed_queries, core_queries, wiki_queries: input batches.
        max_per_query: per-query cap.
        sources: subset of ``COLLECT_SOURCES_LOCAL`` to actually run.
        default_topic: topic tag for ingested chunks.
        ingestion_agent: optional injected agent (tests stub this).
        collectors: optional pre-built collector instances
            (``{"pubmed": ..., "wikipedia": ..., "core": ...}``); defaults
            instantiate from the shared ``collectors`` package.

    Returns:
        :class:`CollectOutcome` (``mode = "local"``).
    """
    topic_keys = list(topics or [])
    default_topic = default_topic or (topic_keys[0] if len(topic_keys) == 1 else "general")
    sources = list(sources or [])
    queries = list(pubmed_queries or [])
    core_q = list(core_queries or [])
    wiki_q = list(wiki_queries or [])

    if collectors is None:
        collectors = _build_default_collectors(sources)
    if ingestion_agent is None:
        ingestion_agent = _build_default_agent()

    messages: list[str] = []
    total_chunks = 0

    def _emit(line: str) -> None:
        messages.append(line)
        if progress_fn is not None:
            try:
                progress_fn(line)
            except Exception:
                pass

    if "core" in sources and core_q and "core" in collectors:
        for q in core_q:
            _emit(f"CORE «{q}» (до {max_per_query})")
            papers = collectors["core"].search(q, max_results=max_per_query, topic=default_topic)
            _emit(f"  → найдено: {len(papers)}")
            for p in papers:
                result = ingestion_agent.ingest_raw(
                    text=p.get("text", ""),
                    title=p.get("title", ""),
                    source="core",
                    topic=default_topic,
                    url=p.get("url", ""),
                    extra=p.get("extra", {}),
                )
                if not getattr(result, "skipped", False):
                    total_chunks += getattr(result, "chunks_added", 0)
                    _emit(
                        f"  + {(p.get('title') or '')[:70]} (+{getattr(result, 'chunks_added', 0)} чанков)"
                    )

    if "pubmed" in sources and queries and "pubmed" in collectors:
        seen_pmids: set[str] = set()
        for q in queries:
            _emit(f"PubMed «{q}» (до {max_per_query})")
            pmids = collectors["pubmed"].search_pmids(q, max_per_query)
            new_articles: list[Any] = []
            for pmid in pmids:
                if pmid in seen_pmids:
                    continue
                seen_pmids.add(pmid)
                art = collectors["pubmed"].fetch_article(pmid)
                if art is not None:
                    art.topic = default_topic
                    new_articles.append(art)
            _emit(f"  → PMID: {len(pmids)}")
            for art in new_articles:
                result = ingestion_agent.ingest_pubmed(art)
                if not getattr(result, "skipped", False):
                    total_chunks += getattr(result, "chunks_added", 0)
                    _emit(
                        f"  + {(art.title or '')[:70]} (+{getattr(result, 'chunks_added', 0)} чанков)"
                    )

    if "wikipedia" in sources and wiki_q and "wikipedia" in collectors:
        for q, lang in wiki_q:
            _emit(f"Wikipedia [{lang}] «{q}»")
            arts = collectors["wikipedia"].search_and_collect(q, lang=lang, limit=max_per_query)
            for art in arts:
                art.topic = default_topic
                result = ingestion_agent.ingest_wikipedia(art)
                if not getattr(result, "skipped", False):
                    total_chunks += getattr(result, "chunks_added", 0)
                    _emit(
                        f"  + {(art.title or '')[:70]} (+{getattr(result, 'chunks_added', 0)} чанков)"
                    )

    if not queries and not wiki_q and not core_q:
        return CollectOutcome(
            mode="skipped",
            summary="Не найдено запросов для сбора (ни pubmed_queries, ни core_queries, ни wiki_queries).",
        )

    return CollectOutcome(
        mode="local",
        messages=messages,
        summary=f"Локальный сбор завершён. Добавлено чанков: {total_chunks}",
        added_chunks=total_chunks,
    )


def _build_default_collectors(sources: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "pubmed" in sources:
        from collectors.pubmed_collector import PubMedCollector

        out["pubmed"] = PubMedCollector(delay=0.8)
    if "wikipedia" in sources:
        from collectors.wikipedia_collector import WikipediaCollector

        out["wikipedia"] = WikipediaCollector(delay=0.5)
    if "core" in sources:
        from collectors.core_collector import CoreCollector

        out["core"] = CoreCollector(delay=0.5)
    return out


def _build_default_agent() -> Any:
    from agents.ingestion_agent import IngestionAgent

    return IngestionAgent(extract_triples=False)
