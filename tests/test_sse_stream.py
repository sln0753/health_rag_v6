# health_rag_v6/tests/test_sse_stream.py
# Smoke tests for /api/chat/stream SSE endpoint via FastAPI TestClient.

import json

import pytest
from fastapi.testclient import TestClient

import server_v6
from models.tool_result import ToolResult


@pytest.fixture
def client() -> TestClient:
    return TestClient(server_v6.app)


def _parse_sse_payloads(body: str) -> list[dict]:
    """Parse `data: ...` chunks from a captured SSE response."""
    events: list[dict] = []
    for line in body.splitlines():
        if line.startswith("data:"):
            payload = line[5:].strip()
            if not payload:
                continue
            try:
                events.append(json.loads(payload))
            except json.JSONDecodeError:
                pass
    return events


def test_chat_stream_rejects_empty_message(client: TestClient):
    resp = client.post("/api/chat/stream", json={"message": ""})
    assert resp.status_code == 400


def test_chat_stream_emits_mode_start_step_final(monkeypatch, client: TestClient):
    """The full event sequence ends with a `final` event."""

    def fake_stream_turn(message, **kwargs):  # noqa: ARG001
        yield {"type": "start", "user_message": message}
        yield {
            "type": "step",
            "index": 0,
            "assistant_content": "",
            "tool_calls": ["list_topics"],
        }
        yield {
            "type": "tool",
            "name": "list_topics",
            "ok": True,
            "text_preview": "1 topic",
        }
        yield {"type": "final", "answer": "готово", "stopped_reason": "final"}

    monkeypatch.setattr("server_v6.stream_turn", fake_stream_turn)

    resp = client.post(
        "/api/chat/stream",
        json={"message": "темы в базе?"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse_payloads(resp.text)
    assert events[0]["type"] == "mode"
    assert events[0]["mode"] == "tool"  # keyword "темы" → tool
    types = [e["type"] for e in events]
    assert "start" in types
    assert "step" in types
    assert "tool" in types
    assert types[-1] == "final"


def test_chat_stream_propagates_planner_error(monkeypatch, client: TestClient):
    """Planner exceptions are surfaced as a final `error` event, no 500."""

    def boom(message, **kwargs):  # noqa: ARG001
        raise RuntimeError("planner blew up")
        yield  # pragma: no cover

    monkeypatch.setattr("server_v6.stream_turn", boom)

    resp = client.post("/api/chat/stream", json={"message": "boom"})
    assert resp.status_code == 200
    events = _parse_sse_payloads(resp.text)
    assert any(e["type"] == "error" and "planner blew up" in e.get("error", "") for e in events)


def test_planner_stream_turn_via_real_loop(monkeypatch):
    """End-to-end planner.stream_turn with stubbed LLM + ToolResult."""

    from orchestrator.planner import stream_turn

    sequence = iter([
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "1",
                    "function": {"name": "get_status", "arguments": "{}"},
                }
            ],
        },
        {"role": "assistant", "content": "ok", "tool_calls": []},
    ])

    def fake_llm(messages, tools):  # noqa: ARG001
        return next(sequence)

    def fake_execute(name, args):  # noqa: ARG001
        return ToolResult(ok=True, text="status text", data={"db_chunks": 1})

    events = list(stream_turn("status", llm_fn=fake_llm, execute_fn=fake_execute))
    final = [e for e in events if e["type"] == "final"][-1]
    assert final["answer"] == "ok"
    tool_events = [e for e in events if e["type"] == "tool"]
    assert tool_events and tool_events[0]["name"] == "get_status"
