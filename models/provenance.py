# health_rag_v6/models/provenance.py
# Typed retrieval evidence: a chunk pulled from the vector store and its citation form.

"""
models.provenance
=================

DTOs describing what was retrieved from the vector store and how it appears
in the final answer's citation block.

Three layers
------------
1. ``RetrievedChunk`` — a single hit from ``VectorStore.search``: raw text,
   score, and the surfaced metadata fields used by retrieval / citation.
2. ``Citation`` — a numbered, de-duplicated reference produced from one or
   more chunks of the same source (``title`` is the dedup key).
3. ``Provenance`` — the full evidence bundle attached to an answer:
   the citation list, the answer model, retrieval mode, and timestamp.

The shapes are intentionally close to the dicts already used by v5 /
``query_rag.py`` so PR-C's planner can serialize them without conversion.

All classes are frozen dataclasses with ``to_dict()`` for JSON serialization.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class RetrievedChunk:
    """One result from a vector-store search.

    Fields mirror the canonical ``VectorStore.search`` payload plus a flat
    view of the metadata fields that PR-B retrieval / citation logic needs.
    """

    text: str
    score: float
    source: str = ""
    topic: str = ""
    title: str = ""
    url: str = ""
    year: str = ""
    journal: str = ""
    pmid: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_search_hit(cls, hit: dict[str, Any]) -> "RetrievedChunk":
        """Build from the dict shape returned by ``VectorStore.search``."""
        meta = hit.get("metadata") or {}
        return cls(
            text=str(hit.get("text", "")),
            score=float(hit.get("score", 0.0)),
            source=str(meta.get("source", "")),
            topic=str(meta.get("topic", "")),
            title=str(meta.get("title", "")),
            url=str(meta.get("url", "")),
            year=str(meta.get("year", "")),
            journal=str(meta.get("journal", "")),
            pmid=str(meta.get("pmid", "")),
            metadata=dict(meta),
        )

    @property
    def distance(self) -> float:
        """Cosine distance derived from ``score`` (``1 - score``)."""
        return max(0.0, 1.0 - self.score)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Citation:
    """A numbered reference that appears as ``[num]`` in the answer."""

    num: int
    source: str
    title: str
    url: str = ""
    year: str = ""
    journal: str = ""
    pmid: str = ""

    @classmethod
    def from_chunk(cls, num: int, chunk: RetrievedChunk) -> "Citation":
        return cls(
            num=num,
            source=chunk.source or "unknown",
            title=chunk.title or "(без названия)",
            url=chunk.url,
            year=chunk.year,
            journal=chunk.journal,
            pmid=chunk.pmid,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Provenance:
    """Evidence bundle attached to a RAG answer."""

    citations: list[Citation]
    model: str
    mode: str  # "vector" today; "hippo" / "hybrid" land in PR-C
    retrieved_at: str  # ISO-8601 UTC

    @classmethod
    def build(
        cls,
        citations: list[Citation],
        *,
        model: str,
        mode: str = "vector",
        retrieved_at: str | None = None,
    ) -> "Provenance":
        ts = retrieved_at or datetime.now(tz=timezone.utc).isoformat()
        return cls(citations=list(citations), model=model, mode=mode, retrieved_at=ts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "citations": [c.to_dict() for c in self.citations],
            "model": self.model,
            "mode": self.mode,
            "retrieved_at": self.retrieved_at,
        }
