# health_rag_v6/tests/test_planner.py
# Unit tests for orchestrator.planner (run_turn + stream_turn) with mocked LLM and tools.

from typing import Any

import pytest

from models.tool_result import ToolResult
from orchestrator.planner import PlannerTurn, run_turn, stream_turn


def _llm_finalize(answer: str):
    def _fn(messages, tools):  # noqa: ARG001
        return {"role": "assistant", "content": answer, "tool_calls": []}

    return _fn


def _llm_sequence(responses: list[dict[str, Any]]):
    iter_responses = iter(responses)

    def _fn(messages, tools):  # noqa: ARG001
        try:
            return next(iter_responses)
        except StopIteration as exc:
            raise AssertionError("LLM called more times than scripted") from exc

    return _fn


def test_run_turn_no_tools_returns_assistant_content():
    turn = run_turn(
        "привет",
        llm_fn=_llm_finalize("Здравствуйте!"),
        execute_fn=lambda _n, _a: ToolResult(ok=True, text="unused"),
    )
    assert isinstance(turn, PlannerTurn)
    assert turn.stopped_reason == "final"
    assert turn.answer == "Здравствуйте!"
    assert len(turn.steps) == 1
    assert turn.steps[0].tool_calls == []
    assert turn.history[0]["role"] == "system"
    assert turn.history[1]["role"] == "user"
    assert turn.history[2]["role"] == "assistant"
    assert turn.history[2]["content"] == "Здравствуйте!"


def test_run_turn_dispatches_tool_then_finalizes():
    calls: list[tuple[str, dict[str, Any]]] = []

    def execute_fn(name, args):
        calls.append((name, args))
        return ToolResult(ok=True, text="status_text", data={"db_chunks": 12})

    llm_fn = _llm_sequence([
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "tool_1",
                    "function": {"name": "get_status", "arguments": "{}"},
                }
            ],
        },
        {"role": "assistant", "content": "База содержит 12 чанков.", "tool_calls": []},
    ])

    turn = run_turn("статус", llm_fn=llm_fn, execute_fn=execute_fn)

    assert turn.stopped_reason == "final"
    assert turn.answer == "База содержит 12 чанков."
    assert calls == [("get_status", {})]
    tool_messages = [m for m in turn.history if m.get("role") == "tool"]
    assert len(tool_messages) == 1
    assert tool_messages[0]["tool_call_id"] == "tool_1"
    assert tool_messages[0]["content"] == "status_text"


def test_run_turn_max_steps_returns_limit_message():
    looping = {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "loop",
                "function": {"name": "get_status", "arguments": "{}"},
            }
        ],
    }
    turn = run_turn(
        "крути",
        llm_fn=_llm_sequence([looping, looping, looping]),
        execute_fn=lambda _n, _a: ToolResult(ok=True, text="x"),
        max_steps=3,
    )
    assert turn.stopped_reason == "max_steps"
    assert "лимит" in turn.answer.lower()


def test_run_turn_error_propagates_to_stopped_reason():
    def boom(_messages, _tools):
        raise RuntimeError("network down")

    turn = run_turn("hi", llm_fn=boom)
    assert turn.stopped_reason == "error"
    assert "network down" in turn.error
    assert turn.answer in ("", "Достигнут лимит шагов планировщика.")


def test_run_turn_invalid_json_args_treated_as_empty_dict():
    captured: dict[str, Any] = {}

    def execute_fn(name, args):
        captured.update(args)
        return ToolResult(ok=True, text="ok")

    llm_fn = _llm_sequence([
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "broken",
                    "function": {"name": "get_status", "arguments": "not-json"},
                }
            ],
        },
        {"role": "assistant", "content": "done", "tool_calls": []},
    ])
    turn = run_turn("x", llm_fn=llm_fn, execute_fn=execute_fn)
    assert turn.stopped_reason == "final"
    assert captured == {}


def test_run_turn_tool_exception_does_not_break_loop():
    def execute_fn(_name, _args):
        raise RuntimeError("collector down")

    llm_fn = _llm_sequence([
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "bad",
                    "function": {"name": "collect_articles", "arguments": '{"topics": ["x"]}'},
                }
            ],
        },
        {"role": "assistant", "content": "сбор не получился", "tool_calls": []},
    ])
    turn = run_turn("сбери", llm_fn=llm_fn, execute_fn=execute_fn)
    assert turn.stopped_reason == "final"
    tool_messages = [m for m in turn.history if m.get("role") == "tool"]
    assert any("collector down" in m["content"] for m in tool_messages)


def test_run_turn_preserves_existing_history():
    history = [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "previous"},
        {"role": "assistant", "content": "previous answer"},
    ]
    turn = run_turn(
        "new",
        history=history,
        llm_fn=_llm_finalize("ok"),
    )
    assert turn.history[0]["content"] == "S"
    assert turn.history[1]["content"] == "previous"
    assert turn.history[3]["content"] == "new"


def test_stream_turn_yields_typed_events():
    llm_fn = _llm_sequence([
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "t1",
                    "function": {"name": "list_topics", "arguments": "{}"},
                }
            ],
        },
        {"role": "assistant", "content": "Темы получены", "tool_calls": []},
    ])
    execute_fn = lambda _n, _a: ToolResult(ok=True, text="topic-list", data={})  # noqa: E731

    events = list(stream_turn("темы", llm_fn=llm_fn, execute_fn=execute_fn))
    types = [e["type"] for e in events]
    assert types[0] == "start"
    assert "step" in types
    assert "tool" in types
    assert types[-1] == "final"
    final = next(e for e in events if e["type"] == "final")
    assert final["answer"] == "Темы получены"
    assert final["stopped_reason"] == "final"


@pytest.mark.parametrize(
    "tool_calls_field",
    [None, "not-a-list", {"function": {"name": "x"}}],
)
def test_normalize_tool_calls_handles_garbage(tool_calls_field):
    llm_fn = _llm_sequence([
        {
            "role": "assistant",
            "content": "пусто",
            "tool_calls": tool_calls_field,
        }
    ])
    turn = run_turn("test", llm_fn=llm_fn)
    assert turn.stopped_reason == "final"
    assert turn.answer == "пусто"
