# health_rag_v6/bot/v6_client.py
# Lightweight HTTP/SSE client used by the Telegram bot and parity scripts.

"""
bot.v6_client
=============

Thin HTTP client over the v5.1 server (``:8006``). Two purposes:

1. Lets the Telegram bot talk to the server through a stable, typed
   surface that we can mock in tests.
2. Reused by ``scripts/parity_check.py`` and ``cli.py`` so we have one
   correct implementation of SSE parsing for chat streams.

The client speaks only HTTP — it deliberately does not import the
service modules directly. That keeps the bot honest about what it can
actually see from outside the process (same as Telegram users do).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Callable, Iterator

import requests

DEFAULT_BASE_URL = os.getenv("V5_1_SERVER_URL", "http://localhost:8006").rstrip("/")
DEFAULT_STREAM_TIMEOUT = int(os.getenv("V5_STREAM_TIMEOUT", "3600"))


@dataclass
class V6Client:
    """Minimal HTTP/SSE wrapper around the v5.1 modular server."""

    base_url: str = DEFAULT_BASE_URL
    stream_timeout: int = DEFAULT_STREAM_TIMEOUT
    http_get: Callable[..., Any] | None = None
    http_post: Callable[..., Any] | None = None

    def _get(self, path: str, **kwargs: Any) -> Any:
        return (self.http_get or requests.get)(f"{self.base_url}{path}", **kwargs)

    def _post(self, path: str, **kwargs: Any) -> Any:
        return (self.http_post or requests.post)(f"{self.base_url}{path}", **kwargs)

    # ──────────────────────────────────────────────────────────────────
    # status / topics
    # ──────────────────────────────────────────────────────────────────

    def fetch_status(self, *, timeout: int = 60) -> dict[str, Any]:
        resp = self._get("/api/status", timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def fetch_topics(self, *, timeout: int = 60) -> dict[str, Any]:
        resp = self._get("/api/topics", timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    # ──────────────────────────────────────────────────────────────────
    # chat
    # ──────────────────────────────────────────────────────────────────

    def chat_once(
        self,
        message: str,
        *,
        session_id: str | None = None,
        timeout: int = 600,
    ) -> dict[str, Any]:
        """Synchronous ``POST /api/chat`` — returns the JSON body."""
        payload: dict[str, Any] = {"message": message}
        if session_id:
            payload["session_id"] = session_id
        resp = self._post("/api/chat", json=payload, timeout=timeout)
        try:
            body = resp.json()
        except ValueError:
            body = {"answer": resp.text, "status_code": resp.status_code}
        body.setdefault("status_code", resp.status_code)
        return body

    def stream_chat(
        self,
        message: str,
        *,
        session_id: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        """SSE stream over ``POST /api/chat/stream``.

        Yields JSON-decoded event dicts as they arrive. Stops at the
        ``final`` event or when the connection closes.
        """
        payload: dict[str, Any] = {"message": message}
        if session_id:
            payload["session_id"] = session_id
        url = f"{self.base_url}/api/chat/stream"
        with (self.http_post or requests.post)(
            url,
            json=payload,
            stream=True,
            timeout=self.stream_timeout,
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines(decode_unicode=True):
                if not line or not str(line).startswith("data:"):
                    continue
                blob = str(line)[5:].strip()
                if not blob:
                    continue
                try:
                    event = json.loads(blob)
                except json.JSONDecodeError:
                    continue
                yield event
                if event.get("type") == "final":
                    return

    # ──────────────────────────────────────────────────────────────────
    # drafts (PR-E surface)
    # ──────────────────────────────────────────────────────────────────

    def create_draft(self, **kwargs: Any) -> dict[str, Any]:
        resp = self._post("/api/draft", json=kwargs, timeout=60)
        return resp.json()

    def get_draft(self, draft_id: str) -> dict[str, Any]:
        resp = self._get(f"/api/draft/{draft_id}", timeout=60)
        return resp.json()

    def review_draft(self, draft_id: str, *, reviewer: str = "") -> dict[str, Any]:
        resp = self._post(
            f"/api/draft/{draft_id}/review",
            json={"reviewer": reviewer},
            timeout=60,
        )
        return resp.json()

    def publish_draft(self, draft_id: str, *, obsidian: bool = True) -> dict[str, Any]:
        resp = self._post(
            f"/api/draft/{draft_id}/publish",
            json={"obsidian": obsidian},
            timeout=120,
        )
        return resp.json()

    def export_pdf(self, draft_id: str) -> dict[str, Any]:
        resp = self._post(f"/api/draft/{draft_id}/export", timeout=300)
        return resp.json()


__all__ = ["DEFAULT_BASE_URL", "DEFAULT_STREAM_TIMEOUT", "V6Client"]
