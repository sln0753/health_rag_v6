# ADR-004: Planner loop, collect pipeline, and SSE streaming

- **Status:** Accepted
- **Date:** 2026-05-28
- **PR:** PR-C (planner + SSE + collect + autonomous)
- **Related:** ADR-001 (v6 as base), ADR-002 (single-port direct imports), ADR-003 (single retrieval_service)

## Context

PR-A and PR-B established the foundation (versioning, config) and a single
RAG entry point (`services.retrieval_service`). The v5.1 release needs:

1. A **tool-calling planner** equivalent to v5.1 `agent.run_agent_turn`,
   covering the conversation loop, JSON tool dispatch, and a fallback
   `Достигнут лимит шагов` exit when the LLM keeps requesting tools.
2. A **collect pipeline** that mirrors v5.1 `collect_articles` /
   `collect_youtube` / `collect_topic_autonomous` without forcing the
   legacy `:8003` server to be running (per ADR-002).
3. **Server-Sent Events** for long-running planner turns so the Telegram
   bot and HTTP UIs can render progress incrementally.

We also need to expose all five collect-class tools (`collect_articles`,
`collect_topic_autonomous`, `collect_youtube`, `ingest_pdf`,
`ingest_transcriptions`) through `orchestrator.tool_registry` so any
adapter (Telegram, HTTP `/api/chat`, CLI) sees the same surface.

## Decision

### 1. Planner module shape

- `orchestrator/planner.py` holds `run_turn(...)` (sync) and
  `stream_turn(...)` (generator) wrappers around `deepseek_call(...)`.
- The LLM and the tool executor are **injected as callables**, so unit
  tests can drive the loop deterministically without hitting DeepSeek or
  the collect stack.
- Tool advertisements come from a single source (`orchestrator/tool_defs.TOOL_DEFS`)
  that mirrors v5.1's `agent.TOOL_DEFS` schema-by-schema, with two
  exceptions: ingest tools no longer claim `:8003` is required, and the
  forward-declared `save_result` / `improve_text` schemas wait for PR-D /
  PR-E (they remain absent from `tool_registry` until then).

### 2. Mode router

- `orchestrator/mode_router.py` provides a keyword-first classifier with
  an optional LLM fallback. The classification is **advisory only** — it
  surfaces in the SSE stream as a `mode` event but does not constrain
  the planner.

### 3. Collect pipeline

- `adapters/collect_adapter.py` is the single facade for the optional
  legacy `:8003` server (`collect_via_api`) and the local fallback
  (`collect_local`). The local path imports `collectors.*` and
  `agents.ingestion_agent` directly — no inter-service HTTP.
- `adapters/sse_reader.py` shares the SSE parser between collect, YouTube
  and transcription endpoints.
- `services/collect_service.py` orchestrates topic-driven query expansion
  (mirrors v5.1's `_collect_local` behaviour against `custom_topics.json`).
- `services/youtube_service.py` owns the yt-dlp + Whisper path.
- `services/ingestion_service.py` owns the PDF / transcription pipeline.
- `services/autonomous_collect.py` ports `collect_topic_autonomous`:
  prompt-driven plan + custom_topics merge + collect + YouTube. The LLM
  call goes through `adapters.llm_adapter.complete`, so the topic
  planner can run on any model the router accepts.

### 4. SSE endpoint

- `server_v6.py` exposes `POST /api/chat/stream` returning
  `text/event-stream`. Each event is a JSON dict with a `type` field
  (`mode`, `start`, `step`, `tool`, `final`, `error`). The endpoint
  reuses `session_store` for history snapshot reads but does **not**
  mutate session state — the synchronous `POST /api/chat` remains the
  persistent path.

### 5. CLI

- `cli.py` is a minimal REPL on top of `run_turn`. `--stream` mode prints
  the same event sequence the SSE endpoint emits. The CLI is the v5.1
  parity surface for users without Telegram or HTTP clients.

### 6. Tool registry growth

- `orchestrator/tool_registry.py` gains five collect-class tools. Each
  handler returns a `ToolResult` whose `data` field carries the full
  structured outcome (planner trace, mode, errors). `error_code` values
  are stable strings (`collect_failed`, `collect_partial`,
  `autonomous_partial`, `youtube_failed`, `ingest_failed`) so the
  planner LLM and downstream tests can branch on outcome reliably.

## Consequences

- The legacy `agent_tools.py` monolith is now decomposed into adapters
  and services that can be unit-tested with mocks.
- The single-port architecture from ADR-002 is preserved: the v5.1 app
  runs entirely on `:8006` and uses `RAG_SERVER_URL` only as an
  optional fast-path for environments that still run v3/v4 collectors
  as a side service.
- Long-running collects no longer block the chat loop: SSE clients
  receive incremental progress events.
- The planner is now testable without network access; the live wiring
  (yt-dlp, Whisper, ChromaDB, Ollama, DeepSeek) is reached only via
  injection points, so the test suite stays hermetic.
- PR-D / PR-E can plug into the same registry by adding handlers and
  schemas; no further surgery is required in `planner.py` or
  `server_v6.py`.

## Alternatives considered

- **Background workers for collect.** Rejected for v5.1: adds Redis /
  Celery dependency and does not match v5.1's existing UX. Re-evaluate
  for v5.2.
- **Async planner loop.** Rejected: DeepSeek SDK is sync, the planner
  loop is short, and the SSE generator already provides per-step
  yielding for UI updates.
- **Hard requirement on `:8003`.** Rejected (see ADR-002).

## Test coverage

- `tests/test_planner.py` — mocked LLM, verifies tool dispatch loop,
  max-steps exit, error propagation.
- `tests/test_mode_router.py` — keyword decisions + LLM fallback.
- `tests/test_collect.py` — `collect_articles` happy path, unknown
  source rejection, HTTP-fast-path skip behaviour.
- `tests/test_autonomous_collect.py` — plan persistence, fallback when
  LLM returns invalid JSON, end-to-end with mocked collect.
- `tests/test_sse_stream.py` — parser unit tests + endpoint smoke via
  FastAPI `TestClient`.
