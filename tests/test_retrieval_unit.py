# health_rag_v6/tests/test_retrieval_unit.py
# Unit tests for services.retrieval_service: sufficiency gate + provenance + trace.

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from models.provenance import RetrievedChunk
from services.retrieval_service import answer


@dataclass(frozen=True)
class _StubSettings:
    application_version: str = "5.1.0"
    application_name: str = "HealthRAG"
    application_port: int = 8006
    deepseek_api_key: str = ""
    deepseek_base_url: str = ""
    deepseek_model: str = ""
    ollama_url: str = ""
    embed_model: str = ""
    rag_data_dir: Any = None
    chroma_dir: Any = None
    custom_topics_file: Any = None
    output_dir: Any = None
    obsidian_vault_path: Any = None
    obsidian_category: str = "Health"
    telegram_bot_token: str = ""
    retrieval_min_chunks: int = 3
    retrieval_max_distance: float = 0.85
    retrieval_default_model: str = "qwen3.5:9b"
    retrieval_n_results: int = 8
    retrieval_max_tokens: int = 512
    retrieval_temperature: float = 0.2
    raw: dict = field(default_factory=dict)


def _chunk(text: str, score: float, **meta: Any) -> RetrievedChunk:
    return RetrievedChunk(
        text=text,
        score=score,
        source=meta.get("source", "pubmed"),
        topic=meta.get("topic", ""),
        title=meta.get("title", ""),
        url=meta.get("url", ""),
        year=meta.get("year", ""),
        journal=meta.get("journal", ""),
        pmid=meta.get("pmid", ""),
        metadata=meta,
    )


def test_answer_not_found_when_no_chunks():
    cfg = _StubSettings()
    result = answer(
        "что такое VEMP",
        settings=cfg,
        search_fn=lambda *a, **k: [],
        complete_fn=lambda *a, **k: "should not be called",
    )
    assert result.sufficient is False
    assert result.reason == "not_found"
    assert result.text  # refusal text present
    assert result.citations == []
    assert result.trace.sufficient is False
    assert result.trace.reason == "not_found"
    assert result.trace.n_returned == 0


def test_answer_not_enough_chunks_when_below_threshold():
    cfg = _StubSettings(retrieval_min_chunks=3, retrieval_max_distance=0.99)
    chunks = [
        _chunk("alpha", 0.9, title="A"),
        _chunk("beta", 0.8, title="B"),
    ]
    calls = {"complete": 0}

    def fake_complete(*_a, **_k):
        calls["complete"] += 1
        return "answer"

    result = answer(
        "q",
        settings=cfg,
        search_fn=lambda *a, **k: chunks,
        complete_fn=fake_complete,
    )
    assert result.sufficient is False
    assert result.reason == "not_enough_chunks"
    assert calls["complete"] == 0
    assert result.citations == []


def test_answer_low_similarity_when_top_distance_too_high():
    cfg = _StubSettings(retrieval_min_chunks=1, retrieval_max_distance=0.30)
    chunks = [_chunk("x", 0.10, title="X")]  # distance = 0.90 > 0.30

    result = answer(
        "q",
        settings=cfg,
        search_fn=lambda *a, **k: chunks,
        complete_fn=lambda *a, **k: "nope",
    )
    assert result.sufficient is False
    assert result.reason == "low_similarity"
    assert result.trace.top_distance > cfg.retrieval_max_distance


def test_answer_sufficient_builds_citations_and_invokes_llm():
    cfg = _StubSettings(retrieval_min_chunks=2, retrieval_max_distance=0.5)
    chunks = [
        _chunk("Митохондрии — энергетические станции клетки.", 0.92,
               title="Mito basics", source="pubmed", year="2023"),
        _chunk("Митофагия удаляет повреждённые митохондрии.", 0.85,
               title="Mitophagy", source="pubmed", url="https://pubmed/x"),
        # Same title as the first chunk — should reuse the same [1].
        _chunk("Дополнительный фрагмент о тех же митохондриях.", 0.81,
               title="Mito basics", source="pubmed"),
    ]
    seen_prompts: dict[str, str] = {}

    def fake_complete(system: str, user: str, *, model: str, **_kw):
        seen_prompts["system"] = system
        seen_prompts["user"] = user
        seen_prompts["model"] = model
        return "  Это ответ [1][2]. "

    result = answer(
        "митохондрии",
        topics=["mitochondria"],
        n_results=5,
        model="qwen3.5:9b",
        settings=cfg,
        search_fn=lambda *a, **k: chunks,
        complete_fn=fake_complete,
    )
    assert result.sufficient is True
    assert result.reason == ""
    assert result.text == "Это ответ [1][2]."

    # Two unique citations (dedup by title) numbered 1 and 2.
    assert [c.num for c in result.citations] == [1, 2]
    assert [c.title for c in result.citations] == ["Mito basics", "Mitophagy"]
    assert result.citations[1].url == "https://pubmed/x"

    # The user prompt embeds the context with the assigned numbers.
    assert "[1]" in seen_prompts["user"]
    assert "[2]" in seen_prompts["user"]
    assert "Вопрос: митохондрии" in seen_prompts["user"]
    assert seen_prompts["model"] == "qwen3.5:9b"

    # Trace records full metadata.
    assert result.trace.mode == "vector"
    assert result.trace.sufficient is True
    assert result.trace.topics == ["mitochondria"]
    assert result.trace.n_requested == 5
    assert result.trace.n_returned == 3
    assert result.trace.elapsed_ms >= 0

    # Provenance carries the citations and the model used.
    prov = result.provenance.to_dict()
    assert prov["model"] == "qwen3.5:9b"
    assert prov["mode"] == "vector"
    assert len(prov["citations"]) == 2


def test_answer_uses_default_model_from_settings_when_not_overridden():
    cfg = _StubSettings(
        retrieval_min_chunks=1,
        retrieval_max_distance=0.99,
        retrieval_default_model="qwen3.5:4b",
    )
    chunks = [_chunk("текст", 0.7, title="T", source="pubmed")]
    captured: dict[str, Any] = {}

    def fake_complete(*_a, **kw):
        captured["model"] = kw.get("model")
        return "ok"

    result = answer(
        "q",
        settings=cfg,
        search_fn=lambda *a, **k: chunks,
        complete_fn=fake_complete,
    )
    assert result.sufficient is True
    assert captured["model"] == "qwen3.5:4b"
    assert result.model == "qwen3.5:4b"


def test_answer_passes_max_tokens_override_to_llm():
    cfg = _StubSettings(retrieval_min_chunks=1, retrieval_max_distance=0.99, retrieval_max_tokens=512)
    chunks = [_chunk("a", 0.9, title="A")]
    captured: dict[str, int] = {}

    def fake_complete(*_a, **kwargs):
        captured["max_tokens"] = kwargs.get("max_tokens", 0)
        return "ok"

    answer(
        "q",
        max_tokens=16384,
        settings=cfg,
        search_fn=lambda *a, **k: chunks,
        complete_fn=fake_complete,
    )
    assert captured["max_tokens"] == 16384


def test_answer_to_dict_shape_is_stable():
    cfg = _StubSettings(retrieval_min_chunks=1, retrieval_max_distance=0.99)
    chunks = [_chunk("a", 0.9, title="A", source="pubmed")]
    result = answer(
        "q",
        settings=cfg,
        search_fn=lambda *a, **k: chunks,
        complete_fn=lambda *a, **k: "ok",
    )
    payload = result.to_dict()
    assert set(payload.keys()) == {
        "text",
        "sufficient",
        "reason",
        "citations",
        "provenance",
        "trace",
        "elapsed_ms",
        "model",
    }
    assert isinstance(payload["citations"], list)
    assert isinstance(payload["provenance"], dict)
    assert isinstance(payload["trace"], dict)
