# health_rag_v6/tests/test_parity_check.py
# Pure-function tests for scripts.parity_check (no network).

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.parity_check import (
    ParityItem,
    aggregate_report,
    compare_answers,
    load_golden,
    load_golden_from_json,
    run_parity,
)


def _make_item(**overrides) -> ParityItem:
    defaults = {
        "id": "x",
        "question": "?",
        "expected_intent": "query_rag",
        "expected_citations": [],
        "notes": "",
    }
    defaults.update(overrides)
    return ParityItem(**defaults)


def test_load_golden_handles_yaml_path():
    path = Path(__file__).parent / "golden" / "golden_rag.yaml"
    items = load_golden(path)
    ids = {it.id for it in items}
    assert {"vemp_general", "mito_basics", "collect_magnesium"} <= ids
    for it in items:
        assert it.question.strip()


def test_load_golden_from_json_supports_dict_with_items(tmp_path: Path):
    src = tmp_path / "golden.json"
    src.write_text(
        json.dumps(
            {
                "items": [
                    {"id": "a", "question": "Q1", "expected_intent": "get_status"},
                    {"id": "b", "question": "Q2", "expected_citations": ["1", 2]},
                    {"not": "a dict"},  # should be skipped
                ]
            }
        ),
        encoding="utf-8",
    )
    items = load_golden_from_json(src)
    assert [it.id for it in items] == ["a", "b"]
    assert items[1].expected_citations == [1, 2]


def test_load_golden_from_json_supports_list(tmp_path: Path):
    src = tmp_path / "g.json"
    src.write_text(json.dumps([{"id": "a", "question": "Q"}]), encoding="utf-8")
    items = load_golden_from_json(src)
    assert items[0].id == "a"


def test_compare_answers_detects_clean_match():
    row = compare_answers(
        _make_item(id="vemp"),
        legacy_payload={"answer": "Ответ [1] [2]", "intent": "query_rag"},
        modular_payload={"answer": "Другая редакция [1] [2]", "intent": "query_rag"},
    )
    assert row.answer_present is True
    assert row.intent_match is True
    assert row.citations_diff["is_clean"] is True


def test_compare_answers_flags_dropped_citation():
    row = compare_answers(
        _make_item(id="cite"),
        legacy_payload={"answer": "Ответ [1] [2] [3]", "intent": "query_rag"},
        modular_payload={"answer": "Ответ [1]", "intent": "query_rag"},
    )
    assert row.citations_diff["is_clean"] is False
    assert sorted(row.citations_diff["removed"]) == [2, 3]
    assert row.intent_match is True


def test_compare_answers_extracts_intent_from_steps():
    row = compare_answers(
        _make_item(id="ix"),
        legacy_payload={"answer": "x"},
        modular_payload={
            "answer": "x",
            "steps": [
                {"tool_calls": [{"function": {"name": "improve_text"}}]},
            ],
        },
    )
    assert row.legacy_intent == ""
    assert row.modular_intent == "improve_text"
    assert row.intent_match is False


def test_compare_answers_handles_missing_answer():
    row = compare_answers(
        _make_item(id="empty"),
        legacy_payload={},
        modular_payload={"answer": "ok"},
    )
    assert row.answer_present is False


def test_aggregate_report_zero_rows():
    report = aggregate_report([])
    assert report["total"] == 0
    assert report["answers_present_pct"] == 0.0
    assert report["rows"] == []


def test_aggregate_report_computes_percentages():
    rows = [
        compare_answers(
            _make_item(id="a"),
            legacy_payload={"answer": "[1]", "intent": "query_rag"},
            modular_payload={"answer": "[1]", "intent": "query_rag"},
        ),
        compare_answers(
            _make_item(id="b"),
            legacy_payload={"answer": "[1] [2]", "intent": "query_rag"},
            modular_payload={"answer": "[1]", "intent": "query_rag"},
        ),
        compare_answers(
            _make_item(id="c"),
            legacy_payload={"answer": ""},
            modular_payload={"answer": "ok"},
        ),
    ]
    report = aggregate_report(rows)
    assert report["total"] == 3
    assert report["answers_present_pct"] == pytest.approx(66.7, abs=0.1)
    assert report["intent_match_pct"] == pytest.approx(66.7, abs=0.1)
    # Rows 'a' (matching [1]==[1]) and 'c' (no citations either side)
    # both report is_clean=True. Row 'b' dropped [2], so 2/3 are clean.
    assert report["clean_citation_pct"] == pytest.approx(66.7, abs=0.1)
    assert len(report["rows"]) == 3


def test_run_parity_uses_injected_chat_fn():
    calls: list[tuple[str, str]] = []

    def fake_chat(client, question: str):
        calls.append((client.base_url, question))
        return {"answer": f"ans:{question}", "intent": "query_rag"}

    items = [_make_item(id="a", question="Q1"), _make_item(id="b", question="Q2")]
    rows = run_parity(
        items,
        legacy_url="http://legacy",
        modular_url="http://modular",
        chat_fn=fake_chat,
    )
    assert [r.id for r in rows] == ["a", "b"]
    assert all(r.answer_present for r in rows)
    assert {c[0] for c in calls} == {"http://legacy", "http://modular"}


def test_run_parity_captures_per_side_failures():
    def flaky_chat(client, question: str):
        if "legacy" in client.base_url:
            raise RuntimeError("legacy down")
        return {"answer": "ok", "intent": "query_rag"}

    rows = run_parity(
        [_make_item(id="x", question="Q")],
        legacy_url="http://legacy",
        modular_url="http://modular",
        chat_fn=flaky_chat,
    )
    assert len(rows) == 1
    assert rows[0].legacy_answer == ""
    assert rows[0].modular_answer == "ok"
    assert rows[0].answer_present is False
