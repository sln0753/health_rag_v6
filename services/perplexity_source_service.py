# health_rag_v6/services/perplexity_source_service.py
# Map Perplexity Search hits → custom_topics.json source entries.

"""
services.perplexity_source_service
==================================

Turns Perplexity Search API results into collector-ready source dicts
(``web``, ``youtube``, plus optional ``pubmed``/``core``/``arxiv`` queries).

Used by the dashboard Topics tab (plan + append) with ``engine=perplexity``.

Multi-query strategy (up to ``max_queries`` calls × 20 hits each):
1. Primary topic query
2. Subtopic suffixes (review, trials, mechanisms)
3. ``site:pubmed.ncbi.nlm.nih.gov`` / ``site:arxiv.org`` variants
"""

from __future__ import annotations

import re
from typing import Any, Callable
from urllib.parse import urlparse

import bootstrap  # noqa: F401

from adapters import perplexity_adapter
from services.autonomous_collect import topic_key_from_query

SearchFn = Callable[..., list[dict[str, Any]]]

PERPLEXITY_MAX_RESULTS = 20  # hard API cap per request
DEFAULT_MAX_QUERIES = 5

_YOUTUBE_HOSTS = ("youtube.com", "youtu.be", "m.youtube.com")
_ARXIV_HOSTS = ("arxiv.org",)
_PUBMED_RE = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", re.I)
_PMID_RE = re.compile(r"^\d{5,9}$")

_SUBTOPIC_SUFFIXES = (
    "systematic review",
    "clinical trial meta-analysis",
    "mechanism pathophysiology",
)


def _normalize_url(url: str) -> str:
    u = (url or "").strip()
    if u and not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u


def _primary_query(topic_name: str, search_query: str) -> str:
    parts = [p.strip() for p in (topic_name, search_query) if p and p.strip()]
    return " ".join(dict.fromkeys(parts))


def build_search_queries(
    search_query: str,
    *,
    topic_name: str = "",
    max_queries: int = DEFAULT_MAX_QUERIES,
) -> list[str]:
    """Build diverse Perplexity queries for one topic (deduped, capped)."""
    primary = _primary_query(topic_name, search_query)
    if not primary:
        return []

    cap = max(1, min(int(max_queries), 8))
    out: list[str] = [primary]

    for suffix in _SUBTOPIC_SUFFIXES:
        if len(out) >= cap:
            break
        out.append(f"{primary} {suffix}")

    for extra in (
        f"site:pubmed.ncbi.nlm.nih.gov {primary}",
        f"site:arxiv.org {primary}",
        f"site:semanticscholar.org {primary}",
    ):
        if len(out) >= cap:
            break
        out.append(extra)

    return list(dict.fromkeys(out))[:cap]


def url_hit_to_source(url: str, title: str) -> dict[str, Any] | None:
    """Convert a single search hit into a ``custom_topics`` source entry."""
    url = _normalize_url(url)
    if not url:
        return None
    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return None
    name = (title or url)[:120]

    if any(h in host for h in _YOUTUBE_HOSTS):
        return {"type": "youtube", "url": url, "name": name, "max_videos": 1}

    pmid = _PMID_RE.search(url)
    if pmid:
        return {
            "type": "pubmed",
            "query": pmid.group(1),
            "limit": 1,
            "name": name,
            "url": url,
        }

    if "pubmed.ncbi.nlm.nih.gov" in host:
        m = _PUBMED_RE.search(url)
        if m:
            return {
                "type": "pubmed",
                "query": m.group(1),
                "limit": 1,
                "name": name,
                "url": url,
            }

    if any(h in host for h in _ARXIV_HOSTS):
        return {"type": "web", "url": url, "name": name}

    return {"type": "web", "url": url, "name": name}


def _query_sources(english_query: str) -> list[dict[str, Any]]:
    q = (english_query or "").strip()
    if not q or len(q) < 4:
        return []
    return [
        {"type": "pubmed", "query": q, "limit": 10},
        {"type": "core", "query": q, "limit": 15},
        {"type": "arxiv", "query": q, "limit": 10},
        {"type": "semantic_scholar", "query": q, "limit": 10},
    ]


def _source_signature(src: dict[str, Any]) -> str:
    return (src.get("url") or src.get("query") or "").strip().lower()


def _collect_url_sources(
    queries: list[str],
    *,
    max_results: int,
    search_fn: SearchFn,
) -> list[dict[str, Any]]:
    """Run multiple Perplexity searches and merge URL hits."""
    per_query = max(1, min(int(max_results), PERPLEXITY_MAX_RESULTS))
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()

    for q in queries:
        hits = search_fn(q, max_results=per_query)
        for hit in hits:
            src = url_hit_to_source(str(hit.get("url") or ""), str(hit.get("title") or ""))
            if not src:
                continue
            sig = _source_signature(src)
            if not sig or sig in seen:
                continue
            seen.add(sig)
            sources.append(src)
    return sources


def search_sources_for_topic(
    search_query: str,
    *,
    topic_name: str = "",
    max_results: int = PERPLEXITY_MAX_RESULTS,
    max_queries: int = DEFAULT_MAX_QUERIES,
    include_query_sources: bool = True,
    search_fn: SearchFn | None = None,
) -> list[dict[str, Any]]:
    """Discover sources via multiple Perplexity Search calls."""
    combined = _primary_query(topic_name, search_query)
    if not combined:
        return []

    runner = search_fn or perplexity_adapter.search
    queries = build_search_queries(
        search_query,
        topic_name=topic_name,
        max_queries=max_queries,
    )
    sources = _collect_url_sources(queries, max_results=max_results, search_fn=runner)

    if include_query_sources:
        sources.extend(_query_sources(combined))
    return sources


def plan_topic_via_perplexity(
    topic_key: str,
    search_query: str,
    *,
    max_results: int = PERPLEXITY_MAX_RESULTS,
    max_queries: int = DEFAULT_MAX_QUERIES,
    search_fn: SearchFn | None = None,
) -> dict[str, Any]:
    """Build a full topic plan dict from Perplexity search (no LLM)."""
    key = (topic_key or "").strip() or topic_key_from_query(search_query)
    sources = search_sources_for_topic(
        search_query,
        topic_name=search_query,
        max_results=max_results,
        max_queries=max_queries,
        include_query_sources=True,
        search_fn=search_fn,
    )
    return {
        "key": key,
        "name_ru": (search_query or key).strip(),
        "emoji": "🔍",
        "sources": sources,
        "perplexity_queries": build_search_queries(
            search_query,
            topic_name=search_query,
            max_queries=max_queries,
        ),
    }


def append_sources_via_perplexity(
    topic_key: str,
    topic_name: str,
    search_query: str,
    *,
    max_results: int = PERPLEXITY_MAX_RESULTS,
    max_queries: int = DEFAULT_MAX_QUERIES,
    search_fn: SearchFn | None = None,
) -> list[dict[str, Any]]:
    """Extra sources for an existing topic (URLs only, no duplicate query batch)."""
    _ = topic_key
    return search_sources_for_topic(
        search_query,
        topic_name=topic_name,
        max_results=max_results,
        max_queries=max_queries,
        include_query_sources=False,
        search_fn=search_fn,
    )
