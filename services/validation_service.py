# health_rag_v6/services/validation_service.py
# Citation extraction, diff and guard rails (sufficiency + integrity).

"""
services.validation_service
===========================

Pure-function utilities that protect the editor pipeline from common LLM
failure modes:

- Silently dropping ``[N]`` citations during prose rewrites.
- Inventing new numeric references that were not in the source.
- Editing a RAG answer that was flagged ``retrieval_insufficient`` by
  :mod:`services.retrieval_service`.

The module is dependency-free (regex + small dataclasses) so it is safe
to import from any service or adapter and trivial to unit-test.

Public surface
--------------
- :func:`extract_citations` — sorted unique list of ``N`` from ``[N]``.
- :func:`build_citation_diff` — :class:`models.edit_result.CitationDiff`.
- :func:`validate_citations_preserved` — boolean + reason.
- :func:`detect_sufficiency_refusal` — recognise a refusal block emitted
  by :func:`services.retrieval_service.answer` when retrieval is below
  the sufficiency gate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from models.edit_result import CitationDiff

_CITATION_RE = re.compile(r"\[(\d+)\]")

# Markers produced by services.retrieval_service when retrieval fails the gate.
_REFUSAL_MARKERS: tuple[str, ...] = (
    "Недостаточно данных",
    "retrieval_insufficient",
    "not enough chunks",
)


@dataclass(frozen=True)
class ValidationResult:
    """Boolean verdict with a stable ``reason`` code."""

    ok: bool
    reason: str  # "ok" | "citations_dropped" | "citations_invented" | "no_citations" | …
    details: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"ok": self.ok, "reason": self.reason, "details": self.details}


def extract_citations(text: str) -> list[int]:
    """Return sorted unique citation numbers from ``[N]`` markers."""
    if not text:
        return []
    found: set[int] = set()
    for match in _CITATION_RE.finditer(text):
        try:
            found.add(int(match.group(1)))
        except ValueError:
            continue
    return sorted(found)


def build_citation_diff(before: str, after: str) -> CitationDiff:
    """Compute the symmetric difference between citation sets."""
    before_nums = extract_citations(before)
    after_nums = extract_citations(after)
    before_set = set(before_nums)
    after_set = set(after_nums)
    removed = tuple(sorted(before_set - after_set))
    added = tuple(sorted(after_set - before_set))
    preserved = tuple(sorted(before_set & after_set))
    return CitationDiff(
        before=tuple(before_nums),
        after=tuple(after_nums),
        removed=removed,
        added=added,
        preserved=preserved,
    )


def validate_citations_preserved(
    before: str,
    after: str,
    *,
    allow_added: bool = False,
) -> ValidationResult:
    """Verify that the editor did not drop or invent ``[N]`` references.

    Args:
        before: Original text (e.g. RAG answer).
        after: Edited text returned by the LLM.
        allow_added: When ``True``, only `removed` triggers failure;
            useful for instructions that explicitly request additional
            references the editor has the source for.
    """
    diff = build_citation_diff(before, after)
    if diff.removed:
        return ValidationResult(
            ok=False,
            reason="citations_dropped",
            details=f"removed={list(diff.removed)}",
        )
    if not allow_added and diff.added:
        return ValidationResult(
            ok=False,
            reason="citations_invented",
            details=f"added={list(diff.added)}",
        )
    return ValidationResult(ok=True, reason="ok")


def has_citations(text: str) -> bool:
    """``True`` if the text contains at least one ``[N]`` reference."""
    return bool(_CITATION_RE.search(text or ""))


def detect_sufficiency_refusal(text: str) -> ValidationResult:
    """Detect a sufficiency-gate refusal block in RAG output.

    Returns ``ok=False, reason='retrieval_insufficient'`` when the text
    looks like the deterministic refusal message from
    :data:`prompts.rag.PROMPT_RAG_INSUFFICIENT`; otherwise ``ok=True``.
    """
    if not text:
        return ValidationResult(ok=False, reason="empty_input")
    lowered = text[:600].lower()
    for marker in _REFUSAL_MARKERS:
        if marker.lower() in lowered:
            return ValidationResult(
                ok=False,
                reason="retrieval_insufficient",
                details=marker,
            )
    return ValidationResult(ok=True, reason="ok")


__all__ = [
    "ValidationResult",
    "build_citation_diff",
    "detect_sufficiency_refusal",
    "extract_citations",
    "has_citations",
    "validate_citations_preserved",
]
