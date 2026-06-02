# health_rag_v6/tests/test_autonomous_collect.py
# Unit tests for services.autonomous_collect (LLM-plan → custom_topics merge → collect).

import json
from pathlib import Path

import pytest

from services import autonomous_collect


@pytest.fixture
def topics_file(tmp_path, monkeypatch):
    path = tmp_path / "custom_topics.json"
    monkeypatch.setenv("CUSTOM_TOPICS_FILE", str(path))
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    return path


def test_minimal_fallback_plan_has_canonical_sources():
    plan = autonomous_collect._minimal_fallback_plan("mito", "mitochondria")
    types = {s["type"] for s in plan["sources"]}
    assert "core" in types
    assert "pubmed" in types
    assert any(s.get("lang") == "en" for s in plan["sources"] if s["type"] == "wikipedia")


def test_strip_json_fences_extracts_object():
    raw = "```json\n{\n  \"sources\": [{}]\n}\n```"
    assert autonomous_collect._strip_json_fences(raw).startswith("{")


def test_topic_key_from_query():
    key = autonomous_collect.topic_key_from_query(
        "Болезнь Паркинсона и миокиновый взрыв"
    )
    assert key
    assert " " not in key
    assert "_" in key or key.isascii()


def test_plan_topic_via_llm_returns_none_on_invalid_json():
    out = autonomous_collect.plan_topic_via_llm(
        "mito",
        "mitochondria",
        complete_fn=lambda system, user, **kwargs: "not even close to JSON",
    )
    assert out is None


def test_plan_topic_via_llm_returns_none_on_missing_sources():
    out = autonomous_collect.plan_topic_via_llm(
        "mito",
        "mitochondria",
        complete_fn=lambda system, user, **kwargs: '{"key": "mito"}',
    )
    assert out is None


def test_plan_topic_via_llm_parses_valid_plan():
    plan_json = json.dumps({
        "key": "mito",
        "name_ru": "Митохондрии",
        "emoji": "🧬",
        "sources": [
            {"type": "pubmed", "query": "mitochondria"},
            {"type": "wikipedia", "query": "mitochondrion", "lang": "en"},
        ],
    })
    out = autonomous_collect.plan_topic_via_llm(
        "mito",
        "mitochondria",
        complete_fn=lambda *args, **kwargs: plan_json,
    )
    assert out is not None
    assert out["name_ru"] == "Митохондрии"
    assert len(out["sources"]) == 2


def test_merge_topic_plan_creates_new_topic(topics_file: Path):
    plan = {
        "name_ru": "Митохондрии",
        "emoji": "🧬",
        "sources": [{"type": "pubmed", "query": "mitochondria"}],
    }
    record = autonomous_collect.merge_topic_plan("mito", plan, path=topics_file)
    assert record["name_ru"] == "Митохондрии"
    assert record["sources"][0]["type"] == "pubmed"
    on_disk = json.loads(topics_file.read_text(encoding="utf-8"))
    assert on_disk["mito"]["emoji"] == "🧬"


def test_merge_topic_plan_dedups_by_type_query(topics_file: Path):
    topics_file.write_text(
        json.dumps({
            "mito": {
                "name_ru": "Старое",
                "emoji": "",
                "sources": [
                    {"type": "pubmed", "query": "mitochondria"},
                    {"type": "core", "query": "atp"},
                ],
            }
        }),
        encoding="utf-8",
    )
    plan = {
        "name_ru": "Новое",
        "emoji": "🧬",
        "sources": [
            {"type": "pubmed", "query": "mitochondria"},  # duplicate
            {"type": "wikipedia", "query": "mitochondrion", "lang": "en"},
        ],
    }
    record = autonomous_collect.merge_topic_plan("mito", plan, path=topics_file)
    assert record["name_ru"] == "Новое"
    types = [s["type"] for s in record["sources"]]
    assert types.count("pubmed") == 1
    assert "wikipedia" in types


def test_ensure_topic_plan_uses_fallback_when_llm_fails(topics_file: Path):
    log = autonomous_collect.ensure_topic_plan(
        "mito",
        query="mitochondria",
        include_youtube=False,
        complete_fn=lambda *a, **k: "garbage",
    )
    assert any("fallback" in line.lower() for line in log)
    on_disk = json.loads(topics_file.read_text(encoding="utf-8"))
    assert "mito" in on_disk
    assert on_disk["mito"]["sources"]


def test_ensure_topic_plan_calls_llm_and_persists(topics_file: Path):
    plan_json = json.dumps({
        "name_ru": "Митохондрии",
        "emoji": "🧬",
        "sources": [{"type": "pubmed", "query": "mitochondria"}],
    })
    log = autonomous_collect.ensure_topic_plan(
        "mito",
        query="mitochondria",
        include_youtube=False,
        complete_fn=lambda *a, **k: plan_json,
    )
    on_disk = json.loads(topics_file.read_text(encoding="utf-8"))
    assert on_disk["mito"]["name_ru"] == "Митохондрии"
    assert any("план" in line.lower() for line in log)


def test_collect_topic_autonomous_requires_topic():
    result = autonomous_collect.collect_topic_autonomous(
        topic="",
        complete_fn=lambda *a, **k: "{}",
    )
    assert result["ok"] is False
    assert "topic_required" in result["errors"]


def test_collect_topic_autonomous_chains_plan_and_collect(topics_file: Path):
    plan_json = json.dumps({
        "name_ru": "Митохондрии",
        "emoji": "🧬",
        "sources": [{"type": "pubmed", "query": "mitochondria"}],
    })
    captured_collect_calls: list[dict] = []
    captured_youtube_calls: list[dict] = []

    def fake_collect(**kwargs):
        captured_collect_calls.append(kwargs)
        return {
            "ok": True,
            "mode": "local",
            "summary": "Locally collected 5 chunks",
            "messages": [],
            "errors": [],
            "topics": kwargs.get("topics"),
            "sources": kwargs.get("sources"),
        }

    def fake_youtube(**kwargs):
        captured_youtube_calls.append(kwargs)
        return {
            "ok": True,
            "mode": "local",
            "summary": "YouTube: 2 chunks",
            "errors": [],
        }

    result = autonomous_collect.collect_topic_autonomous(
        topic="mito",
        query="mitochondria",
        include_youtube=True,
        max_per_query=7,
        max_videos=3,
        complete_fn=lambda *a, **k: plan_json,
        collect_fn=fake_collect,
        youtube_fn=fake_youtube,
        search_fn=lambda q, n: [],
    )
    assert result["ok"] is True
    assert "Locally collected" in result["summary"]
    assert "YouTube" in result["summary"]
    assert len(captured_collect_calls) == 1
    assert captured_collect_calls[0]["max_per_query"] == 7
    assert "youtube" not in captured_collect_calls[0]["sources"]
    assert len(captured_youtube_calls) == 1
    assert captured_youtube_calls[0]["max_videos"] == 3
    assert "mito" in json.loads(topics_file.read_text(encoding="utf-8"))


def test_collect_topic_autonomous_skips_youtube_when_disabled(topics_file: Path):
    fake_youtube_calls: list[dict] = []
    autonomous_collect.collect_topic_autonomous(
        topic="mito",
        query="x",
        include_youtube=False,
        complete_fn=lambda *a, **k: '{"sources": [{"type":"pubmed", "query":"x"}]}',
        collect_fn=lambda **k: {"ok": True, "summary": "done", "errors": [], "mode": "local"},
        youtube_fn=lambda **k: fake_youtube_calls.append(k) or {"ok": True, "summary": "n"},
        search_fn=lambda q, n: [],
    )
    assert fake_youtube_calls == []
