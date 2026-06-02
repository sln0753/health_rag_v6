# health_rag_v6/services/retrieval_service.py
# Vector-mode RAG with sufficiency gate, citation provenance, and trace.

"""
services.retrieval_service
==========================

Core RAG entry point used by:

- ``services.chat_service`` — for ``POST /api/chat``.
- ``orchestrator.tool_registry`` — exposed to the planner as ``query_rag``.
- Future PR-C planner — multi-step turns.

Pipeline
--------
1. Search the shared vector store via ``adapters.vector_store_adapter``.
2. Sufficiency gate (``Settings.retrieval_min_chunks`` / ``retrieval_max_distance``):
   * 0 chunks → ``not_found``.
   * len < ``min_chunks`` → ``not_enough_chunks``.
   * top chunk distance > ``max_distance`` → ``low_similarity``.
3. If sufficient, build a numbered context (dedup by ``title``), call
   ``adapters.llm_adapter.complete`` with ``prompts.PROMPT_RAG`` and return
   the answer along with a ``Provenance`` and a ``RetrievalTrace``.

Return shape (`AnswerResult.to_dict()`)
---------------------------------------
::

    {
      "text": str,                # the model answer (or the refusal message)
      "sufficient": bool,
      "reason": str,              # empty when sufficient; gate code otherwise
      "citations": list[dict],    # [{num, source, title, url, year, journal, pmid}, ...]
      "provenance": dict,         # full Provenance.to_dict()
      "trace": dict,              # RetrievalTrace.to_dict()
      "elapsed_ms": int,
      "model": str,
    }

Stateless, dependency-injectable
--------------------------------
All external dependencies (search adapter, llm adapter, settings) can be
overridden via keyword arguments so unit tests do not hit Chroma / Ollama.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

import bootstrap  # noqa: F401 — shared path

from adapters import llm_adapter, vector_store_adapter
from app_core.config import Settings, get_settings
from models.provenance import Citation, Provenance, RetrievedChunk
from models.retrieval_trace import RetrievalTrace
from prompts.rag import PROMPT_RAG, PROMPT_RAG_INSUFFICIENT


SearchFn = Callable[..., list[RetrievedChunk]]
CompleteFn = Callable[..., str]


@dataclass(frozen=True)
class AnswerResult:
    """Structured result returned by :func:`answer`."""

    text: str
    sufficient: bool
    reason: str
    citations: list[Citation]
    provenance: Provenance
    trace: RetrievalTrace
    elapsed_ms: int
    model: str
    chunks: list[RetrievedChunk] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "sufficient": self.sufficient,
            "reason": self.reason,
            "citations": [c.to_dict() for c in self.citations],
            "provenance": self.provenance.to_dict(),
            "trace": self.trace.to_dict(),
            "elapsed_ms": self.elapsed_ms,
            "model": self.model,
        }


def _build_context(chunks: list[RetrievedChunk]) -> tuple[str, list[Citation], list[RetrievedChunk]]:
    """Numbered context with dedup by title; returns context, citations, used chunks.

    The numbering matches v5 ``query_rag``: a citation gets the same ``[N]``
    across chunks that share a title.
    """
    seen: dict[str, int] = {}
    citations: list[Citation] = []
    used: list[RetrievedChunk] = []
    parts: list[str] = []

    for chunk in chunks:
        title_key = chunk.title or chunk.text[:120]
        if title_key in seen:
            num = seen[title_key]
        else:
            num = len(citations) + 1
            seen[title_key] = num
            citations.append(Citation.from_chunk(num, chunk))
            used.append(chunk)

        header_bits = [f"[{num}]", chunk.source or "unknown"]
        if chunk.title:
            header_bits.append(chunk.title[:80])
        if chunk.topic:
            header_bits.append(f"topic={chunk.topic}")
        if chunk.url:
            header_bits.append(chunk.url)
        header = " | ".join(header_bits)
        parts.append(f"{header}\n{chunk.text}")

    return "\n\n---\n\n".join(parts), citations, used


def _evaluate_sufficiency(
    chunks: list[RetrievedChunk],
    *,
    min_chunks: int,
    max_distance: float,
) -> tuple[bool, str]:
    """Returns (sufficient, reason_code). Empty reason when sufficient."""
    if not chunks:
        return False, "not_found"
    if len(chunks) < max(1, min_chunks):
        return False, "not_enough_chunks"
    top_distance = chunks[0].distance
    if top_distance > max_distance:
        return False, "low_similarity"
    return True, ""


def answer(
    question: str,
    *,
    topics: list[str] | None = None,
    n_results: int | None = None,
    model: str | None = None,
    max_tokens: int | None = None,
    settings: Settings | None = None,
    search_fn: SearchFn | None = None,
    complete_fn: CompleteFn | None = None,
) -> AnswerResult:
    """Run vector-mode RAG and return a structured answer.

    Args:
        question: User question.
        topics: Optional list of topic keys to scope retrieval.
        n_results: Override for the retrieval breadth (defaults to settings).
        model: Override for the answer model (defaults to settings).
        max_tokens: Override for the LLM output budget (defaults to settings).
        settings: Injected settings (for tests).
        search_fn: Injected search callable; defaults to ``vector_store_adapter.search``.
        complete_fn: Injected LLM call; defaults to ``llm_adapter.complete``.

    Returns:
        ``AnswerResult``.
    """
    cfg = settings or get_settings()
    search = search_fn or vector_store_adapter.search
    llm_complete = complete_fn or llm_adapter.complete

    n_req = n_results if n_results is not None else cfg.retrieval_n_results
    chosen_model = (model or cfg.retrieval_default_model or "qwen3.5:9b").strip()
    token_budget = max_tokens if max_tokens is not None else cfg.retrieval_max_tokens
    topics_list = list(topics or [])

    started = time.perf_counter()
    chunks = list(search(question, topics=topics_list or None, n_results=n_req))
    sufficient, reason = _evaluate_sufficiency(
        chunks,
        min_chunks=cfg.retrieval_min_chunks,
        max_distance=cfg.retrieval_max_distance,
    )

    top_score = chunks[0].score if chunks else 0.0
    top_distance = chunks[0].distance if chunks else 1.0

    if not sufficient:
        trace = RetrievalTrace(
            query=question,
            mode="vector",
            n_requested=n_req,
            n_returned=len(chunks),
            topics=topics_list,
            top_score=top_score,
            top_distance=top_distance,
            sufficient=False,
            reason=reason,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            min_chunks=cfg.retrieval_min_chunks,
            max_distance=cfg.retrieval_max_distance,
        )
        provenance = Provenance.build(citations=[], model=chosen_model, mode="vector")
        return AnswerResult(
            text=PROMPT_RAG_INSUFFICIENT,
            sufficient=False,
            reason=reason,
            citations=[],
            provenance=provenance,
            trace=trace,
            elapsed_ms=trace.elapsed_ms,
            model=chosen_model,
            chunks=chunks,
        )

    context, citations, used_chunks = _build_context(chunks)
    user_prompt = f"Контекст:\n{context}\n\nВопрос: {question}"

    text = llm_complete(
        PROMPT_RAG,
        user_prompt,
        model=chosen_model,
        temperature=cfg.retrieval_temperature,
        max_tokens=token_budget,
    )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    trace = RetrievalTrace(
        query=question,
        mode="vector",
        n_requested=n_req,
        n_returned=len(chunks),
        topics=topics_list,
        top_score=top_score,
        top_distance=top_distance,
        sufficient=True,
        reason="",
        elapsed_ms=elapsed_ms,
        min_chunks=cfg.retrieval_min_chunks,
        max_distance=cfg.retrieval_max_distance,
    )
    provenance = Provenance.build(citations=citations, model=chosen_model, mode="vector")

    return AnswerResult(
        text=(text or "").strip(),
        sufficient=True,
        reason="",
        citations=citations,
        provenance=provenance,
        trace=trace,
        elapsed_ms=elapsed_ms,
        model=chosen_model,
        chunks=used_chunks,
    )
