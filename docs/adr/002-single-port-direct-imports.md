# ADR-002 — single port and direct Python imports of the shared stack

- **Status:** Accepted (2026-05-28)
- **Deciders:** project owner, AI engineering assistant
- **Related:** ADR-001

## Context

The historical Health RAG layout ran **two** Python servers simultaneously:

- `health_rag_v5/server_v5.py` on `:8005` (Telegram-facing layer, ReAct agent)
- `health_knowledge_system/api/server.py` on `:8003` (collect / query control
  panel — ~2800 LOC, all 17 collectors, GraphRAG modes, source planner)

The v5 ReAct agent talked to `:8003` via HTTP+SSE (`_collect_via_api`) for
heavy collect runs, and fell back to local imports of collectors otherwise.

For the modular v5.1 release the project owner requested **one port** so that
the bot, the user, and ops only have a single backend process to think about.

## Decision

The modular v5.1 release exposes **only `:8006`** (configurable via `V6_PORT`).
All collect/query/RAG functionality is invoked via **direct Python imports**
of the shared stack at `health_knowledge_system/` through
`health_rag_v6/bootstrap.py`:

- `collectors.*` → imported and called in-process
- `agents.ingestion_agent.IngestionAgent` → instantiated in-process
- `query_rag.run()` → called via `adapters/query_rag_adapter.py` (lazy import)
- `knowledge_base.vector_store.get_vector_store()` → direct usage
- `core.llm_router.LLMRouter` → direct usage

The HTTP backend `api/server.py` on `:8003` is **not started by the v5.1 release** and is not a runtime dependency.

## Rationale

| Aspect | Two-port (current v5) | One-port (v5.1, this ADR) |
|---|---|---|
| Process count | 2 (server_v5 + api/server) | 1 (server_v6) |
| Failure modes | partial outages (`:8003` down → silent degradation) | single-process; clearer diagnostics |
| Latency | HTTP+SSE round-trip for every collect step | function call |
| Code paths | duplicated logic (HTTP vs local) | single local path; easier to test |
| Reachability check | `_ping_rag_server` cache, status complications | unnecessary |
| Auth / network surface | wider | narrower |
| What gets lost | nothing — every `:8003` endpoint is just a thin wrapper around code we already import in v5 | — |

## Consequences

### Positive

- Status endpoint becomes fast: no waiting on `:8003` round-trips.
- One log file (`logs/server_v6.log`), one PID file.
- Easier deployment (`bash start_v6.sh` is enough).
- `_ping_rag_server`, `_RAG_PING_CACHE`, dual-path branches in
  `collect_adapter` are removed: simpler code.

### Negative / risks

- The full collectors layer at `health_knowledge_system/collectors/*` plus
  `agents/ingestion_agent.py` must load in-process. Memory footprint of the
  `:8006` server grows; long-running collect jobs share the same process as
  the chat handler. **Mitigation:** collect work runs in `asyncio.to_thread`
  (already the pattern in `server_v5._chat_stream_events`); for very long
  jobs (YouTube transcription) we still spawn subprocesses for `whisper`
  / `yt-dlp` as v5.1 inherits from v5.
- Some `api/server.py` features that the v5 path historically only used via
  HTTP (e.g. LLM-generated full topic plans) are reimplemented as
  `services/autonomous_collect.py` calling `llm_adapter` directly in PR-C.

### Neutral

- `:8003` (`api/server.py`) continues to exist as an optional standalone
  control panel for users who want the v3 dashboard. It is not started by
  v5.1 scripts but stays available for legacy use.

## Implementation notes

- `.env` and `.env.example`: `RAG_SERVER_URL` is removed (or kept as a
  deprecated hint that is no longer read).
- `app_core/config.py` does not expose any `rag_server_url`.
- `adapters/collect_adapter.py` (PR-C) implements only the local path; no
  `_collect_via_api`.
- `services/status_service.py` (already in v6) no longer pings any HTTP
  backend; ChromaDB count is the truth.

## Related

- ADR-001 (`v6` directory hosts v5.1)
- `V5_MODULE_REUSE_AUDIT.md` (group G2: collect_articles / _collect_local
  copy without `_collect_via_api`)
- Plan: `V5_1_AUDIT_AND_PLAN.md` decision D8
