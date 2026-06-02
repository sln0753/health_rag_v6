# health_rag_v6/tests/test_publish_endpoints.py
# Tests for the FastAPI draft endpoints (PR-E).

import json

import pytest
from fastapi.testclient import TestClient

import server_v6
from adapters.draft_store import DraftStore


@pytest.fixture
def store(monkeypatch, tmp_path) -> DraftStore:
    """Replace the default draft store with a tmp_path-bound one."""
    s = DraftStore(root=tmp_path / "drafts")
    monkeypatch.setattr("services.publish_service.get_default_store", lambda: s)
    # Make publish_note write under tmp_path/results without touching $HOME.
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBSIDIAN_VAULT", raising=False)
    return s


@pytest.fixture
def client() -> TestClient:
    return TestClient(server_v6.app)


def test_post_draft_creates_record(store, client: TestClient):
    resp = client.post(
        "/api/draft",
        json={"text": "Митохондрии [1].", "title": "Note", "topic": "mito"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["draft"]["state"] == "draft"
    assert store.exists(body["draft"]["id"])


def test_post_draft_empty_text_returns_400(store, client: TestClient):
    resp = client.post("/api/draft", json={"text": ""})
    assert resp.status_code == 400
    assert resp.json()["reason"] == "empty_text"


def test_get_draft_404(store, client: TestClient):
    resp = client.get("/api/draft/nope")
    assert resp.status_code == 404
    assert resp.json()["reason"] == "draft_not_found"


def test_get_draft_returns_draft(store, client: TestClient):
    created = client.post("/api/draft", json={"text": "x", "draft_id": "n1"}).json()
    draft_id = created["draft"]["id"]
    resp = client.get(f"/api/draft/{draft_id}")
    assert resp.status_code == 200
    assert resp.json()["draft"]["id"] == draft_id


def test_review_endpoint_transitions(store, client: TestClient):
    created = client.post("/api/draft", json={"text": "x", "draft_id": "n2"}).json()
    draft_id = created["draft"]["id"]
    resp = client.post(f"/api/draft/{draft_id}/review", json={"reviewer": "sln"})
    assert resp.status_code == 200
    assert resp.json()["draft"]["state"] == "reviewed"


def test_review_endpoint_blocked_from_canonical(monkeypatch, store, client: TestClient):
    created = client.post("/api/draft", json={"text": "x", "draft_id": "n3"}).json()
    draft_id = created["draft"]["id"]
    client.post(f"/api/draft/{draft_id}/review")
    # Inject a deterministic write_text via monkey-patch on the service module.
    written: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "services.publish_service._write_text_default",
        lambda p, b: written.append((str(p), b)),
    )
    client.post(f"/api/draft/{draft_id}/publish", json={"obsidian": False})
    resp = client.post(f"/api/draft/{draft_id}/review")
    assert resp.status_code == 409
    assert resp.json()["reason"] == "invalid_transition"


def test_publish_endpoint_writes_canonical(monkeypatch, store, client: TestClient):
    created = client.post("/api/draft", json={"text": "Body [1].", "draft_id": "n4"}).json()
    draft_id = created["draft"]["id"]
    client.post(f"/api/draft/{draft_id}/review")

    written: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "services.publish_service._write_text_default",
        lambda p, b: written.append((str(p), b)),
    )

    resp = client.post(f"/api/draft/{draft_id}/publish", json={"obsidian": False})
    assert resp.status_code == 200
    body = resp.json()
    assert body["draft"]["state"] == "canonical"
    assert body["draft"]["canonical_path"]
    assert any("Body [1]." in b for _, b in written)


def test_publish_endpoint_requires_reviewed(store, client: TestClient):
    created = client.post("/api/draft", json={"text": "x", "draft_id": "n5"}).json()
    draft_id = created["draft"]["id"]
    resp = client.post(f"/api/draft/{draft_id}/publish", json={"obsidian": False})
    assert resp.status_code == 409
    assert resp.json()["reason"] == "invalid_transition"


def test_export_endpoint_handles_missing_font(monkeypatch, store, client: TestClient):
    created = client.post("/api/draft", json={"text": "x", "draft_id": "n6"}).json()
    draft_id = created["draft"]["id"]

    from adapters import pdf_export

    def boom(*args, **kwargs):
        raise pdf_export.PdfFontNotFound("missing")

    monkeypatch.setattr("adapters.pdf_export.write_pdf", boom)
    resp = client.post(f"/api/draft/{draft_id}/export")
    assert resp.status_code == 500
    assert resp.json()["reason"] == "pdf_font_missing"


def test_list_drafts_endpoint(store, client: TestClient):
    client.post("/api/draft", json={"text": "A", "draft_id": "a"})
    client.post("/api/draft", json={"text": "B", "draft_id": "b"})
    client.post("/api/draft/a/review")

    resp = client.get("/api/draft")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2

    resp = client.get("/api/draft?state=reviewed")
    assert resp.status_code == 200
    assert resp.json()["count"] == 1
    assert resp.json()["drafts"][0]["id"] == "a"


def test_list_drafts_invalid_filter(store, client: TestClient):
    resp = client.get("/api/draft?state=nope")
    assert resp.status_code == 400
    assert resp.json()["reason"] == "invalid_state_filter"
