# health_rag_v6/models/retrieval_trace.py
# Diagnostic trace of a single retrieval call (returned alongside the answer).

"""
models.retrieval_trace
======================

Lightweight diagnostic record returned by ``services.retrieval_service.answer``
so callers (chat endpoint, planner, tests) can see *why* the retrieval did or
did not produce an answer without re-running the search.

The trace is also what powers the sufficiency gate explanation: when the
service refuses to answer (too few chunks, top distance too high), the trace
holds ``sufficient = False`` and ``reason`` describes the trigger.

Top distance reporting
----------------------
``top_distance`` is the cosine distance of the best hit (0.0 = identical,
1.0 = orthogonal). It is computed as ``1 - top_chunk.score`` and is the
quantity compared against ``Settings.retrieval_max_distance``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class RetrievalTrace:
    """Per-call retrieval diagnostics."""

    query: str
    mode: str  # "vector" today
    n_requested: int
    n_returned: int
    topics: list[str] = field(default_factory=list)
    top_score: float = 0.0
    top_distance: float = 1.0
    sufficient: bool = False
    reason: str = ""
    elapsed_ms: int = 0
    min_chunks: int = 0
    max_distance: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
