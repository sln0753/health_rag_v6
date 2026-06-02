# health_rag_v6/services/iterative_rag_service.py
# Iterative RAG tab — multi-round RAG with human-in-the-loop selection.

"""
services.iterative_rag_service
==============================

Modular port of the legacy ``api/server.py:2466-2765`` iterative RAG
loop. Each iteration:

1. Runs a RAG query (delegates to
   :func:`services.retrieval_service.answer`).
2. Parses "Открытые вопросы" out of the answer using the legacy regex.
3. Pushes the questions on the SSE bus and blocks until the user
   selects via :func:`select_questions`.
4. Collects sources for the selected questions through the existing
   :func:`services.collect_service.collect_articles` hook.
5. Repeats until the user stops or no new chunks appear.

State lives on the singleton :class:`IterativeState` object — easy to
unit-test by injecting a fake state.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, make_event
from services.job_runner import JobSlot, get_runner


_CHANNEL = "iterative"


@dataclass
class IterativeState:
    status: str = "idle"  # idle | running_rag | waiting | collecting | done | error
    iteration: int = 0
    questions: list[str] = field(default_factory=list)
    selected: list[str] = field(default_factory=list)
    chunks_before: int = 0
    chunks_after: int = 0
    last_answer: str = ""
    error: str | None = None
    selection_event: threading.Event = field(default_factory=threading.Event)
    stop_flag: bool = False

    def reset(self) -> None:
        self.status = "idle"
        self.iteration = 0
        self.questions = []
        self.selected = []
        self.chunks_before = 0
        self.chunks_after = 0
        self.last_answer = ""
        self.error = None
        self.stop_flag = False
        self.selection_event.clear()

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "iteration": self.iteration,
            "questions": list(self.questions),
            "chunks_before": self.chunks_before,
            "chunks_after": self.chunks_after,
            "error": self.error,
        }


_STATE = IterativeState()


def reset_state() -> None:
    _STATE.reset()


def get_state() -> IterativeState:
    return _STATE


def status() -> dict[str, Any]:
    return _STATE.to_dict()


_QUESTIONS_HEADER = re.compile(
    r"##\s*\d*\.?\s*Открытые вопросы.*?\n(.*?)(?=\n##|\Z)",
    re.DOTALL | re.IGNORECASE,
)


def parse_open_questions(full_text: str) -> list[str]:
    """Extract bullet-style open questions from an LLM answer."""
    if not full_text:
        return []
    marker = _QUESTIONS_HEADER.search(full_text)
    if not marker:
        return []
    out: list[str] = []
    bullet_re = re.compile(r"^(?:[-•*]\s+|\d+[.)]\s*)")
    for line in marker.group(1).splitlines():
        line = line.strip()
        line = bullet_re.sub("", line).strip()
        if line and line.endswith("?") and len(line) > 15:
            out.append(line)
    return out


def select_questions(questions: list[str]) -> dict[str, Any]:
    """User-supplied selection. Empty list = stop the loop."""
    if not questions:
        _STATE.stop_flag = True
        _STATE.selected = []
    else:
        _STATE.selected = [str(q).strip() for q in questions if str(q).strip()]
    _STATE.selection_event.set()
    return {"ok": True, "selected": len(_STATE.selected)}


def stop() -> dict[str, Any]:
    _STATE.stop_flag = True
    _STATE.selection_event.set()
    runner = get_runner()
    slot = runner.slot(_CHANNEL)
    if slot.is_running():
        slot.request_stop()
    get_bus(_CHANNEL).publish(make_event("⛔ Остановка итеративного RAG…", level="warn"))
    return {"ok": True, "status": "stopping"}


def start(
    *,
    query: str,
    topic: str | None = None,
    sources: list[str] | None = None,
    model: str | None = None,
    max_per_query: int = 10,
    n_results: int = 64,
    max_tokens: int = 8192,
) -> dict[str, Any]:
    query = (query or "").strip()
    if not query:
        return {"ok": False, "reason": "query_required"}

    bus = get_bus(_CHANNEL)
    runner = get_runner()
    if runner.slot(_CHANNEL).is_running():
        return {"ok": False, "reason": "already_running"}
    if _STATE.status in {"running_rag", "waiting", "collecting"}:
        return {"ok": False, "reason": "already_running"}

    bus.clear()
    _STATE.reset()
    _STATE.status = "running_rag"

    def _target(slot: JobSlot) -> dict[str, Any]:
        return _run_loop(
            slot=slot,
            bus=bus,
            query=query,
            topic=topic,
            sources=sources or ["pubmed", "arxiv"],
            model=model,
            max_per_query=max_per_query,
            n_results=n_results,
            max_tokens=max_tokens,
        )

    runner.submit(_CHANNEL, _target)
    return {"ok": True, "status": "started"}


def _run_loop(
    *,
    slot: JobSlot,
    bus,
    query: str,
    topic: str | None,
    sources: list[str],
    model: str | None,
    max_per_query: int,
    n_results: int,
    max_tokens: int,
) -> dict[str, Any]:
    def emit(msg: str, *, level: str = "info", done: bool = False, **extra: Any) -> None:
        bus.publish(make_event(msg, level=level, done=done, **extra))

    try:
        from services.retrieval_service import answer as rag_answer
    except Exception as exc:  # pragma: no cover - retrieval should be importable in v6
        emit(f"❌ Retrieval недоступен: {exc}", level="error", done=True, error=True)
        _STATE.status = "error"
        _STATE.error = str(exc)
        return {"ok": False, "error": str(exc)}

    iteration = 0
    while not _STATE.stop_flag and not slot.should_stop():
        iteration += 1
        _STATE.iteration = iteration
        _STATE.status = "running_rag"
        emit(f"🔄 ИТЕРАЦИЯ {iteration}", level="section")

        chunks_before = _safe_count_chunks()
        _STATE.chunks_before = chunks_before
        emit(f"  База знаний: {chunks_before} чанков")

        try:
            res = rag_answer(
                question=query,
                topics=[topic] if topic else None,
                model=model,
                n_results=n_results,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            emit(f"  ❌ Ошибка RAG: {exc}", level="error", done=True, error=True)
            _STATE.status = "error"
            _STATE.error = str(exc)
            return {"ok": False, "error": str(exc)}

        text = res.text or ""
        _STATE.last_answer = text
        emit("", level="answer", answer=text)

        questions = parse_open_questions(text)
        _STATE.questions = questions
        _STATE.chunks_after = _safe_count_chunks()

        if not questions:
            emit("  ℹ Открытых вопросов не найдено. Цикл завершён.")
            break

        emit(
            f"  📋 Найдено {len(questions)} открытых вопросов",
            level="questions",
            questions=questions,
        )

        _STATE.status = "waiting"
        _STATE.selected = []
        _STATE.selection_event.clear()
        emit("  ⏳ Ожидаю выбор вопросов...", level="waiting", questions=questions)
        _STATE.selection_event.wait()

        if _STATE.stop_flag or not _STATE.selected:
            emit("  ⛔ Цикл остановлен пользователем.", level="warn")
            break

        selected = list(_STATE.selected)
        _STATE.status = "collecting"
        emit(f"📥 Сбор источников по {len(selected)} вопросам...")
        total_new = 0
        for q in selected:
            if _STATE.stop_flag or slot.should_stop():
                break
            total_new += _collect_for_question(
                q,
                topic=topic or "iterative",
                sources=sources,
                max_per_query=max_per_query,
                emit=emit,
            )

        emit(f"  Итого новых чанков: {total_new}")
        if total_new == 0:
            emit("  ⚠ Новых данных не найдено. Завершаю цикл.", level="warn")
            break

    _STATE.status = "done"
    emit(f"✅ Итеративный RAG завершён. Итераций: {iteration}", done=True)
    return {"ok": True, "iterations": iteration}


def _safe_count_chunks() -> int:
    try:
        from knowledge_base.vector_store import get_vector_store  # type: ignore[import-not-found]

        store = get_vector_store()
        return int(store.count())
    except Exception:
        return 0


def _collect_for_question(
    question: str,
    *,
    topic: str,
    sources: list[str],
    max_per_query: int,
    emit,
) -> int:
    """Delegate per-question source collection to services.collect_service."""
    emit(f"  🔎 Сбор: «{question[:65]}»")
    try:
        from services.collect_service import collect_articles

        outcome = collect_articles(
            topics=[topic] if topic else None,
            sources=sources,
            pubmed_queries=[question] if "pubmed" in sources else None,
            core_queries=[question] if "core" in sources else None,
            max_per_query=max_per_query,
        )
    except Exception as exc:
        emit(f"  ⚠ Сбор не удался: {exc}", level="warn")
        return 0

    added = 0
    if isinstance(outcome, dict):
        added = int(outcome.get("added") or 0)
    emit(f"  → чанков добавлено: {added}")
    return added


__all__ = [
    "IterativeState",
    "get_state",
    "parse_open_questions",
    "reset_state",
    "select_questions",
    "start",
    "status",
    "stop",
]
