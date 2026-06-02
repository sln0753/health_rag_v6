# health_rag_v6/models/edit_result.py
# DTOs for editor_service.improve_text (result + citation diff).

"""
models.edit_result
==================

Structured outputs for the editor pipeline (PR-D). Two dataclasses:

- :class:`CitationDiff` — symmetric difference between citations present
  in the input vs the LLM output, plus a verdict bit.
- :class:`EditResult` — full editor outcome: the (possibly rejected)
  text, the chosen prompt mode, diff, warnings, and provenance.

Both are immutable dataclasses with ``to_dict()`` helpers so the
orchestrator can put them straight into a :class:`models.tool_result.ToolResult`
payload or stream them over SSE without extra serialization glue.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CitationDiff:
    """Difference between citation sets ``before`` and ``after``."""

    before: tuple[int, ...]
    after: tuple[int, ...]
    removed: tuple[int, ...]
    added: tuple[int, ...]
    preserved: tuple[int, ...]

    @property
    def is_clean(self) -> bool:
        """``True`` when no citations were dropped or invented."""
        return not self.removed and not self.added

    def to_dict(self) -> dict[str, Any]:
        return {
            "before": list(self.before),
            "after": list(self.after),
            "removed": list(self.removed),
            "added": list(self.added),
            "preserved": list(self.preserved),
            "is_clean": self.is_clean,
        }


@dataclass(frozen=True)
class EditResult:
    """Outcome of a single :func:`services.editor_service.improve_text` call."""

    text: str  # Edited text (may equal the original on rejection).
    accepted: bool  # ``False`` if citation guard rejected the LLM output.
    reason: str  # "ok" | "citations_dropped" | "citations_invented" |
    #             "citation_guard_disabled" | "empty_input" | "llm_error" | ...
    citation_diff: CitationDiff
    warnings: list[str] = field(default_factory=list)
    prompt_mode: str = "default"  # "default" | "strict_citations"
    model: str = ""
    elapsed_ms: int = 0
    original_text: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "accepted": self.accepted,
            "reason": self.reason,
            "citation_diff": self.citation_diff.to_dict(),
            "warnings": list(self.warnings),
            "prompt_mode": self.prompt_mode,
            "model": self.model,
            "elapsed_ms": self.elapsed_ms,
            "original_text": self.original_text,
            "error": self.error,
        }


__all__ = ["CitationDiff", "EditResult"]
