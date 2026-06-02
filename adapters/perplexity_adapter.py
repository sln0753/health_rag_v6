# health_rag_v6/adapters/perplexity_adapter.py
# Perplexity Search API client (structured web results for source discovery).

"""
adapters.perplexity_adapter
===========================

Thin wrapper around ``POST https://api.perplexity.ai/search``.
Used by :mod:`services.perplexity_source_service` to discover real URLs
for ``custom_topics.json`` instead of LLM-hallucinated links.

Env: ``PERPLEXITY_API_KEY`` (required).
"""

from __future__ import annotations

import os
from typing import Any

import requests

_SEARCH_URL = "https://api.perplexity.ai/search"
_DEFAULT_TIMEOUT = 30


class PerplexityError(Exception):
    """Raised when the Search API returns a non-success response."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def api_key() -> str:
    return (os.getenv("PERPLEXITY_API_KEY") or "").strip()


def search(
    query: str,
    *,
    max_results: int = 10,
    api_key_override: str | None = None,
    timeout: int = _DEFAULT_TIMEOUT,
    search_domain_filter: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Run a Perplexity web search and return ``results[]`` items."""
    q = (query or "").strip()
    if not q:
        return []

    key = (api_key_override or api_key()).strip()
    if not key:
        raise PerplexityError(
            "PERPLEXITY_API_KEY is not set",
            status_code=None,
        )

    payload: dict[str, Any] = {
        "query": q,
        "max_results": max(1, min(int(max_results), 20)),
    }
    if search_domain_filter:
        payload["search_domain_filter"] = search_domain_filter[:20]

    try:
        resp = requests.post(
            _SEARCH_URL,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise PerplexityError(str(exc)) from exc

    if resp.status_code == 401:
        raise PerplexityError("Invalid or revoked API key", status_code=401)
    if resp.status_code == 402:
        raise PerplexityError("Billing / credits required", status_code=402)
    if not resp.ok:
        raise PerplexityError(
            resp.text[:400] or f"HTTP {resp.status_code}",
            status_code=resp.status_code,
        )

    data = resp.json()
    results = data.get("results") or []
    if not isinstance(results, list):
        return []
    out: list[dict[str, Any]] = []
    for item in results:
        if isinstance(item, dict) and item.get("url"):
            out.append(item)
    return out
