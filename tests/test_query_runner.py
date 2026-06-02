# health_rag_v6/tests/test_query_runner.py
# Unit tests for services.query_runner SSE payload parity.

from __future__ import annotations

from dataclasses import dataclass, field

from adapters.event_bus import get_bus
from models.provenance import Citation
from services import query_runner


@dataclass
class _FakeAnswer:
    text: str = "Ответ [1]."
    sufficient: bool = True
    reason: str = ""
    model: str = "qwen3.5:9b"
    citations: list = field(default_factory=lambda: [
        Citation(num=1, source="pubmed", title="Paper A", url="https://x"),
    ])


def test_start_query_publishes_result_and_sources(monkeypatch):
    query_runner.reset_result()
    bus = get_bus("query")
    bus.clear()
    events: list[dict] = []
    monkeypatch.setattr(bus, "publish", lambda ev: events.append(dict(ev)))
    monkeypatch.setattr(
        query_runner,
        "rag_answer",
        lambda **kwargs: _FakeAnswer(),
    )

    class _FakeRunner:
        def submit(self, _name, target):
            target(type("Slot", (), {"should_stop": lambda self: False})())

    monkeypatch.setattr(query_runner, "get_runner", lambda: _FakeRunner())

    out = query_runner.start_query(query="тест", topics=["baihui_acupoint"])
    assert out["ok"] is True
    done = [e for e in events if e.get("done")]
    assert done, events
    last = done[-1]
    assert last.get("result") == "Ответ [1]."
    assert len(last.get("sources") or []) == 1
    stored = query_runner.get_result()
    assert stored is not None
    assert stored["answer"] == "Ответ [1]."
    assert stored["result"] == "Ответ [1]."


def test_start_query_save_publishes_saved_path(monkeypatch, tmp_path):
    query_runner.reset_result()
    monkeypatch.setenv("QUERY_SAVE_DIR", str(tmp_path))
    monkeypatch.delenv("OBSIDIAN_VAULT", raising=False)
    bus = get_bus("query")
    bus.clear()
    events: list[dict] = []
    monkeypatch.setattr(bus, "publish", lambda ev: events.append(dict(ev)))
    monkeypatch.setattr(
        query_runner,
        "rag_answer",
        lambda **kwargs: _FakeAnswer(text="Сохраняемый ответ."),
    )

    class _FakeRunner:
        def submit(self, _name, target):
            target(type("Slot", (), {"should_stop": lambda self: False})())

    monkeypatch.setattr(query_runner, "get_runner", lambda: _FakeRunner())

    out = query_runner.start_query(query="тест сохранения", topics=["demo"], save=True)
    assert out["ok"] is True
    done = [e for e in events if e.get("done")][-1]
    assert done.get("saved_path")
    assert done.get("saved_name")
    assert "💾" in (done.get("msg") or "")
    stored = query_runner.get_result()
    assert stored is not None
    assert stored.get("saved_path")
