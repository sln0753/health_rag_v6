# health_rag_v6/adapters/sse_reader.py
# Read SSE event streams (collect / youtube / ingest) into plain message lists.

"""
adapters.sse_reader
===================

Tiny helper that turns an HTTP SSE stream (``text/event-stream``) into a
list of message strings. Ported from v5.1's ``_read_sse_stream`` in
``agent_tools.py``.

Two consumers
-------------
- ``adapters.collect_adapter`` — reads ``/api/collect/stream``,
  ``/api/youtube/stream``, ``/api/transcribe/stream`` of an optional
  legacy v3/v4 RAG server (the HTTP fast-path).
- ``server_v6.py`` PR-C streaming endpoint reuses the same parser when
  proxying long-running tool runs to the client.

The parser tolerates blank ``data:`` lines, JSON in any shape, and stops
on ``done=true``, ``status="finished"`` or any ``error`` field.
"""

from __future__ import annotations

import json
from typing import Iterable, Iterator

import requests


def parse_sse_lines(lines: Iterable[str]) -> Iterator[dict]:
    """Yield parsed JSON events from raw SSE ``data:`` lines.

    Non-data lines and unparseable payloads are silently skipped.
    """
    for raw in lines:
        if raw is None:
            continue
        line = raw if isinstance(raw, str) else raw.decode("utf-8", errors="replace")
        if not line or not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload:
            continue
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event


def is_terminal_event(event: dict) -> bool:
    """``True`` when the SSE stream should stop after this event."""
    if event.get("done") is True:
        return True
    if event.get("status") == "finished":
        return True
    if event.get("error"):
        return True
    return False


def extract_message(event: dict) -> str:
    """Best-effort message extraction (mirrors v5.1 behaviour)."""
    for key in ("message", "msg", "text", "log"):
        val = event.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def read_sse_stream(
    url: str,
    *,
    timeout: int = 600,
    on_message: callable | None = None,
) -> list[str]:
    """Connect to ``url``, read SSE events, return collected messages.

    Args:
        url: Full URL of the SSE stream endpoint.
        timeout: Read timeout for the HTTP connection.
        on_message: Optional callback ``fn(message: str)`` invoked for each
            message (useful for progress logging without buffering).

    Returns:
        List of message strings in order they arrived.
    """
    messages: list[str] = []
    with requests.get(url, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        for event in parse_sse_lines(resp.iter_lines(decode_unicode=True)):
            msg = extract_message(event)
            if msg:
                messages.append(msg)
                if on_message is not None:
                    try:
                        on_message(msg)
                    except Exception:
                        pass
            if is_terminal_event(event):
                break
    return messages
