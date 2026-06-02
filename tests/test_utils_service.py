# health_rag_v6/tests/test_utils_service.py
# Unit tests for services.utils_service (debug ring + retag/dedup contract).

from __future__ import annotations

import pytest

from services import utils_service


def test_record_and_read_last_error():
    # Ring buffer can have leftover entries from earlier tests; we only
    # assert on the last record we pushed.
    utils_service.record_error("boom #1", source="t")
    utils_service.record_error("boom #2", source="t")
    errors = utils_service.debug_last_error()["errors"]
    messages = [e["message"] for e in errors]
    assert "boom #1" in messages
    assert "boom #2" in messages
    assert errors[-1]["source"] == "t"


def test_retag_requires_doc_id():
    res = utils_service.retag_chunks(doc_id="", topic="x")
    assert res["ok"] is False
    assert res["reason"] == "doc_id_required"


def test_retag_handles_missing_vector_store(monkeypatch):
    def boom():
        raise RuntimeError("no chroma")

    monkeypatch.setattr(utils_service, "_vector_store", boom)
    res = utils_service.retag_chunks(doc_id="d1", topic="t")
    assert res["ok"] is False
    assert res["reason"] == "vector_store_missing"


def test_retag_returns_doc_not_found(monkeypatch):
    class FakeCollection:
        def get(self, where, include):
            return {"ids": [], "metadatas": [], "documents": [], "embeddings": []}

    class FakeStore:
        collection = FakeCollection()

    monkeypatch.setattr(utils_service, "_vector_store", lambda: FakeStore())
    res = utils_service.retag_chunks(doc_id="missing", topic="t")
    assert res["ok"] is False
    assert res["reason"] == "doc_not_found"


def test_retag_happy_path(monkeypatch):
    captured: dict = {}

    class FakeCollection:
        def get(self, where, include):
            assert where == {"doc_id": "d1"}
            return {
                "ids": ["c1", "c2"],
                "metadatas": [{"doc_id": "d1", "topic": "old"}] * 2,
                "documents": ["t1", "t2"],
                "embeddings": [[0.1], [0.2]],
            }

        def upsert(self, **kwargs):
            captured.update(kwargs)

    class FakeStore:
        collection = FakeCollection()

    monkeypatch.setattr(utils_service, "_vector_store", lambda: FakeStore())
    res = utils_service.retag_chunks(doc_id="d1", topic="new-topic")
    assert res["ok"] is True
    assert res["chunks_updated"] == 2
    assert captured["ids"] == ["c1", "c2"]
    assert all(m["topic"] == "new-topic" for m in captured["metadatas"])


def test_dedup_handles_missing_store(monkeypatch):
    monkeypatch.setattr(utils_service, "_vector_store", lambda: (_ for _ in ()).throw(RuntimeError("no")))
    res = utils_service.dedup_chunks()
    assert res["ok"] is False
    assert res["reason"] == "vector_store_missing"


def test_dedup_collapses_duplicates(monkeypatch):
    deleted: list[str] = []

    class FakeCollection:
        def get(self, include):
            return {
                "ids": ["c1", "c2", "c3"],
                "metadatas": [
                    {"doc_id": "d1", "source": "pubmed", "title": "Foo Bar"},
                    {"doc_id": "d1", "source": "pubmed", "title": "Foo Bar"},
                    {"doc_id": "d2", "source": "pubmed", "title": "Foo  Bar!!"},
                ],
            }

    class FakeStore:
        collection = FakeCollection()

        def delete_by_doc_id(self, doc_id):
            deleted.append(doc_id)
            return 1

    monkeypatch.setattr(utils_service, "_vector_store", lambda: FakeStore())
    res = utils_service.dedup_chunks()
    assert res["ok"] is True
    assert res["removed_docs"] == 1
    assert deleted == ["d2"]  # smaller chunk count drops
    assert res["duplicates"][0]["kept_doc_id"] == "d1"
