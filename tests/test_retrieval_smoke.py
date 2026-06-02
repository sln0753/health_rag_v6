# health_rag_v6/tests/test_retrieval_smoke.py
# Live smoke test for the retrieval pipeline: requires ChromaDB + Ollama.

"""
Marked ``@pytest.mark.live`` so it is skipped by the default CI command
``pytest -m "not live and not golden"``. Run locally with::

    pytest -m live tests/test_retrieval_smoke.py

The test does not assert on answer wording — only that the pipeline runs end
to end and returns a structured ``AnswerResult`` with a non-empty trace.
"""

from __future__ import annotations

import pytest

from services.retrieval_service import answer


@pytest.mark.live
def test_retrieval_smoke_returns_structured_result():
    result = answer("Что такое митохондрии?", n_results=5)
    assert result.trace.mode == "vector"
    assert result.trace.n_requested == 5
    if result.sufficient:
        assert result.text
        assert result.citations, "sufficient answer must carry citations"
        assert result.provenance.citations
    else:
        # Sufficiency gate may legitimately refuse — just check it's labelled.
        assert result.reason in {"not_found", "not_enough_chunks", "low_similarity"}
