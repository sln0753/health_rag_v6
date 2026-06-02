# health_rag_v6/tests/test_v6_client.py
# Unit tests for bot.v6_client using fake http callables (no real network).

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from bot.v6_client import V6Client


@dataclass
class _FakeResponse:
    status_code: int = 200
    json_payload: Any = None
    text: str = ""
    lines: list[str] = field(default_factory=list)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        if self.json_payload is None:
            raise ValueError("no json")
        return self.json_payload

    def iter_lines(self, decode_unicode: bool = True):
        for line in self.lines:
            yield line

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: Any) -> None:
        return None


def _fake_get_factory(response: _FakeResponse):
    captured: dict[str, Any] = {}

    def _get(url: str, **kwargs: Any) -> _FakeResponse:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return response

    return _get, captured


def _fake_post_factory(response: _FakeResponse):
    captured: dict[str, Any] = {}

    def _post(url: str, **kwargs: Any) -> _FakeResponse:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return response

    return _post, captured


def test_fetch_status_returns_json_body():
    response = _FakeResponse(status_code=200, json_payload={"ok": True, "v6": {"port": 8006}})
    fake_get, captured = _fake_get_factory(response)
    client = V6Client(base_url="http://x:8006", http_get=fake_get)
    data = client.fetch_status()
    assert data == {"ok": True, "v6": {"port": 8006}}
    assert captured["url"] == "http://x:8006/api/status"


def test_fetch_status_raises_on_http_error():
    response = _FakeResponse(status_code=500)
    fake_get, _ = _fake_get_factory(response)
    client = V6Client(base_url="http://x", http_get=fake_get)
    with pytest.raises(RuntimeError):
        client.fetch_status()


def test_chat_once_attaches_session_id_and_returns_json():
    response = _FakeResponse(
        status_code=200,
        json_payload={"answer": "hi", "sufficient": True},
    )
    fake_post, captured = _fake_post_factory(response)
    client = V6Client(base_url="http://x", http_post=fake_post)
    body = client.chat_once("hello", session_id="abc")
    assert body["answer"] == "hi"
    assert body["status_code"] == 200
    assert captured["kwargs"]["json"] == {"message": "hello", "session_id": "abc"}
    assert captured["url"] == "http://x/api/chat"


def test_chat_once_falls_back_to_text_on_non_json():
    class _Bad(_FakeResponse):
        def json(self) -> Any:
            raise ValueError("no json")

    fake_post, _ = _fake_post_factory(_Bad(status_code=502, text="upstream"))
    client = V6Client(base_url="http://x", http_post=fake_post)
    body = client.chat_once("hi")
    assert body == {"answer": "upstream", "status_code": 502}


def test_stream_chat_parses_sse_data_lines_and_stops_on_final():
    sse_lines = [
        "data: " + json.dumps({"type": "mode", "mode": "answer"}),
        "",
        "garbage line",
        "data:",
        "data: not json",
        "data: " + json.dumps({"type": "final", "answer": "done"}),
        "data: " + json.dumps({"type": "after_final"}),
    ]
    response = _FakeResponse(status_code=200, lines=sse_lines)
    fake_post, captured = _fake_post_factory(response)
    client = V6Client(base_url="http://x", http_post=fake_post)
    events = list(client.stream_chat("hi", session_id="s1"))
    types = [e.get("type") for e in events]
    assert types == ["mode", "final"]
    assert captured["url"] == "http://x/api/chat/stream"
    assert captured["kwargs"]["json"] == {"message": "hi", "session_id": "s1"}
    assert captured["kwargs"]["stream"] is True


def test_create_draft_passes_kwargs_as_json():
    response = _FakeResponse(status_code=200, json_payload={"ok": True, "draft": {"id": "d1"}})
    fake_post, captured = _fake_post_factory(response)
    client = V6Client(base_url="http://x", http_post=fake_post)
    body = client.create_draft(text="hello", topic="vemp", tags=["a"])
    assert body == {"ok": True, "draft": {"id": "d1"}}
    assert captured["kwargs"]["json"] == {"text": "hello", "topic": "vemp", "tags": ["a"]}


def test_review_publish_export_paths():
    response = _FakeResponse(status_code=200, json_payload={"ok": True})
    fake_post, captured = _fake_post_factory(response)
    client = V6Client(base_url="http://x", http_post=fake_post)
    client.review_draft("d1", reviewer="alice")
    assert captured["url"] == "http://x/api/draft/d1/review"
    assert captured["kwargs"]["json"] == {"reviewer": "alice"}

    client.publish_draft("d1", obsidian=False)
    assert captured["url"] == "http://x/api/draft/d1/publish"
    assert captured["kwargs"]["json"] == {"obsidian": False}

    client.export_pdf("d1")
    assert captured["url"] == "http://x/api/draft/d1/export"
