# health_rag_v6/tests/test_event_bus.py
# Unit tests for adapters.event_bus.

from __future__ import annotations

import asyncio
import json

import pytest

from adapters.event_bus import EventBus, get_bus, make_event, sse_generator


def test_make_event_has_required_fields():
    ev = make_event("hello", level="warn", done=True, extra_field="x")
    assert ev["msg"] == "hello"
    assert ev["level"] == "warn"
    assert ev["done"] is True
    assert ev["error"] is False
    assert "ts" in ev
    assert ev["extra_field"] == "x"


def test_make_event_defaults_to_info_and_not_done():
    ev = make_event("noop")
    assert ev["level"] == "info"
    assert ev["done"] is False
    assert ev["error"] is False


def test_bus_publish_broadcasts_to_subscribers():
    bus = EventBus(name="t", replay_size=10)
    q1 = bus.subscribe()
    q2 = bus.subscribe()
    bus.publish(make_event("a"))
    bus.publish(make_event("b"))
    assert q1.qsize() == 2
    assert q2.qsize() == 2


def test_bus_replays_history_on_subscribe():
    bus = EventBus(name="t", replay_size=10)
    bus.publish(make_event("a"))
    bus.publish(make_event("b"))
    q = bus.subscribe()
    msgs = [q.get_nowait()["msg"] for _ in range(q.qsize())]
    assert msgs == ["a", "b"]


def test_bus_replay_buffer_trimmed():
    bus = EventBus(name="t", replay_size=3)
    for i in range(5):
        bus.publish(make_event(str(i)))
    assert [e["msg"] for e in bus.replay()] == ["2", "3", "4"]


def test_bus_unsubscribe_removes_queue():
    bus = EventBus(name="t")
    q = bus.subscribe()
    bus.unsubscribe(q)
    bus.publish(make_event("x"))
    assert q.qsize() == 0


def test_bus_clear_drops_replay_and_last():
    bus = EventBus(name="t")
    bus.publish(make_event("x"))
    bus.clear()
    assert bus.replay() == []
    assert bus.last() is None


def test_get_bus_returns_same_instance():
    a = get_bus("ch_x")
    b = get_bus("ch_x")
    assert a is b


def test_sse_generator_yields_data_lines():
    bus = EventBus(name="t")
    bus.publish(make_event("hi", done=True))

    async def _collect() -> list[str]:
        out: list[str] = []
        async for chunk in sse_generator(bus, timeout=1, stop_on_done=True):
            out.append(chunk)
            if len(out) >= 1:
                break
        return out

    chunks = asyncio.run(_collect())
    assert chunks[0].startswith("data: ")
    payload = json.loads(chunks[0][len("data: ") :].strip())
    assert payload["msg"] == "hi"
    assert payload["done"] is True


def test_sse_generator_emits_ping_on_timeout():
    bus = EventBus(name="t-empty")

    async def _collect() -> list[str]:
        out: list[str] = []
        gen = sse_generator(bus, timeout=0.01, stop_on_done=False)
        # Pull at most 2 ping frames then break to keep test fast.
        async for chunk in gen:
            out.append(chunk)
            if len(out) >= 2:
                break
        return out

    chunks = asyncio.run(_collect())
    assert all(c.startswith("event: ping") for c in chunks)
