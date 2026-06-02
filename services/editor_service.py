# health_rag_v6/services/editor_service.py
# Editor pipeline (improve_text) with citation-guard and sufficiency-aware refusal.

"""
services.editor_service
=======================

Ported from v5.1 ``agent_tools.improve_text`` and hardened with two
guard rails (see ADR-005):

1. **Sufficiency guard.** If the input text looks like the
   retrieval-insufficient refusal emitted by
   :func:`services.retrieval_service.answer`, we refuse to edit and
   return the original text + a clear reason. There is nothing to
   "improve" — the upstream retrieval failed and editing risks
   smoothing over the refusal language.
2. **Citation guard.** When the input contains ``[N]`` numeric
   references, the strict variant of the editor prompt
   (:data:`prompts.editor.PROMPT_EDITOR_STRICT_CITATIONS`) is used and
   :mod:`services.validation_service` checks that the LLM output kept
   every reference without inventing new ones.

Public API
----------
:func:`improve_text` returns a :class:`models.edit_result.EditResult`
that downstream callers (orchestrator, tool_registry, save_draft in
PR-E) can serialise straight to JSON. The function is fully
dependency-injectable through the ``complete_fn`` argument so unit
tests do not need an LLM.
"""

from __future__ import annotations

import time
from typing import Callable

import bootstrap  # noqa: F401 — shared path

from adapters import llm_adapter
from models.edit_result import CitationDiff, EditResult
from prompts.editor import PROMPT_EDITOR, PROMPT_EDITOR_STRICT_CITATIONS
from services.validation_service import (
    build_citation_diff,
    detect_sufficiency_refusal,
    has_citations,
    validate_citations_preserved,
)

CompleteFn = Callable[..., str]

_DEFAULT_MAX_TOKENS = 8192
_DEFAULT_TEMPERATURE = 0.3


def _empty_diff(text: str) -> CitationDiff:
    return build_citation_diff(text, text)


def _build_user_message(text: str, instructions: str) -> str:
    return f"ИНСТРУКЦИИ:\n{instructions}\n\nТЕКСТ:\n{text}"


def improve_text(
    text: str,
    instructions: str,
    *,
    model: str | None = None,
    max_tokens: int = _DEFAULT_MAX_TOKENS,
    temperature: float = _DEFAULT_TEMPERATURE,
    citation_guard: bool = True,
    allow_added_citations: bool = False,
    complete_fn: CompleteFn | None = None,
) -> EditResult:
    """Edit ``text`` according to ``instructions``.

    Args:
        text: The draft to edit (typically a RAG answer or manual draft).
        instructions: Plain-language change request.
        model: Optional LLM override. Defaults to ``llm_adapter`` resolution.
        max_tokens, temperature: LLM sampling controls.
        citation_guard: If ``True`` (default) and the input contains
            ``[N]`` references, use the strict prompt and validate that
            no citations are dropped or invented. If validation fails,
            the original text is returned and ``accepted=False``.
        allow_added_citations: Permit the editor to add new ``[N]``
            references (used when the caller has explicitly extended the
            source bibliography).
        complete_fn: Injection point for tests; signature matches
            :func:`adapters.llm_adapter.complete`.

    Returns:
        :class:`models.edit_result.EditResult`.
    """
    started = time.perf_counter()
    original = text or ""
    instructions = (instructions or "").strip()

    if not original.strip():
        return EditResult(
            text="",
            accepted=False,
            reason="empty_input",
            citation_diff=_empty_diff(""),
            warnings=["empty input text"],
            prompt_mode="default",
            model=model or "",
            original_text="",
        )

    if not instructions:
        return EditResult(
            text=original,
            accepted=False,
            reason="empty_instructions",
            citation_diff=_empty_diff(original),
            warnings=["empty instructions"],
            prompt_mode="default",
            model=model or "",
            original_text=original,
        )

    refusal = detect_sufficiency_refusal(original)
    if not refusal.ok and refusal.reason == "retrieval_insufficient":
        return EditResult(
            text=original,
            accepted=False,
            reason="retrieval_insufficient",
            citation_diff=_empty_diff(original),
            warnings=[
                "Input looks like a retrieval-insufficient refusal — editor will not smooth it over."
            ],
            prompt_mode="default",
            model=model or "",
            original_text=original,
        )

    prompt_mode = "strict_citations" if (citation_guard and has_citations(original)) else "default"
    system_prompt = (
        PROMPT_EDITOR_STRICT_CITATIONS if prompt_mode == "strict_citations" else PROMPT_EDITOR
    )
    runner = complete_fn or llm_adapter.complete

    try:
        edited = runner(
            system_prompt,
            _build_user_message(original, instructions),
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except Exception as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        return EditResult(
            text=original,
            accepted=False,
            reason="llm_error",
            citation_diff=_empty_diff(original),
            warnings=[],
            prompt_mode=prompt_mode,
            model=model or "",
            elapsed_ms=elapsed,
            original_text=original,
            error=str(exc),
        )

    edited = (edited or "").strip()
    elapsed = int((time.perf_counter() - started) * 1000)

    if not edited:
        return EditResult(
            text=original,
            accepted=False,
            reason="empty_llm_response",
            citation_diff=_empty_diff(original),
            warnings=["LLM returned an empty completion"],
            prompt_mode=prompt_mode,
            model=model or "",
            elapsed_ms=elapsed,
            original_text=original,
        )

    diff = build_citation_diff(original, edited)
    warnings: list[str] = []

    if citation_guard and prompt_mode == "strict_citations":
        verdict = validate_citations_preserved(
            original,
            edited,
            allow_added=allow_added_citations,
        )
        if not verdict.ok:
            warnings.append(verdict.details or verdict.reason)
            return EditResult(
                text=original,
                accepted=False,
                reason=verdict.reason,
                citation_diff=diff,
                warnings=warnings,
                prompt_mode=prompt_mode,
                model=model or "",
                elapsed_ms=elapsed,
                original_text=original,
            )

    if diff.added and not allow_added_citations:
        warnings.append(f"unexpected new citations: {list(diff.added)}")
    if diff.removed:
        warnings.append(f"removed citations: {list(diff.removed)}")

    return EditResult(
        text=edited,
        accepted=True,
        reason="ok",
        citation_diff=diff,
        warnings=warnings,
        prompt_mode=prompt_mode,
        model=model or "",
        elapsed_ms=elapsed,
        original_text=original,
    )


__all__ = ["improve_text"]
