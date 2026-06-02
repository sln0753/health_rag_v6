# health_rag_v6/tests/test_monitor_service.py
# Unit tests for services.monitor_service (in-memory ring buffer).

from __future__ import annotations

import pytest

from services import monitor_service


@pytest.fixture(autouse=True)
def _clear_history():
    monitor_service.clear_history()
    yield
    monitor_service.clear_history()


def test_record_query_appends_record():
    monitor_service.record_query({"query": "q1", "answer": "a1"})
    history = monitor_service.query_history(limit=10)["history"]
    assert len(history) == 1
    assert history[0]["query"] == "q1"
    assert "ts" in history[0]


def test_query_history_limit_truncates():
    for i in range(5):
        monitor_service.record_query({"query": f"q{i}"})
    history = monitor_service.query_history(limit=3)["history"]
    assert len(history) == 3
    assert history[0]["query"] == "q4"


def test_query_history_reversed_chronologically():
    monitor_service.record_query({"query": "first"})
    monitor_service.record_query({"query": "second"})
    history = monitor_service.query_history(limit=10)["history"]
    assert history[0]["query"] == "second"


def test_clear_history_drops_records():
    monitor_service.record_query({"query": "x"})
    res = monitor_service.clear_history()
    assert res["cleared"] == 1
    assert monitor_service.query_history()["history"] == []


def test_record_query_ignores_non_dict():
    monitor_service.record_query("not a dict")  # type: ignore[arg-type]
    assert monitor_service.query_history()["history"] == []
