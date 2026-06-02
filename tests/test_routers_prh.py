# health_rag_v6/tests/test_routers_prh.py
# Contract tests for the PR-H routers (graph, monitor, iterative, utils, process).

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import bootstrap  # noqa: F401

from services import (
    graph_service,
    iterative_rag_service,
    monitor_service,
    process_control,
    utils_service,
)
from services.job_runner import reset_runner


@pytest.fixture()
def client(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "results"))
    reset_runner()
    iterative_rag_service.reset_state()
    monitor_service.clear_history()
    process_control.reset_for_tests()
    from server_v6 import app

    return TestClient(app)


# ──────────────────────────────────────────────────────────────────────────────
# Graph
# ──────────────────────────────────────────────────────────────────────────────


def test_graph_stats_endpoint(client, monkeypatch):
    monkeypatch.setattr(graph_service, "stats", lambda: {"nodes": 7, "edges": 5, "communities": 1})
    r = client.get("/api/graph/stats")
    assert r.status_code == 200
    assert r.json()["nodes"] == 7


def test_graph_build_starts_job(client, monkeypatch):
    captured: dict = {}

    def fake_start(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(graph_service, "start_build", fake_start)
    r = client.post(
        "/api/graph/build",
        json={"topic": "nutrition", "mode": "rebuild", "communities": True, "hypergraph": False},
    )
    assert r.status_code == 200
    assert captured["topic"] == "nutrition"
    assert captured["mode"] == "rebuild"


def test_graph_schema_list_returns_list(client, monkeypatch):
    monkeypatch.setattr(graph_service, "list_schemas", lambda: {"schemas": ["sleep", "memory"]})
    r = client.get("/api/graph/schema/list")
    assert r.status_code == 200
    assert r.json()["schemas"] == ["sleep", "memory"]


def test_graph_schema_generate(client, monkeypatch):
    monkeypatch.setattr(
        graph_service,
        "generate_schema",
        lambda **kw: {"ok": True, "topic": kw["topic"], "entity_types": ["A"]},
    )
    r = client.post("/api/graph/schema/generate", json={"topic": "sleep"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["entity_types"] == ["A"]


def test_graph_stop_endpoint(client, monkeypatch):
    monkeypatch.setattr(graph_service, "stop_build", lambda: {"ok": True, "status": "stopping"})
    r = client.post("/api/graph/stop")
    assert r.status_code == 200
    assert r.json()["status"] == "stopping"


# ──────────────────────────────────────────────────────────────────────────────
# Monitor
# ──────────────────────────────────────────────────────────────────────────────


def test_monitor_query_history_returns_records(client):
    monitor_service.record_query({"query": "q1"})
    r = client.get("/api/monitor/query-history")
    assert r.status_code == 200
    body = r.json()
    assert len(body["history"]) == 1


def test_monitor_query_history_clear(client):
    monitor_service.record_query({"query": "q1"})
    r = client.post("/api/monitor/query-history/clear")
    assert r.status_code == 200
    assert r.json()["cleared"] == 1


def test_monitor_entities_endpoint(client, monkeypatch):
    monkeypatch.setattr(
        monitor_service,
        "entities",
        lambda **kw: {"entities": [{"name": "vitamin D", "degree": 7}], "total": 1, "types": []},
    )
    r = client.get("/api/monitor/entities", params={"type": "metabolite", "limit": 10})
    assert r.status_code == 200
    assert r.json()["entities"][0]["name"] == "vitamin D"


def test_monitor_graph_data_endpoint(client, monkeypatch):
    monkeypatch.setattr(
        monitor_service,
        "graph_data",
        lambda **kw: {"nodes": [], "edges": [], "stats": {"total_nodes": 0}},
    )
    r = client.get("/api/monitor/graph-data", params={"max_nodes": 20})
    assert r.status_code == 200


# ──────────────────────────────────────────────────────────────────────────────
# Iterative
# ──────────────────────────────────────────────────────────────────────────────


def test_iterative_start_requires_query(client):
    r = client.post("/api/iterative/start", json={"query": ""})
    assert r.status_code == 400


def test_iterative_start_calls_service(client, monkeypatch):
    captured: dict = {}

    def fake(**kw):
        captured.update(kw)
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(iterative_rag_service, "start", fake)
    r = client.post(
        "/api/iterative/start",
        json={"query": "питание и сон", "topic": "sleep", "sources": ["pubmed"]},
    )
    assert r.status_code == 200
    assert captured["query"] == "питание и сон"


def test_iterative_select_passes_through(client):
    r = client.post("/api/iterative/select", json={"questions": ["q1?", "q2?"]})
    assert r.status_code == 200
    assert r.json()["selected"] == 2


def test_iterative_status_endpoint(client):
    r = client.get("/api/iterative/status")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "idle"
    assert body["iteration"] == 0


def test_iterative_stop_endpoint(client):
    r = client.post("/api/iterative/stop")
    assert r.status_code == 200
    assert r.json()["status"] == "stopping"


# ──────────────────────────────────────────────────────────────────────────────
# Utils
# ──────────────────────────────────────────────────────────────────────────────


def test_retag_endpoint_400_when_doc_id_missing(client):
    r = client.post("/api/retag", json={"doc_id": "", "topic": "x"})
    assert r.status_code == 400


def test_retag_endpoint_404_when_not_found(client, monkeypatch):
    monkeypatch.setattr(
        utils_service,
        "retag_chunks",
        lambda **kw: {"ok": False, "reason": "doc_not_found", "doc_id": kw["doc_id"]},
    )
    r = client.post("/api/retag", json={"doc_id": "ghost", "topic": "t"})
    assert r.status_code == 404


def test_retag_endpoint_happy(client, monkeypatch):
    monkeypatch.setattr(
        utils_service,
        "retag_chunks",
        lambda **kw: {"ok": True, "doc_id": kw["doc_id"], "topic": kw["topic"], "chunks_updated": 3},
    )
    r = client.post("/api/retag", json={"doc_id": "d1", "topic": "sleep"})
    assert r.status_code == 200
    assert r.json()["chunks_updated"] == 3


def test_dedup_endpoint(client, monkeypatch):
    monkeypatch.setattr(
        utils_service,
        "dedup_chunks",
        lambda topic=None: {
            "ok": True,
            "removed_docs": 2,
            "removed_chunks": 14,
            "duplicates": [],
            "topic": topic,
        },
    )
    r = client.post("/api/dedup", json={"topic": "sleep"})
    assert r.status_code == 200
    body = r.json()
    assert body["removed_docs"] == 2
    assert body["topic"] == "sleep"


def test_debug_last_error_endpoint(client):
    utils_service.record_error("test err", source="t")
    r = client.get("/api/debug/last_error")
    assert r.status_code == 200
    assert any(e.get("message") == "test err" for e in r.json()["errors"])


# ──────────────────────────────────────────────────────────────────────────────
# Process (Telegram)
# ──────────────────────────────────────────────────────────────────────────────


def test_telegram_status_initial(client):
    r = client.get("/api/telegram/status")
    assert r.status_code == 200
    assert r.json()["status"] == "stopped"


def test_telegram_stop_when_not_running(client):
    r = client.post("/api/telegram/stop")
    assert r.status_code == 404


def test_telegram_send_file_400_when_token_missing(client, monkeypatch, tmp_path):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    r = client.post("/api/telegram/send_file", json={"path": str(tmp_path / "x.md")})
    assert r.status_code == 400


def test_telegram_start_404_when_script_missing(client, monkeypatch, tmp_path):
    monkeypatch.setattr(process_control, "_bot_script", lambda: tmp_path / "ghost.py")
    r = client.post("/api/telegram/start")
    assert r.status_code == 404
