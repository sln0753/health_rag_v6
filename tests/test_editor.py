# health_rag_v6/tests/test_editor.py
# Unit tests for services.editor_service.improve_text (mocked LLM).

from prompts.editor import PROMPT_EDITOR, PROMPT_EDITOR_STRICT_CITATIONS
from services.editor_service import improve_text


def _record_complete(response: str, *, captured: dict):
    def fake(system, user, **kwargs):
        captured["system"] = system
        captured["user"] = user
        captured.update(kwargs)
        return response

    return fake


def test_improve_text_empty_input_rejected():
    result = improve_text("", "сократи в два раза")
    assert result.accepted is False
    assert result.reason == "empty_input"
    assert result.text == ""


def test_improve_text_empty_instructions_rejected():
    result = improve_text("Хороший черновик [1].", "")
    assert result.accepted is False
    assert result.reason == "empty_instructions"
    assert result.text == "Хороший черновик [1]."


def test_improve_text_short_circuit_on_sufficiency_refusal():
    captured: dict = {}
    runner = _record_complete("LLM SHOULD NOT BE CALLED", captured=captured)
    text = "Недостаточно данных. Сбор обновлён."
    result = improve_text(
        text,
        "переведи на английский",
        complete_fn=runner,
    )
    assert result.accepted is False
    assert result.reason == "retrieval_insufficient"
    assert result.text == text
    assert captured == {}  # LLM was not called


def test_improve_text_default_prompt_when_no_citations():
    captured: dict = {}
    runner = _record_complete("Отредактированный текст без [N].", captured=captured)
    result = improve_text(
        "Обычный текст без ссылок.",
        "сделай лаконичнее",
        complete_fn=runner,
        model="qwen3.5:9b",
    )
    assert result.accepted is True
    assert result.reason == "ok"
    assert result.prompt_mode == "default"
    assert captured["system"] == PROMPT_EDITOR
    assert "ИНСТРУКЦИИ" in captured["user"]
    assert captured["model"] == "qwen3.5:9b"


def test_improve_text_strict_prompt_when_citations_present():
    captured: dict = {}
    runner = _record_complete("Отредактированный текст [1] и [2].", captured=captured)
    result = improve_text(
        "Исходный [1] факт и второй [2].",
        "сделай короче",
        complete_fn=runner,
    )
    assert result.accepted is True
    assert result.prompt_mode == "strict_citations"
    assert captured["system"] == PROMPT_EDITOR_STRICT_CITATIONS
    assert result.citation_diff.is_clean
    assert result.citation_diff.preserved == (1, 2)


def test_improve_text_rejects_dropped_citation_in_strict_mode():
    runner = _record_complete("Отредактированный текст [1] без второго.", captured={})
    result = improve_text(
        "Исходный [1] факт и второй [2].",
        "переформулируй",
        complete_fn=runner,
    )
    assert result.accepted is False
    assert result.reason == "citations_dropped"
    assert result.text == "Исходный [1] факт и второй [2]."  # original returned
    assert 2 in result.citation_diff.removed


def test_improve_text_rejects_invented_citation():
    runner = _record_complete("Был [1], теперь [1] и новый [9].", captured={})
    result = improve_text(
        "Был [1].",
        "усилили утверждение",
        complete_fn=runner,
    )
    assert result.accepted is False
    assert result.reason == "citations_invented"
    assert 9 in result.citation_diff.added


def test_improve_text_allows_added_citation_when_flag_set():
    runner = _record_complete("Текст [1] и расширили [5].", captured={})
    result = improve_text(
        "Текст [1].",
        "добавь источник 5",
        complete_fn=runner,
        allow_added_citations=True,
    )
    assert result.accepted is True
    assert 5 in result.citation_diff.added


def test_improve_text_propagates_llm_error():
    def boom(*args, **kwargs):
        raise RuntimeError("api down")

    result = improve_text(
        "Текст [1].",
        "rewrite",
        complete_fn=boom,
    )
    assert result.accepted is False
    assert result.reason == "llm_error"
    assert "api down" in result.error
    assert result.text == "Текст [1]."


def test_improve_text_empty_llm_response_rejected():
    result = improve_text(
        "Текст [1].",
        "rewrite",
        complete_fn=lambda *a, **k: "",
    )
    assert result.accepted is False
    assert result.reason == "empty_llm_response"


def test_improve_text_citation_guard_disabled_lets_drop_through():
    runner = _record_complete("Без ссылок вообще.", captured={})
    result = improve_text(
        "Был [1].",
        "удали ссылки",
        complete_fn=runner,
        citation_guard=False,
    )
    assert result.accepted is True
    assert result.prompt_mode == "default"
    # diff still reports the loss as a warning
    assert any("removed" in w for w in result.warnings)


def test_improve_text_to_dict_contract():
    runner = _record_complete("Edited [1].", captured={})
    result = improve_text(
        "Original [1].",
        "make shorter",
        complete_fn=runner,
    )
    payload = result.to_dict()
    assert payload["accepted"] is True
    assert payload["citation_diff"]["preserved"] == [1]
    assert payload["prompt_mode"] == "strict_citations"
    assert "original_text" in payload
