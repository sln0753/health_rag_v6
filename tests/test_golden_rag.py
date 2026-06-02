# health_rag_v6/tests/test_golden_rag.py
# Golden RAG parity tests (marker: @golden) — offline, with mocked LLM + retrieval.

"""
Golden tests for the v5.1 release. Marked ``@pytest.mark.golden`` and
deselected from the default test run (which uses
``-m 'not live and not golden'``). Run explicitly with::

    pytest -m golden

These tests verify the *contract* of the planner/retrieval pipeline on
the curated questions in ``tests/golden/golden_rag.yaml``. They do not
hit the network: ``retrieval_service.answer`` is patched to return a
deterministic result per item, so we exercise:

- Mode router classification.
- Tool registry dispatch for the chosen intent.
- Citation guard handoff for the refusal item.

The golden YAML is reused by ``scripts/parity_check.py`` for live
parity runs against a real legacy + modular server pair.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from models.provenance import Citation, Provenance
from models.retrieval_trace import RetrievalTrace
from orchestrator.mode_router import classify
from orchestrator.tool_registry import execute
from scripts.parity_check import load_golden
from services.retrieval_service import AnswerResult


GOLDEN_PATH = Path(__file__).parent / "golden" / "golden_rag.yaml"


def _stub_result(text: str, *, citations: list[int], sufficient: bool = True) -> AnswerResult:
    cits = [Citation(num=n, source="pubmed", title=f"src{n}") for n in citations]
    trace = RetrievalTrace(
        query="q",
        mode="vector",
        n_requested=10,
        n_returned=max(len(citations), 1),
        topics=[],
        top_score=0.9 if sufficient else 0.0,
        top_distance=0.1 if sufficient else 1.0,
        sufficient=sufficient,
        reason="" if sufficient else "not_enough_chunks",
        elapsed_ms=1,
        min_chunks=3,
        max_distance=0.85,
    )
    return AnswerResult(
        text=text,
        sufficient=sufficient,
        reason="" if sufficient else "not_enough_chunks",
        citations=cits,
        provenance=Provenance.build(citations=cits, model="qwen3.5:9b", mode="vector"),
        trace=trace,
        elapsed_ms=1,
        model="qwen3.5:9b",
    )


@pytest.mark.golden
def test_golden_set_loads_with_expected_ids():
    items = load_golden(GOLDEN_PATH)
    ids = {it.id for it in items}
    expected = {
        "vemp_general",
        "mito_basics",
        "collect_magnesium",
        "status_check",
        "refusal_obscure",
    }
    assert expected <= ids
    assert all(it.question.strip() for it in items)


@pytest.mark.golden
@pytest.mark.parametrize(
    "item_id,expected_mode",
    [
        ("vemp_general", "answer"),
        ("mito_basics", "answer"),
        ("collect_magnesium", "collect"),
        ("status_check", "tool"),
        ("refusal_obscure", "answer"),
    ],
)
def test_mode_router_matches_expected_intent(item_id: str, expected_mode: str):
    items = {it.id: it for it in load_golden(GOLDEN_PATH)}
    item = items[item_id]
    decision = classify(item.question)
    assert decision.mode == expected_mode, (
        f"{item_id}: mode router picked {decision.mode}, expected {expected_mode}"
    )


@pytest.mark.golden
def test_golden_query_rag_returns_text_with_citations():
    items = {it.id: it for it in load_golden(GOLDEN_PATH)}
    item = items["vemp_general"]
    with patch(
        "services.retrieval_service.answer",
        return_value=_stub_result("Ответ про VEMP [1] и [2].", citations=[1, 2]),
    ):
        result = execute("query_rag", {"question": item.question})
    assert result.ok is True
    assert "[1]" in result.text
    assert "[2]" in result.text
    assert result.data["sufficient"] is True
    cit_nums = [c["num"] for c in result.data["citations"]]
    assert sorted(cit_nums) == sorted(item.expected_citations)


@pytest.mark.golden
def test_golden_refusal_item_surfaces_insufficient_reason():
    items = {it.id: it for it in load_golden(GOLDEN_PATH)}
    item = items["refusal_obscure"]
    with patch(
        "services.retrieval_service.answer",
        return_value=_stub_result(
            "Недостаточно данных по теме.",
            citations=[],
            sufficient=False,
        ),
    ):
        result = execute("query_rag", {"question": item.question})
    assert result.ok is False
    assert result.error_code.startswith("retrieval_")
    assert result.data["sufficient"] is False
