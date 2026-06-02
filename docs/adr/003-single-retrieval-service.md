# ADR-003: Single retrieval service with explicit sufficiency gate

- **Status:** Accepted (PR-B)
- **Date:** 2026-05-28
- **Supersedes:** —
- **Superseded by:** —
- **Related:** ADR-001 (v6 is base for v5.1), ADR-002 (single port + direct imports)

## Context

PR-B is the first PR that turns v5.1 from a contract-only API into a working
modular RAG. v5 / v5.1 ship a monolithic `agent_tools.py` (~1300 LOC) that
mixes embedding, ChromaDB access, LLM dispatch, prompt strings, and the
`query_rag` tool together. There is no explicit handling for the cases where
the vector store has too few hits or where every hit is far from the query
(both lead to confident-sounding fabricated answers today).

We need to:

1. Provide a single, well-typed RAG entry point that the chat endpoint and
   the future planner share.
2. Prevent low-evidence answers without making the chat endpoint hang on
   distant model calls.
3. Keep dependencies on the shared stack (`knowledge_base.vector_store`,
   `core.llm_router`) thin enough that we can swap them in tests.

## Decision

1. `services/retrieval_service.py` is the single entry point for vector-mode
   RAG in v5.1. Both `services/chat_service.py` and the
   `query_rag` tool (registered in `orchestrator/tool_registry.py`) call
   `retrieval_service.answer(question, ...)`. No other service is allowed to
   hit `VectorStore` or the LLM directly for answer generation.
2. Two adapters live between the service and the shared stack:
   - `adapters/vector_store_adapter.py` — search-only facade over the shared
     `VectorStore`, with multi-topic (`$in`) support.
   - `adapters/llm_adapter.py` — single `complete(system, user, model=…)`
     surface over `core.llm_router.LLMRouter`.
3. The service applies a **sufficiency gate** before calling the LLM:
   - `not_found` when 0 chunks.
   - `not_enough_chunks` when `len(chunks) < retrieval_min_chunks`.
   - `low_similarity` when the top chunk's cosine distance
     (`1 - score`) exceeds `retrieval_max_distance`.
   When the gate fails, the service returns a deterministic refusal text
   (`PROMPT_RAG_INSUFFICIENT`) with `sufficient = false` and a `reason` code.
   The chat endpoint surfaces this with HTTP `200` plus
   `code = "retrieval_insufficient"` so the existing UI keeps working while
   programmatic clients can branch on the structured signal.
4. Every answer returns a typed `Provenance` (numbered, deduplicated
   citations + model + mode + timestamp) and a `RetrievalTrace`
   (query, mode, n_requested, n_returned, top_score, top_distance,
   sufficient, reason, elapsed_ms, thresholds).

## Consequences

- `chat_service.handle_chat` is no longer a `501`; PR-B tests assert the new
  shape and citation numbering. `test_chat_contract.py` keeps the 400 / 404
  cases and replaces the 501 cases with 200 (sufficient and insufficient).
- The planner (PR-C) integrates by calling the same `query_rag` tool — no
  separate code path. This bounds the failure surface and keeps prompt /
  threshold changes localized to one module.
- Adding new retrieval modes (hippo, hybrid) means extending
  `retrieval_service.answer` and the `RetrievalTrace.mode` field, not
  duplicating the chat / planner glue.
- The sufficiency thresholds are tunable via env
  (`RETRIEVAL_MIN_CHUNKS`, `RETRIEVAL_MAX_DISTANCE`) without code edits.

## Notes

- v5 / v5.1 will continue to serve `query_rag` directly from the monolithic
  `agent_tools.py` until PR-F's cutover. ADR-002 already covers why v5.1
  does not call them over HTTP.
- Sufficiency gating intentionally lives in `retrieval_service`, not in the
  adapter, so HippoRAG and hybrid modes share the same gate semantics when
  they land.
