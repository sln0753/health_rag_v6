# health_rag_v6/cli.py
# Local REPL for smoke-testing the v5.1 modular planner without Telegram/HTTP.

"""
cli
===

Tiny REPL on top of :mod:`orchestrator.planner`. Useful for:

- Verifying the planner loop without spinning up FastAPI.
- Manual exploration of tool dispatch (collect / RAG / status).
- Parity smoke checks against the v5.1 legacy agent (the message format
  on screen mirrors v5.1's ``agent.run`` output).

Run with::

    cd health_rag_v6 && python -m cli

The REPL uses ``orchestrator.planner.run_turn`` synchronously per user
input. ``stream_turn`` is exposed via ``cli --stream`` for debug logs.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bootstrap  # noqa: F401

from orchestrator.planner import run_turn, stream_turn
from prompts import SYSTEM_PROMPT


def _print_banner(version: str) -> None:
    print("=" * 60)
    print(f"  Health RAG v{version} | modular planner (single port)")
    print("  'выход' / 'exit' / Ctrl+C — закрыть REPL")
    print("=" * 60)


def _format_step(step: Any) -> str:
    pieces: list[str] = []
    if step.tool_calls:
        names = ", ".join(tc.get("function", {}).get("name", "?") for tc in step.tool_calls)
        pieces.append(f"  → tools: {names}")
    for tr in step.tool_results:
        status = "ok" if tr.get("ok") else (tr.get("error_code") or "error")
        preview = (tr.get("text_preview") or "").splitlines()[0][:120]
        pieces.append(f"  ← {tr.get('name')}: {status} | {preview}")
    return "\n".join(pieces)


def run(stream: bool = False) -> int:
    from version import APPLICATION_VERSION

    _print_banner(APPLICATION_VERSION)
    history: list[dict] = []
    while True:
        try:
            user_input = input("Вы: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nДо свидания!")
            return 0
        if not user_input:
            continue
        if user_input.lower() in {"выход", "exit", "quit"}:
            print("До свидания!")
            return 0

        try:
            if stream:
                events_iter = stream_turn(
                    user_input,
                    history=history or [{"role": "system", "content": SYSTEM_PROMPT}],
                )
                answer = ""
                for event in events_iter:
                    if event["type"] == "step":
                        names = ", ".join(event.get("tool_calls") or []) or "—"
                        print(f"  · step {event.get('index')}: {names}")
                    elif event["type"] == "tool":
                        status = "ok" if event.get("ok") else (event.get("error_code") or "error")
                        preview = (event.get("text_preview") or "").splitlines()[0][:120]
                        print(f"  ← {event.get('name')}: {status} | {preview}")
                    elif event["type"] == "final":
                        answer = event.get("answer", "")
                        print(f"\nАгент: {answer}\n")
                    elif event["type"] == "error":
                        print(f"\n[ошибка планировщика]: {event.get('error')}\n")
                turn_history = history  # streaming mode does not mutate history here
                _ = answer
            else:
                turn = run_turn(user_input, history=history)
                for step in turn.steps:
                    rendered = _format_step(step)
                    if rendered:
                        print(rendered)
                if turn.stopped_reason == "error":
                    print(f"\n[ошибка планировщика]: {turn.error}\n")
                else:
                    print(f"\nАгент: {turn.answer}\n")
                turn_history = turn.history
            history = turn_history
        except KeyboardInterrupt:
            print("\n[прервано]\n")
            continue
        except Exception as exc:
            print(f"\n[ошибка REPL]: {exc}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Health RAG v5.1 — local REPL")
    parser.add_argument(
        "--stream",
        action="store_true",
        help="Use orchestrator.planner.stream_turn (verbose per-step output).",
    )
    args = parser.parse_args(argv)
    return run(stream=args.stream)


if __name__ == "__main__":
    sys.exit(main())
