# health_rag_v6/tests/test_topics.py
# Topics list endpoint and service tests.

import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from models.tool_result import ToolResult
from server_v6 import app
from services.topics_service import list_topics

client = TestClient(app)


def test_list_topics_service_shape():
    mock_raw = (
        [{"key": "mitochondria", "name_ru": "Митохондрии"}],
        ["/tmp/custom_topics.json"],
    )
    with patch("adapters.topics_adapter.list_topics_raw", return_value=mock_raw):
        data = list_topics()
    assert data["count"] == 1
    assert data["topics"][0]["key"] == "mitochondria"
    assert "warning" not in data


def test_list_topics_empty_catalog_warning():
    with patch("adapters.topics_adapter.list_topics_raw", return_value=([], [])):
        data = list_topics()
    assert data["count"] == 0
    assert data["warning"] == "custom_topics.json не найден"


def test_api_topics_endpoint_returns_legacy_dict_shape_from_catalog():
    """The legacy dashboard reads `d.{topic_key}.name_ru` directly, so the
    endpoint must return a dict keyed by topic key (not an array).
    """
    catalog = {
        "yoga": {"name_ru": "yoga янтра", "emoji": "", "sources": []},
        "memory": {"name_ru": "Память", "emoji": "🧠", "sources": []},
    }
    with patch("adapters.status_adapter.load_topics_catalog", return_value=catalog):
        r = client.get("/api/topics")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, dict)
    assert "yoga" in body
    assert body["yoga"]["name_ru"] == "yoga янтра"


def test_api_topics_endpoint_falls_back_to_tool_when_catalog_empty():
    """When the on-disk catalog is empty, we degrade to the tool registry
    result and re-shape its array into the legacy dict.
    """
    mock_payload = {
        "topics": [{"key": "x", "name_ru": "X", "emoji": "🌱"}],
    }
    mock_result = ToolResult(ok=True, text="1 topics", data=mock_payload)
    with patch("adapters.status_adapter.load_topics_catalog", return_value={}):
        with patch("server_v6.execute", return_value=mock_result):
            r = client.get("/api/topics")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, dict)
    assert body["x"]["name_ru"] == "X"
    assert body["x"]["emoji"] == "🌱"


def test_api_topics_syncs_missing_chroma_topics_into_catalog(tmp_path, monkeypatch):
    catalog_file = tmp_path / "custom_topics.json"
    catalog_file.write_text(
        '{"yoga": {"name_ru": "Yoga", "emoji": "🧘", "sources": []}}',
        encoding="utf-8",
    )
    monkeypatch.setenv("CUSTOM_TOPICS_FILE", str(catalog_file))
    with patch(
        "adapters.status_adapter.chroma_full_stats",
        return_value={"topics": {"yoga": 10, "legacy_topic": 5}},
    ):
        with patch("adapters.status_adapter.load_topics_catalog") as load_mock:
            load_mock.side_effect = lambda: json.loads(catalog_file.read_text(encoding="utf-8"))
            r = client.get("/api/topics")
    assert r.status_code == 200
    body = r.json()
    on_disk = json.loads(catalog_file.read_text(encoding="utf-8"))
    assert "legacy_topic" in on_disk
    assert "legacy_topic" in body
    assert body["legacy_topic"]["name_ru"] == "legacy topic"
    assert "db_only" not in body["legacy_topic"]
