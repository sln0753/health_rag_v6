# health_rag_v6/tests/test_iterative_rag_service.py
# Unit tests for the iterative RAG state machine.

from __future__ import annotations

import pytest

from services import iterative_rag_service


@pytest.fixture(autouse=True)
def _reset_state():
    iterative_rag_service.reset_state()
    yield
    iterative_rag_service.reset_state()


def test_parse_open_questions_extracts_question_marks():
    text = """
Some preamble.

## 3. Открытые вопросы
- Какова роль витамина D в эндотелии?
- Что известно про магний и сон?
- Краткий вопрос?

## Следующая секция
- pointless line
"""
    questions = iterative_rag_service.parse_open_questions(text)
    assert len(questions) == 2
    assert all(q.endswith("?") for q in questions)
    assert "витамина D" in questions[0]


def test_parse_open_questions_returns_empty_if_no_marker():
    text = "Plain answer without the section header."
    assert iterative_rag_service.parse_open_questions(text) == []


def test_parse_open_questions_strips_bullets():
    text = """
## Открытые вопросы
1) Это вопрос про сон?
* А это про память?
"""
    questions = iterative_rag_service.parse_open_questions(text)
    assert questions[0].startswith("Это вопрос")
    assert questions[1].startswith("А это")


def test_select_questions_with_empty_list_stops_loop():
    res = iterative_rag_service.select_questions([])
    assert res["selected"] == 0
    assert iterative_rag_service.get_state().stop_flag is True


def test_select_questions_records_choices():
    res = iterative_rag_service.select_questions(["q1?", "  ", "q2?"])
    assert res["selected"] == 2
    assert iterative_rag_service.get_state().selected == ["q1?", "q2?"]


def test_start_rejects_empty_query():
    res = iterative_rag_service.start(query="   ")
    assert res["ok"] is False
    assert res["reason"] == "query_required"


def test_status_returns_state_snapshot():
    snapshot = iterative_rag_service.status()
    assert snapshot["status"] == "idle"
    assert snapshot["iteration"] == 0
    assert snapshot["questions"] == []


def test_stop_marks_state_for_stopping():
    iterative_rag_service.stop()
    assert iterative_rag_service.get_state().stop_flag is True
