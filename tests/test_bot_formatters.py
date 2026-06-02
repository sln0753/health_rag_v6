# health_rag_v6/tests/test_bot_formatters.py
# Pure-function tests for bot.formatters (no telegram import required).

from bot.formatters import (
    format_sse_event,
    format_start_message,
    format_topics_message,
    split_message,
)


def test_split_message_returns_single_chunk_when_short():
    assert split_message("short text") == ["short text"]


def test_split_message_breaks_on_newline_below_limit():
    text = "a" * 100 + "\n" + "b" * 100
    chunks = split_message(text, max_len=120)
    assert len(chunks) >= 2
    assert "".join(chunks).count("a") == 100
    assert "".join(chunks).count("b") == 100


def test_split_message_falls_back_to_hard_cut_when_no_newline():
    text = "x" * 5000
    chunks = split_message(text, max_len=1000)
    assert len(chunks) == 5
    assert all(len(c) <= 1000 for c in chunks)


def test_format_start_message_includes_version_and_chunks():
    payload = {
        "application_version": "5.1.0",
        "v6": {"name": "Health RAG", "port": 8006, "tools": ["query_rag", "get_status"]},
        "status": {"db_chunks": 5666, "topics_defined": 7, "topics_names": {"mito": "Митохондрии"}},
    }
    text = format_start_message(payload, bot_username="MyBot", obsidian_vault="/x/vault")
    assert "5.1.0" in text
    assert "5 666" in text  # NBSP-separated count
    assert "@MyBot" in text
    assert "Инструментов агента: 2" in text
    assert "/x/vault" in text
    assert "mito" in text


def test_format_topics_message_with_counts():
    payload = {
        "status": {
            "topics_names": {"mito": "Митохондрии", "vemp": "VEMP"},
            "topics": {"mito": 1200, "vemp": 50},
        }
    }
    text = format_topics_message(payload)
    assert "Митохондрии" in text
    assert "1 200 чанков" in text
    assert "50 чанков" in text


def test_format_topics_message_empty_payload():
    assert format_topics_message({"status": {}}) == "Темы не найдены."


def test_format_sse_event_mode_answer_is_ignored():
    msg, kind = format_sse_event({"type": "mode", "mode": "answer"})
    assert kind == "ignore"
    assert msg == ""


def test_format_sse_event_mode_collect_visible():
    msg, kind = format_sse_event({"type": "mode", "mode": "collect"})
    assert kind == "status"
    assert "collect" in msg


def test_format_sse_event_step_with_tool_calls():
    msg, kind = format_sse_event(
        {"type": "step", "index": 1, "tool_calls": ["query_rag", "improve_text"]}
    )
    assert kind == "tool"
    assert "query_rag" in msg
    assert "improve_text" in msg
    assert "шаг 1" in msg


def test_format_sse_event_step_without_tool_calls_ignored():
    _msg, kind = format_sse_event({"type": "step", "index": 0, "tool_calls": []})
    assert kind == "ignore"


def test_format_sse_event_tool_success_includes_preview():
    msg, kind = format_sse_event(
        {"type": "tool", "name": "query_rag", "ok": True, "text_preview": "Ответ про X..."}
    )
    assert kind == "tool"
    assert "query_rag" in msg
    assert "Ответ про X" in msg


def test_format_sse_event_tool_failure_shows_error_code():
    msg, kind = format_sse_event(
        {"type": "tool", "name": "publish_note", "ok": False, "error_code": "invalid_transition"}
    )
    assert kind == "tool"
    assert "invalid_transition" in msg


def test_format_sse_event_final_returns_answer():
    msg, kind = format_sse_event({"type": "final", "answer": "Ответ агента."})
    assert kind == "answer"
    assert msg == "Ответ агента."


def test_format_sse_event_error_returns_error():
    msg, kind = format_sse_event({"type": "error", "error": "boom"})
    assert kind == "error"
    assert "boom" in msg


def test_format_sse_event_unknown_type_is_ignored():
    msg, kind = format_sse_event({"type": "noise"})
    assert kind == "ignore"
    assert msg == ""
