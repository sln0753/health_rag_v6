# health_rag_v6/orchestrator/planner.py
# Tool-calling planner loop: DeepSeek chat-completions + tool dispatch via tool_registry.

"""
orchestrator.planner
====================

Ported v5.1 ``run_agent_turn`` + ``deepseek_call`` into a modular, fully
injectable form. Responsibilities:

1. Build a chat message list (system prompt + history + new user turn).
2. Call a planner LLM (DeepSeek by default) advertising
   :data:`orchestrator.tool_defs.TOOL_DEFS`.
3. Dispatch any ``tool_calls`` to :mod:`orchestrator.tool_registry` and
   append ``role="tool"`` responses to the history.
4. Loop until the LLM stops requesting tools or ``max_steps`` is hit.
5. Return the final answer + updated history + a per-turn trace.

Streaming
---------
The SSE endpoint in PR-C wraps :func:`run_turn` and emits a JSON event
per planner step so the UI can show "calling tool X…" indicators. The
sync :func:`run_turn` itself does not perform any streaming I/O.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import bootstrap  # noqa: F401 — shared path
import requests

from orchestrator.tool_defs import TOOL_DEFS
from orchestrator.tool_registry import execute as default_execute
from prompts import SYSTEM_PROMPT


PlannerLLM = Callable[[list[dict[str, Any]], list[dict[str, Any]] | None], dict[str, Any]]
ToolExecute = Callable[[str, dict[str, Any]], Any]


@dataclass
class PlannerStep:
    """One iteration of the planner loop (for tracing / SSE)."""

    index: int
    assistant_content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PlannerTurn:
    """Full result of :func:`run_turn`."""

    answer: str
    steps: list[PlannerStep]
    history: list[dict[str, Any]]
    stopped_reason: str  # "final" | "max_steps" | "error"
    error: str = ""
    elapsed_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "steps": [
                {
                    "index": s.index,
                    "assistant_content": s.assistant_content,
                    "tool_calls": s.tool_calls,
                    "tool_results": s.tool_results,
                }
                for s in self.steps
            ],
            "stopped_reason": self.stopped_reason,
            "error": self.error,
            "elapsed_ms": self.elapsed_ms,
            "history_size": len(self.history),
        }


# ──────────────────────────────────────────────────────────────────────────────
# DeepSeek default LLM
# ──────────────────────────────────────────────────────────────────────────────


def _strip_thinking(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def deepseek_call(
    messages: list[dict[str, Any]],
    tools_list: list[dict[str, Any]] | None,
    *,
    model: str = "",
    api_key: str = "",
    base_url: str = "",
    max_tokens: int = 4096,
    temperature: float = 0.3,
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Ported ``agent.deepseek_call`` with explicit overrides.

    Returns the ``choices[0].message`` dict (with stripped ``<think>``).
    """
    api_key = api_key or os.getenv("DEEPSEEK_API_KEY", "")
    base_url = (base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")).rstrip("/")
    model = model or os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "thinking": {"type": "disabled"},
    }
    if tools_list:
        payload["tools"] = tools_list
        payload["tool_choice"] = "auto"

    poster = http_post or requests.post
    r = poster(
        f"{base_url}/chat/completions",
        json=payload,
        headers=headers,
        timeout=180,
    )
    r.raise_for_status()
    data = r.json()
    msg = data["choices"][0]["message"]
    content = msg.get("content") or msg.get("reasoning_content") or ""
    msg["content"] = _strip_thinking(content)
    return msg


# ──────────────────────────────────────────────────────────────────────────────
# Turn loop
# ──────────────────────────────────────────────────────────────────────────────


def _normalize_tool_calls(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [tc for tc in raw if isinstance(tc, dict)]


def _parse_args(blob: str | None) -> dict[str, Any]:
    if not blob:
        return {}
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def run_turn(
    user_message: str,
    *,
    history: list[dict[str, Any]] | None = None,
    system_prompt: str = SYSTEM_PROMPT,
    max_steps: int = 8,
    llm_fn: PlannerLLM | None = None,
    execute_fn: ToolExecute | None = None,
    tools_list: list[dict[str, Any]] | None = None,
) -> PlannerTurn:
    """Run one user turn through the planner.

    Args:
        user_message: New user input.
        history: Existing conversation (without the new user message).
            If ``None``, a fresh history with the system prompt is started.
        system_prompt: Override system prompt (default :data:`SYSTEM_PROMPT`).
        max_steps: Cap on planner-LLM iterations within a single turn.
        llm_fn: Function ``(messages, tools) -> assistant_message_dict``.
            Defaults to :func:`deepseek_call`.
        execute_fn: Function ``(name, args) -> ToolResult-like`` used to
            dispatch ``tool_calls``. Defaults to
            :func:`orchestrator.tool_registry.execute`.
        tools_list: Override the advertised tool schemas. Defaults to
            :data:`orchestrator.tool_defs.TOOL_DEFS`.

    Returns:
        :class:`PlannerTurn`.
    """
    llm = llm_fn or (lambda msgs, tools: deepseek_call(msgs, tools))
    exec_tool = execute_fn or (lambda n, a: default_execute(n, a))
    advertised = tools_list if tools_list is not None else TOOL_DEFS

    new_history: list[dict[str, Any]]
    if history is None:
        new_history = [{"role": "system", "content": system_prompt}]
    else:
        new_history = list(history)
        if not any(m.get("role") == "system" for m in new_history):
            new_history.insert(0, {"role": "system", "content": system_prompt})

    new_history.append({"role": "user", "content": user_message})

    steps: list[PlannerStep] = []
    started = time.perf_counter()
    stopped_reason = "max_steps"
    error_text = ""
    answer = ""

    for i in range(max_steps):
        try:
            msg = llm(new_history, advertised)
        except Exception as exc:
            stopped_reason = "error"
            error_text = str(exc)
            break
        if not isinstance(msg, dict):
            stopped_reason = "error"
            error_text = "planner LLM returned non-dict"
            break

        assistant_content = (msg.get("content") or "").strip()
        tool_calls = _normalize_tool_calls(msg.get("tool_calls"))

        record: dict[str, Any] = {
            "role": "assistant",
            "content": assistant_content,
        }
        if tool_calls:
            record["tool_calls"] = tool_calls
        new_history.append(record)

        step = PlannerStep(
            index=i,
            assistant_content=assistant_content,
            tool_calls=tool_calls,
            tool_results=[],
        )

        if not tool_calls:
            answer = assistant_content
            stopped_reason = "final"
            steps.append(step)
            break

        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = (fn.get("name") or "").strip()
            args = _parse_args(fn.get("arguments"))
            try:
                tool_result = exec_tool(name, args)
            except Exception as exc:
                step.tool_results.append({"name": name, "ok": False, "error": str(exc)})
                new_history.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", name),
                        "content": f"Ошибка при вызове {name}: {exc}",
                    }
                )
                continue

            ok = bool(getattr(tool_result, "ok", False))
            text = getattr(tool_result, "text", "")
            data = getattr(tool_result, "data", {}) or {}
            error_code = getattr(tool_result, "error_code", "")
            step.tool_results.append(
                {
                    "name": name,
                    "ok": ok,
                    "error_code": error_code,
                    "text_preview": (text or "")[:200],
                }
            )
            new_history.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id", name),
                    "content": text or json.dumps(data, ensure_ascii=False)[:8000],
                }
            )

        steps.append(step)

    elapsed = int((time.perf_counter() - started) * 1000)
    if stopped_reason == "max_steps" and not answer:
        answer = "Достигнут лимит шагов планировщика."

    return PlannerTurn(
        answer=answer,
        steps=steps,
        history=new_history,
        stopped_reason=stopped_reason,
        error=error_text,
        elapsed_ms=elapsed,
    )


def stream_turn(
    user_message: str,
    *,
    history: list[dict[str, Any]] | None = None,
    system_prompt: str = SYSTEM_PROMPT,
    max_steps: int = 8,
    llm_fn: PlannerLLM | None = None,
    execute_fn: ToolExecute | None = None,
    tools_list: list[dict[str, Any]] | None = None,
):
    """Run the planner and yield per-step JSON-serialisable events.

    Used by ``POST /api/chat/stream`` (PR-C) to surface progress in real
    time. Each yielded event is a ``dict`` with a ``type`` field:

    - ``{"type": "start", ...}``
    - ``{"type": "step", "step": {...}}``
    - ``{"type": "tool", "name": ..., "ok": ..., "text_preview": ...}``
    - ``{"type": "final", "answer": ..., "stopped_reason": ...}``
    - ``{"type": "error", "error": ...}``
    """
    turn = run_turn(
        user_message,
        history=history,
        system_prompt=system_prompt,
        max_steps=max_steps,
        llm_fn=llm_fn,
        execute_fn=execute_fn,
        tools_list=tools_list,
    )
    yield {"type": "start", "user_message": user_message}
    for step in turn.steps:
        yield {
            "type": "step",
            "index": step.index,
            "assistant_content": step.assistant_content,
            "tool_calls": [tc.get("function", {}).get("name", "") for tc in step.tool_calls],
        }
        for tr in step.tool_results:
            yield {"type": "tool", **tr}
    if turn.stopped_reason == "error":
        yield {"type": "error", "error": turn.error}
    yield {
        "type": "final",
        "answer": turn.answer,
        "stopped_reason": turn.stopped_reason,
        "elapsed_ms": turn.elapsed_ms,
    }
