# health_rag_v6/tests/test_mode_router.py
# Unit tests for orchestrator.mode_router (keyword-first + LLM fallback).

from orchestrator.mode_router import (
    ModeDecision,
    classify,
    classify_keyword,
    classify_llm,
)


def test_keyword_collect_match():
    decision = classify_keyword("Собери всё по теме митохондрии")
    assert isinstance(decision, ModeDecision)
    assert decision.mode == "collect"
    assert decision.confidence == "high"
    assert decision.via == "keyword"
    assert "собери" in decision.matched.lower()


def test_keyword_tool_match():
    decision = classify_keyword("какой сейчас статус базы?")
    assert decision is not None
    assert decision.mode == "tool"


def test_keyword_ingest_match():
    decision = classify_keyword("загрузи PDF из inbox/")
    assert decision is not None
    assert decision.mode == "ingest"


def test_keyword_no_match_returns_none():
    assert classify_keyword("что такое митохондрии") is None
    assert classify_keyword("") is None


def test_classify_falls_back_to_default_answer_when_no_llm():
    decision = classify("просто вопрос")
    assert decision.mode == "answer"
    assert decision.confidence == "low"
    assert decision.via == "default"


def test_classify_falls_back_to_llm_when_provided():
    def fake_llm(text: str, labels: list[str]) -> str:
        assert "ingest" in labels
        return "ingest"

    decision = classify("неоднозначный ввод", classify_fn=fake_llm)
    assert decision.mode == "ingest"
    assert decision.via == "llm"
    assert decision.confidence == "low"


def test_classify_llm_normalises_unknown_label():
    decision = classify_llm("что-то", classify_fn=lambda _t, _l: "nonsense")
    assert decision.mode == "answer"
    assert decision.via == "llm"


def test_mode_decision_to_dict():
    payload = ModeDecision(mode="answer", confidence="high", matched="x", via="keyword").to_dict()
    assert payload == {"mode": "answer", "confidence": "high", "matched": "x", "via": "keyword"}
