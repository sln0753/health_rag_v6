# health_rag_v6/tests/test_chat_contract.py
# Contract tests for POST /api/chat after PR-B (real RAG answer via retrieval_service).

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from models.provenance import Citation, Provenance
from models.retrieval_trace import RetrievalTrace
from orchestration.session_store import session_store
from server_v6 import app
from services.retrieval_service import AnswerResult

client = TestClient(app)


def _fake_answer(
    text: str = "Реальный ответ [1].",
    *,
    sufficient: bool = True,
    reason: str = "",
    citations: list[Citation] | None = None,
    model: str = "qwen3.5:9b",
) -> AnswerResult:
    """Build a deterministic AnswerResult for handler mocks."""
    cites = (
        citations
        if citations is not None
        else [
            Citation(
                num=1,
                source="pubmed",
                title="Demo",
                url="https://example.test",
                year="2024",
                journal="",
                pmid="",
            )
        ]
        if sufficient
        else []
    )
    trace = RetrievalTrace(
        query="hello PR-B",
        mode="vector",
        n_requested=8,
        n_returned=1 if sufficient else 0,
        topics=[],
        top_score=0.91 if sufficient else 0.0,
        top_distance=0.09 if sufficient else 1.0,
        sufficient=sufficient,
        reason=reason,
        elapsed_ms=42,
        min_chunks=3,
        max_distance=0.85,
    )
    provenance = Provenance.build(citations=cites, model=model, mode="vector")
    return AnswerResult(
        text=text,
        sufficient=sufficient,
        reason=reason,
        citations=cites,
        provenance=provenance,
        trace=trace,
        elapsed_ms=42,
        model=model,
    )


def test_chat_blank_message_400():
    r = client.post("/api/chat", json={"message": "   "})
    assert r.status_code == 400
    body = r.json()
    assert body["code"] == "message_required"
    assert "detail" not in body


def test_chat_creates_session_and_returns_200_with_answer():
    with patch(
        "services.chat_service.default_answer",
        return_value=_fake_answer("Реальный ответ [1].", sufficient=True),
    ):
        r = client.post("/api/chat", json={"message": "hello PR-B"})

    assert r.status_code == 200
    body = r.json()
    assert body["session_created"] is True
    # user + assistant turns recorded.
    assert body["messages_count"] == 2
    assert "session_id" in body
    assert "updated_at" in body
    assert "detail" not in body

    assert body["text"] == "Реальный ответ [1]."
    assert body["sufficient"] is True
    assert body["reason"] == ""
    assert body["citations"] and body["citations"][0]["num"] == 1
    assert body["provenance"]["model"] == "qwen3.5:9b"
    assert body["trace"]["mode"] == "vector"
    assert body["elapsed_ms"] >= 0
    assert body["model"] == "qwen3.5:9b"

    record = session_store.get(body["session_id"])
    assert record is not None
    # user + assistant persisted.
    assert record.messages[0] == {"role": "user", "content": "hello PR-B"}
    assert record.messages[1]["role"] == "assistant"
    assert record.messages[1]["content"] == "Реальный ответ [1]."
    assert record.updated_at == body["updated_at"]


def test_chat_insufficient_returns_200_with_code_and_reason():
    with patch(
        "services.chat_service.default_answer",
        return_value=_fake_answer(
            "Недостаточно данных.",
            sufficient=False,
            reason="not_found",
            citations=[],
        ),
    ):
        r = client.post("/api/chat", json={"message": "exotic question"})

    assert r.status_code == 200
    body = r.json()
    assert body["sufficient"] is False
    assert body["reason"] == "not_found"
    assert body["code"] == "retrieval_insufficient"
    assert body["citations"] == []
    assert body["text"] == "Недостаточно данных."


def test_chat_unknown_session_404():
    r = client.post(
        "/api/chat",
        json={"message": "hi", "session_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert r.status_code == 404
    body = r.json()
    assert body["code"] == "session_not_found"
    assert body["session_id"] == "00000000-0000-0000-0000-000000000000"


def test_chat_existing_session_persists_messages():
    created = session_store.create(client="pytest")
    with patch(
        "services.chat_service.default_answer",
        return_value=_fake_answer("Follow-up answer [1].", sufficient=True),
    ):
        r = client.post(
            "/api/chat",
            json={"message": "follow-up", "session_id": created.session_id},
        )

    assert r.status_code == 200
    body = r.json()
    assert body["session_created"] is False
    # user + assistant
    assert body["messages_count"] == 2

    record = session_store.get(created.session_id)
    assert record.messages[0]["content"] == "follow-up"
    assert record.messages[1]["role"] == "assistant"
    assert record.messages[1]["content"] == "Follow-up answer [1]."
    assert record.updated_at == body["updated_at"]


def test_chat_retrieval_failure_returns_500():
    def boom(*_a, **_kw):
        raise RuntimeError("chroma down")

    with patch("services.chat_service.default_answer", side_effect=boom):
        r = client.post("/api/chat", json={"message": "anything"})

    assert r.status_code == 500
    body = r.json()
    assert body["code"] == "retrieval_failed"
    assert "chroma down" in body["message"]
    assert "session_id" in body
