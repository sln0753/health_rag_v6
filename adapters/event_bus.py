# health_rag_v6/adapters/event_bus.py
# Async pub/sub for SSE streams (collect/youtube/transcribe/graph/iterative).

"""
adapters.event_bus
==================

Tiny pub/sub layer used by every long-running v6 service that needs to
stream progress events to the dashboard. One bus per channel keeps the
shared semantics of the legacy ``api/server.py`` (``data: {msg, level,
done, error, ts}`` lines) without forcing the services to know anything
about HTTP.

Public surface
--------------
- :class:`EventBus` — register/unregister subscribers and publish events.
- :func:`make_event` — convenience to build a payload matching the
  legacy dashboard contract.
- :func:`sse_generator` — async generator yielding ``data: …\\n\\n``
  lines for ``StreamingResponse``.

Each channel name (``collect``, ``youtube``, …) gets its own
:class:`EventBus` instance via :func:`get_bus`. Subscribers receive
events that arrived **after** they subscribed; a small replay log of
the last ``replay_size`` events is also delivered on subscribe so a
dashboard tab that just opened can catch up to a running operation.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator


def make_event(
    msg: str,
    *,
    level: str = "info",
    done: bool = False,
    error: bool = False,
    **extra: Any,
) -> dict[str, Any]:
    """Build a dashboard-compatible event payload."""
    payload: dict[str, Any] = {
        "msg": msg,
        "level": level,
        "done": bool(done),
        "error": bool(error),
        "ts": datetime.now().strftime("%H:%M:%S"),
    }
    if extra:
        payload.update(extra)
    return payload


@dataclass
class EventBus:
    """Per-channel async pub/sub with a small replay buffer."""

    name: str
    replay_size: int = 200
    _subscribers: list[asyncio.Queue] = field(default_factory=list)
    _replay: list[dict[str, Any]] = field(default_factory=list)
    _last_payload: dict[str, Any] | None = None

    def publish(self, event: dict[str, Any]) -> None:
        """Append to replay buffer and broadcast to all subscribers."""
        self._last_payload = event
        self._replay.append(event)
        if len(self._replay) > self.replay_size:
            self._replay = self._replay[-self.replay_size :]
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                continue

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1024)
        for old in self._replay:
            try:
                queue.put_nowait(old)
            except asyncio.QueueFull:
                break
        self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        if queue in self._subscribers:
            self._subscribers.remove(queue)

    def replay(self) -> list[dict[str, Any]]:
        return list(self._replay)

    def last(self) -> dict[str, Any] | None:
        return self._last_payload

    def clear(self) -> None:
        self._replay = []
        self._last_payload = None


_BUSES: dict[str, EventBus] = {}


def get_bus(name: str, *, replay_size: int = 200) -> EventBus:
    """Return (or create) the bus for ``name``."""
    if name not in _BUSES:
        _BUSES[name] = EventBus(name=name, replay_size=replay_size)
    return _BUSES[name]


async def sse_generator(
    bus: EventBus,
    *,
    timeout: int = 600,
    stop_on_done: bool = True,
) -> AsyncIterator[str]:
    """Yield ``data: …\\n\\n`` strings for FastAPI ``StreamingResponse``.

    The generator unsubscribes when ``stop_on_done`` is true and a
    ``done`` event has been received, or when ``timeout`` seconds pass
    without any traffic.
    """
    queue = bus.subscribe()
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                yield "event: ping\ndata: {}\n\n"
                continue
            yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            if stop_on_done and event.get("done"):
                return
    finally:
        bus.unsubscribe(queue)


__all__ = ["EventBus", "get_bus", "make_event", "sse_generator"]
