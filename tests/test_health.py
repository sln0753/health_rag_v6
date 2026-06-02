# health_rag_v6/tests/test_health.py
# API smoke tests for server_v6.

from unittest.mock import patch

from fastapi.testclient import TestClient

from models.provenance import Citation, Provenance
from models.retrieval_trace import RetrievalTrace
from server_v6 import app
from services.retrieval_service import AnswerResult

client = TestClient(app)


def _stub_answer() -> AnswerResult:
    citations = [Citation(num=1, source="pubmed", title="Demo")]
    trace = RetrievalTrace(
        query="hi",
        mode="vector",
        n_requested=8,
        n_returned=1,
        topics=[],
        top_score=0.92,
        top_distance=0.08,
        sufficient=True,
        reason="",
        elapsed_ms=12,
        min_chunks=3,
        max_distance=0.85,
    )
    return AnswerResult(
        text="Hello answer [1].",
        sufficient=True,
        reason="",
        citations=citations,
        provenance=Provenance.build(citations=citations, model="qwen3.5:9b", mode="vector"),
        trace=trace,
        elapsed_ms=12,
        model="qwen3.5:9b",
    )


def test_health_structure_when_chroma_ok():
    mock_health = {
        "app": {"name": "HealthRAG", "version": "5.1.0", "status": "ok"},
        "chroma": {"reachable": True, "db_chunks": 100, "chroma_dir": "/tmp/chroma"},
        "ollama": {"reachable": True, "url": "http://localhost:11434", "embed_model": "bge-m3:latest"},
        "topics": {"defined": 12, "catalog_paths": ["/tmp/custom_topics.json"]},
        "port": 8006,
    }
    with patch("server_v6.build_health_payload", return_value=mock_health):
        r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert set(data.keys()) == {"app", "chroma", "ollama", "topics", "port", "application_version"}
    assert data["port"] == 8006
    assert data["application_version"] == "5.1.0"


def test_health_503_when_chroma_down():
    mock_health = {
        "app": {"name": "HealthRAG", "version": "5.1.0", "status": "degraded"},
        "chroma": {"reachable": False, "db_chunks": 0, "chroma_dir": "/x", "error": "fail"},
        "ollama": {"reachable": False, "url": "http://localhost:11434", "embed_model": "bge-m3:latest"},
        "topics": {"defined": 0, "catalog_paths": []},
        "port": 8006,
    }
    with patch("server_v6.build_health_payload", return_value=mock_health):
        r = client.get("/api/health")
    assert r.status_code == 503


def test_chat_returns_200_with_real_answer():
    with patch("services.chat_service.default_answer", return_value=_stub_answer()):
        r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 200
    body = r.json()
    assert body["session_created"] is True
    assert body["sufficient"] is True
    assert body["text"] == "Hello answer [1]."
    assert body["model"] == "qwen3.5:9b"
    assert body["citations"][0]["num"] == 1
    assert "detail" not in body


def test_status_includes_tools_and_application_version():
    mock_status = {
        "server_ok": True,
        "db_chunks": 100,
        "topics": {},
        "topics_names": {},
        "topics_defined": 2,
        "chroma_dir": "/tmp/chroma",
        "mode": "shared_vector_store",
    }
    with patch("server_v6.get_status", return_value=mock_status):
        r = client.get("/api/status")
    assert r.status_code == 200
    data = r.json()
    assert data["application_version"] == "5.1.0"
    assert "tools" in data["v6"]
    assert "get_status" in data["v6"]["tools"]
    assert "list_topics" in data["v6"]["tools"]
    assert "query_rag" in data["v6"]["tools"]
    assert data["v6"]["version"] == "5.1.0"


def test_session_create_and_history():
    r = client.post("/api/session", json={"client": "pytest"})
    assert r.status_code == 200
    sid = r.json()["session_id"]

    r2 = client.get(f"/api/session/{sid}/history")
    assert r2.status_code == 200
    body = r2.json()
    assert body["session_id"] == sid
    assert "agent_state" in body
    assert body["messages"] == []
