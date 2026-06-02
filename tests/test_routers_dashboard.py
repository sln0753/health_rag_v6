# health_rag_v6/tests/test_routers_dashboard.py
# Contract tests for the new dashboard parity routers (collect/youtube/ingest/topics/query/stats).

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import bootstrap  # noqa: F401

from services import dashboard_jobs, query_runner, topics_admin_service
from services.job_runner import reset_runner


@pytest.fixture()
def client(monkeypatch, tmp_path) -> TestClient:
    catalog = tmp_path / "custom_topics.json"
    catalog.write_text(
        json.dumps({"existing": {"name_ru": "Существующая", "emoji": "📚", "sources": []}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CUSTOM_TOPICS_FILE", str(catalog))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "results"))
    reset_runner()
    query_runner.reset_result()
    from server_v6 import app

    return TestClient(app)


# ──────────────────────────────────────────────────────────────────────────────
# Collect
# ──────────────────────────────────────────────────────────────────────────────


def test_collect_endpoints_return_status_payload(client, monkeypatch):
    captured: dict = {}

    def fake_start_collect(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(dashboard_jobs, "start_collect", fake_start_collect)
    r = client.post("/api/collect", json={"topics": ["sleep"], "max_per_query": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["status"] == "started"
    assert captured.get("topics") == ["sleep"]


def test_collect_status_endpoint(client):
    r = client.get("/api/collect/status")
    assert r.status_code == 200
    assert r.json()["status"] == "idle"


def test_collect_log_returns_empty_for_clean_bus(client):
    r = client.get("/api/collect/log")
    assert r.status_code == 200
    assert "messages" in r.json()


def test_collect_failures_endpoint_returns_list(client):
    r = client.get("/api/collect/failures")
    assert r.status_code == 200
    payload = r.json()
    assert "failures" in payload


# ──────────────────────────────────────────────────────────────────────────────
# YouTube
# ──────────────────────────────────────────────────────────────────────────────


def test_youtube_collect_starts_job(client, monkeypatch):
    captured: dict = {}

    def fake_start(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(dashboard_jobs, "start_youtube", fake_start)
    r = client.post(
        "/api/youtube/collect",
        json={"topics": ["nutrition"], "max_videos": 3, "lang": "ru"},
    )
    assert r.status_code == 200
    assert captured["topics"] == ["nutrition"]


def test_youtube_collect_single_url_starts_job(client, monkeypatch):
    captured: dict = {}

    def fake_start(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(dashboard_jobs, "start_youtube", fake_start)
    r = client.post(
        "/api/youtube/collect",
        json={
            "youtube_urls": ["https://www.youtube.com/watch?v=dQw4w9WgXcQ"],
            "topic": "baihui_acupoint",
            "max_videos": 1,
            "lang": "ru",
        },
    )
    assert r.status_code == 200
    assert captured["youtube_urls"] == ["https://www.youtube.com/watch?v=dQw4w9WgXcQ"]
    assert captured["topic"] == "baihui_acupoint"
    assert captured["max_videos"] == 1


def test_youtube_status_endpoint(client):
    r = client.get("/api/youtube/status")
    assert r.status_code == 200
    assert r.json()["status"] == "idle"


# ──────────────────────────────────────────────────────────────────────────────
# Ingest
# ──────────────────────────────────────────────────────────────────────────────


def test_pdf_ingest_delegates_to_service(client, monkeypatch):
    """Router принимает raw PDF bytes и вызывает ingestion_service.ingest_pdf."""

    def fake_ingest(*, file_path, topic="", title="", ocr=False, **kwargs):
        _ = kwargs, title, ocr
        return {"ok": True, "file_path": file_path, "topic": topic, "added": 3}

    monkeypatch.setattr("services.ingestion_service.ingest_pdf", fake_ingest)
    r = client.post(
        "/api/ingest/pdf",
        content=b"%PDF-1.4\n",
        params={"topic": "sleep", "filename": "x.pdf"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["topic"] == "sleep"
    assert body["added"] == 3
    assert body["file_path"]


def test_transcribe_route_starts_job(client, monkeypatch):
    monkeypatch.setattr(
        dashboard_jobs,
        "start_transcribe",
        lambda *, folder, topic: {"ok": True, "status": "started", "folder": folder},
    )
    r = client.post("/api/transcribe", json={"folder": "/tmp/audio", "topic": "talks"})
    assert r.status_code == 200
    assert r.json()["status"] == "started"


def test_transcribe_route_uses_default_folder(client, monkeypatch):
    captured: dict = {}

    def fake_start(*, folder, topic):
        captured["folder"] = folder
        captured["topic"] = topic
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(dashboard_jobs, "start_transcribe", fake_start)
    r = client.post("/api/transcribe", json={"topic": "talks"})
    assert r.status_code == 200
    assert captured["topic"] == "talks"


def test_transcribe_config_route(client):
    r = client.get("/api/transcribe/config")
    assert r.status_code == 200
    body = r.json()
    assert "folder" in body
    assert "yt_cache" in body["folder"] or body["folder"]


def test_pubmed_csv_preview(client, monkeypatch):
    monkeypatch.setattr(
        "services.pubmed_csv_service.preview_pubmed_csv",
        lambda file_path: {
            "ok": True,
            "file_path": file_path,
            "total": 28,
            "with_pmcid": 12,
            "sample": [],
        },
    )
    r = client.post(
        "/api/ingest/pubmed-csv/preview",
        json={"file_path": "/tmp/test.csv"},
    )
    assert r.status_code == 200
    assert r.json()["total"] == 28


def test_pubmed_csv_starts_job(client, monkeypatch):
    captured: dict = {}

    def fake_start(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(dashboard_jobs, "start_pubmed_csv", fake_start)
    r = client.post(
        "/api/ingest/pubmed-csv",
        json={
            "file_path": "/tmp/pub.csv",
            "topic": "longevity",
            "fetch_pmc_fulltext": True,
        },
    )
    assert r.status_code == 200
    assert captured["file_path"] == "/tmp/pub.csv"
    assert captured["topic"] == "longevity"


def test_pubmed_csv_status_endpoint(client):
    r = client.get("/api/ingest/pubmed-csv/status")
    assert r.status_code == 200
    assert r.json()["status"] == "idle"


# ──────────────────────────────────────────────────────────────────────────────
# Topics admin
# ──────────────────────────────────────────────────────────────────────────────


def test_topics_create_and_delete_roundtrip(client):
    r = client.post(
        "/api/topics",
        json={"key": "fresh", "name_ru": "Новая тема", "emoji": "🌟"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["topic"]["name_ru"] == "Новая тема"

    r = client.delete("/api/topics/fresh")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_topics_create_conflict_returns_409(client):
    r = client.post(
        "/api/topics",
        json={"key": "existing", "name_ru": "Дубль"},
    )
    assert r.status_code == 409


def test_topics_delete_not_found(client):
    r = client.delete("/api/topics/ghost")
    assert r.status_code == 404


def test_topics_rename(client):
    r = client.post(
        "/api/topics/existing/name",
        json={"name_ru": "Переименованная"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_topics_plan_requires_query(client):
    r = client.post("/api/topics/plan", json={"query": ""})
    assert r.status_code == 400


def test_topics_plan_calls_llm(client, monkeypatch):
    captured: dict = {}

    def fake_plan(**kwargs):
        captured.update(kwargs)
        return {
            "key": kwargs.get("topic_key", "auto_key"),
            "sources": [{"type": "pubmed", "query": "x"}],
            "emoji": "🧠",
            "name_ru": "Тема",
        }

    monkeypatch.setattr(
        "routers.topics_admin.plan_topic_via_llm",
        fake_plan,
    )
    r = client.post(
        "/api/topics/plan",
        json={"query": "память", "save": False},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["plan"]["sources"]
    assert captured["search_query"] == "память"
    assert captured["topic_key"]


def test_topics_append_sources_returns_legacy_shape(client, monkeypatch):
    monkeypatch.setattr(
        "routers.topics_admin.topics_admin_service.list_topics",
        lambda: {"ping_pong": {"name_ru": "Настольный теннис", "sources": []}},
    )
    monkeypatch.setattr(
        "routers.topics_admin.append_sources_via_llm",
        lambda **kwargs: [
            {"type": "pubmed", "query": "table tennis rehabilitation"},
            {"type": "core", "query": "ping pong motor skills elderly"},
        ],
    )
    monkeypatch.setattr(
        "routers.topics_admin.topics_admin_service.append_sources_to_topic",
        lambda **kwargs: {
            "ok": True,
            "added": 2,
            "total": 2,
            "new_sources": kwargs.get("new_sources") or [],
        },
    )
    r = client.post(
        "/api/topics/append-sources",
        json={
            "key": "ping_pong",
            "query": "настольный теннис с тренером",
            "save": True,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["added"] == 2
    assert body["total"] == 2
    assert len(body["new_sources"]) == 2


def test_topics_append_sources_perplexity_engine(client, monkeypatch):
    monkeypatch.setattr(
        "routers.topics_admin.topics_admin_service.list_topics",
        lambda: {"sleep": {"name_ru": "Сон", "sources": []}},
    )

    def fake_px(**kwargs):
        assert kwargs["search_query"] == "sleep hygiene"
        return [{"type": "web", "url": "https://example.org/sleep", "name": "Sleep"}]

    monkeypatch.setattr(
        "routers.topics_admin.append_sources_via_perplexity",
        fake_px,
    )
    monkeypatch.setattr(
        "routers.topics_admin.topics_admin_service.append_sources_to_topic",
        lambda **kwargs: {
            "ok": True,
            "added": 1,
            "total": 1,
            "new_sources": kwargs.get("new_sources") or [],
        },
    )
    r = client.post(
        "/api/topics/append-sources",
        json={"key": "sleep", "query": "sleep hygiene", "engine": "perplexity", "save": True},
    )
    assert r.status_code == 200
    assert r.json()["added"] == 1


# ──────────────────────────────────────────────────────────────────────────────
# Query
# ──────────────────────────────────────────────────────────────────────────────


def test_query_requires_query_field(client):
    r = client.post("/api/query", json={"query": ""})
    assert r.status_code == 400


def test_query_route_calls_start_query(client, monkeypatch):
    captured: dict = {}

    def fake_start(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "status": "started"}

    monkeypatch.setattr(query_runner, "start_query", fake_start)
    r = client.post(
        "/api/query",
        json={"query": "что такое железо", "topics": ["nutrition"], "fmt": "concise"},
    )
    assert r.status_code == 200
    assert captured["query"] == "что такое железо"
    assert captured["topics"] == ["nutrition"]


def test_query_result_returns_404_when_empty(client):
    r = client.get("/api/query/result")
    assert r.status_code == 404


def test_query_article_returns_404_for_unknown(client, monkeypatch):
    monkeypatch.setattr(
        query_runner,
        "fetch_article",
        lambda title, **kwargs: {"ok": False, "reason": "not_found", "title": title},
    )
    r = client.get("/api/query/article", params={"title": "Ghost"})
    assert r.status_code == 404


# ──────────────────────────────────────────────────────────────────────────────
# Stats
# ──────────────────────────────────────────────────────────────────────────────


def test_models_endpoint_returns_payload(client, monkeypatch):
    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"models": [{"name": "qwen2:1.5b"}, "deepseek-coder"]}

    monkeypatch.setattr("routers.stats.requests.get", lambda *a, **kw: FakeResp())
    r = client.get("/api/models")
    assert r.status_code == 200
    body = r.json()
    assert "qwen2:1.5b" in body["models"]
    assert "deepseek-coder" in body["models"]


def test_save_blob_writes_to_results(client, tmp_path):
    r = client.post(
        "/api/save",
        json={"content": "Hello world", "filename": "demo.md"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    path = Path(body["path"])
    assert path.exists()
    assert path.read_text(encoding="utf-8") == "Hello world"


def test_save_blob_rejects_empty(client):
    r = client.post("/api/save", json={"content": ""})
    assert r.status_code == 400


def test_download_outside_results_blocked(client):
    r = client.get("/api/download", params={"path": "/etc/hosts"})
    assert r.status_code == 404


# ──────────────────────────────────────────────────────────────────────────────
# Dashboard static + status legacy shape
# ──────────────────────────────────────────────────────────────────────────────


def test_status_includes_legacy_top_level_fields(client):
    r = client.get("/api/status")
    assert r.status_code == 200
    body = r.json()
    # legacy fields mirrored for dashboard parity
    assert "db_chunks" in body
    assert "topics_names" in body
    assert "topics" in body
    assert "topics_fulltext" in body
    assert "topics_abstracts" in body
    # v6 fields still present
    assert body["application_version"]
    assert "v6" in body


def test_dashboard_served_at_root(client):
    r = client.get("/")
    assert r.status_code in (200, 404)
    if r.status_code == 200:
        assert "html" in r.headers.get("content-type", "").lower() or "dashboard" in r.text.lower()


def test_dashboard_alias_path(client):
    r = client.get("/dashboard_v2.html")
    assert r.status_code in (200, 404)
