# health_rag_v6/tests/test_topics_admin_service.py
# Unit tests for services.topics_admin_service with a temp catalog file.

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services import topics_admin_service


@pytest.fixture(autouse=True)
def _temp_catalog(tmp_path: Path, monkeypatch):
    catalog = tmp_path / "custom_topics.json"
    catalog.write_text(
        json.dumps(
            {
                "existing": {
                    "name_ru": "Существующая",
                    "emoji": "📚",
                    "sources": [{"type": "pubmed", "query": "magnesium"}],
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CUSTOM_TOPICS_FILE", str(catalog))
    yield catalog


def _load_disk(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_create_topic_writes_to_disk(_temp_catalog):
    res = topics_admin_service.create_topic(
        key="new",
        name_ru="Новая",
        emoji="🆕",
        sources=[{"type": "wikipedia", "title": "Foo"}],
    )
    assert res["ok"] is True
    on_disk = _load_disk(_temp_catalog)
    assert "new" in on_disk
    assert on_disk["new"]["name_ru"] == "Новая"
    assert on_disk["new"]["emoji"] == "🆕"


def test_create_topic_rejects_existing_key(_temp_catalog):
    res = topics_admin_service.create_topic(key="existing", name_ru="Дубль")
    assert res["ok"] is False
    assert res["reason"] == "key_exists"


def test_create_topic_requires_key_and_name():
    res = topics_admin_service.create_topic(key="", name_ru="X")
    assert res["ok"] is False and res["reason"] == "key_required"
    res = topics_admin_service.create_topic(key="x", name_ru="")
    assert res["ok"] is False and res["reason"] == "name_ru_required"


def test_delete_topic_removes_from_disk(_temp_catalog):
    res = topics_admin_service.delete_topic(key="existing")
    assert res["ok"] is True
    assert "existing" not in _load_disk(_temp_catalog)


def test_delete_topic_not_found(_temp_catalog):
    res = topics_admin_service.delete_topic(key="ghost")
    assert res["ok"] is False
    assert res["reason"] == "not_found"


def test_rename_topic_updates_name(_temp_catalog):
    res = topics_admin_service.rename_topic(key="existing", name_ru="Новое")
    assert res["ok"] is True
    assert _load_disk(_temp_catalog)["existing"]["name_ru"] == "Новое"


def test_rename_topic_requires_both_fields():
    assert topics_admin_service.rename_topic(key="", name_ru="x")["reason"] == "key_required"
    assert topics_admin_service.rename_topic(key="existing", name_ru="")["reason"] == "name_ru_required"


def test_append_sources_adds_new_and_dedups(_temp_catalog):
    res = topics_admin_service.append_sources_to_topic(
        key="existing",
        new_sources=[
            {"type": "pubmed", "query": "magnesium"},  # duplicate
            {"type": "pubmed", "query": "vitamin d"},
            {"type": "wikipedia", "title": "VEMP"},
        ],
    )
    assert res["ok"] is True
    assert res["added"] == 2
    on_disk = _load_disk(_temp_catalog)
    assert len(on_disk["existing"]["sources"]) == 3


def test_append_sources_not_found(_temp_catalog):
    res = topics_admin_service.append_sources_to_topic(
        key="ghost",
        new_sources=[{"type": "pubmed", "query": "x"}],
    )
    assert res["ok"] is False and res["reason"] == "not_found"


def test_append_sources_rejects_empty():
    res = topics_admin_service.append_sources_to_topic(key="existing", new_sources=[])
    assert res["ok"] is False and res["reason"] == "empty_sources"


def test_list_topics_returns_catalog(_temp_catalog):
    data = topics_admin_service.list_topics()
    assert "existing" in data


def test_sync_chroma_topics_to_catalog_adds_missing_keys(_temp_catalog, monkeypatch):
    monkeypatch.setattr(
        "adapters.status_adapter.chroma_full_stats",
        lambda **kw: {"topics": {"existing": 1, "from_chroma": 2}},
    )
    result = topics_admin_service.sync_chroma_topics_to_catalog()
    assert result["added"] == ["from_chroma"]
    on_disk = json.loads(_temp_catalog.read_text(encoding="utf-8"))
    assert on_disk["from_chroma"]["name_ru"] == "from chroma"
    assert on_disk["from_chroma"]["emoji"] == "📚"
