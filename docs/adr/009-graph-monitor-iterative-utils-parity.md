# ADR-009 — GraphRAG, Monitor, Iterative RAG, utilities and Telegram parity

Status: accepted
Date: 2026-05-28

## Context

PR-G (ADR-008) added the thin HTTP layer for the dashboard tabs that
already had v6 services (collect, YouTube, transcribe, PDF, topics,
query, stats). The remaining v4 dashboard tabs — **GraphRAG**,
**Monitor**, **Iterative RAG**, dedup/retag utilities, and Telegram
process control — had **no v6 service** at all. They lived as
inline code in `health_knowledge_system/api/server.py:2019-2839`.

For the v5.1 release to claim parity with the v4 dashboard those
five surfaces have to work against `:8006`. The legacy server reaches
into:

- `collectors/graph_store.py`, `collectors/graph_builder.py`,
  `collectors/graph_extractor.py`,
  `collectors/hypergraph_builder.py`,
  `collectors/graph_retriever.py`,
  `knowledge_base/knowledge_graph.py`.
- `knowledge_base/vector_store.py` (for dedup/retag).
- An in-memory ring buffer for the `query-history` monitor.
- ~300 lines of inline iterative-RAG logic that mixes a human-in-the-loop
  question selection step with the per-question source collection.
- `subprocess.Popen` to start the Telegram bot.

These need to be extracted into modular v6 components without touching
shared code (per the non-goals listed in
`docs/AUDIT_DASHBOARD_V4_PARITY.md`).

## Decision

Add a small `adapters/graph_adapter.py` plus five new services and five
new routers. Reuse the existing `EventBus` + `JobRunner` infrastructure
from PR-G for any long-running pieces (graph build, iterative loop).

| Component | Purpose |
| --- | --- |
| `adapters/graph_adapter.py` | Lazy facade over the shared graph stack (store, builder, schema generator, hypergraph, retriever). All shared imports happen inside the adapter — the rest of v6 stays portable even on hosts without the optional graph deps. |
| `services/graph_service.py` | `stats`, `graph_data`, `list_entities`, `list_schemas`, `generate_schema`, background `start_build` / `stop_build` over a `graph` SSE channel. |
| `services/monitor_service.py` | In-memory ring buffer for the query-history endpoint plus proxies to the graph adapter for the entities/graph-data subtabs. |
| `services/iterative_rag_service.py` | Three-state-machine port of `api/server.py:2466-2765`: `running_rag → waiting → collecting → done`. Reuses `services.retrieval_service.answer` for RAG and `services.collect_service.collect_articles` for per-question collection. Human-in-the-loop selection uses a `threading.Event`. |
| `services/utils_service.py` | `dedup_chunks`, `retag_chunks`, `record_error` / `debug_last_error`. Each gracefully degrades when the vector store is unavailable. |
| `services/process_control.py` | `start_bot`, `stop_bot`, `bot_status`, `send_file` for `bot/bot_v5_1.py`. Uses the existing `TELEGRAM_BOT_TOKEN` from `.env` (per the user's cutover constraint). |
| `routers/graph.py` | `/api/graph/{stats,build,stop,status,stream,schema/generate,schema/list}` |
| `routers/monitor.py` | `/api/monitor/{query-history,query-history/clear,entities,graph-data}` |
| `routers/iterative.py` | `/api/iterative/{start,select,stop,status,stream}` |
| `routers/utils.py` | `/api/{dedup,retag,debug/last_error}` |
| `routers/process.py` | `/api/telegram/{start,stop,status,send_file}` |
| `server_v6.py` | `include_router` for all five. |

### Why a single adapter for the graph stack

`graph_service` and `monitor_service` both need stats, entities, graph
visualisations. Putting the imports of the shared modules behind one
`adapters/graph_adapter.py` keeps the conditional-import dance in one
place. It also lets us cache the `GraphRetriever` singleton on first
use and invalidate it after a graph rebuild.

### Iterative RAG state machine

The legacy loop tangles RAG, parsing, selection, and per-question
collection in a single 250-line function with three module-level
globals (`_iter_state`, `_iter_selection_event`, `_iter_stop_flag`).
The modular version moves all of that into a single `IterativeState`
dataclass plus a pure `parse_open_questions(text) -> list[str]` helper.
This made it easy to unit-test the parser (`tests/test_iterative_rag_service.py`).
The per-question collector delegates to `services.collect_service.collect_articles`
instead of re-implementing per-source crawling.

### Stop/select semantics

`POST /api/iterative/select` with `questions: []` is the legacy "stop
the loop" signal — preserved bit-for-bit. The new
`POST /api/iterative/stop` does the same thing plus marks the
`JobSlot` as stopping so the worker thread exits cleanly. The
dashboard JS keeps working unchanged.

### Telegram process control

The v6 bot script (`bot/bot_v5_1.py`, PR-F) is spawned via
`subprocess.Popen([sys.executable, "<bot_v5_1.py>"], cwd=...)`. The
**token is read from the v5.1 `.env`** as the user requested — the
v6 bot uses the same `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`
variables. `send_file` reproduces the legacy `/api/telegram/send_file`
contract exactly.

## Tests (44 new, all green)

- `tests/test_iterative_rag_service.py` (8) — open-question parser,
  selection semantics, stop flag, query-required validation.
- `tests/test_monitor_service.py` (5) — ring buffer + reverse order.
- `tests/test_utils_service.py` (7) — debug ring + retag/dedup with
  injected fake vector store.
- `tests/test_process_control.py` (7) — Popen lifecycle with a fake
  `subprocess.Popen` + `send_file` error paths.
- `tests/test_routers_prh.py` (17) — FastAPI TestClient contract checks
  for every new HTTP endpoint.

Total: `pytest -m "not live and not golden" -> 312 passed, 1 skipped`.

## Consequences

- The dashboard works end-to-end against `:8006`: GraphRAG stats and
  build, Monitor history/entities/graph data, Iterative RAG flow,
  dedup, retag, debug, and Telegram bot start/stop all hit native v6
  surfaces.
- The shared `api/server.py` is **not modified** — both servers can
  run side-by-side until the operator retires the legacy one (separate
  decision).
- The legacy `_query_history` ring buffer is now a v6 service. The
  modular chat / query paths can opt into recording by calling
  `monitor_service.record_query(...)` — wiring that into
  `services.query_runner` will land as a small follow-up so monitor
  history is always populated, not just when the legacy server feeds
  it.
- All shared graph imports are lazy. v6 stays importable on hosts that
  never installed `networkx`, `python-louvain`, etc.

## References

- ADR-008 — PR-G dashboard parity.
- `docs/AUDIT_DASHBOARD_V4_PARITY.md` — endpoint inventory.
- Legacy implementations being mirrored:
  `health_knowledge_system/api/server.py` lines 437–476 (`/api/retag`),
  155–158 (`/api/debug/last_error`), 1798–1816 (`/api/models`),
  2019–2110 (`/api/dedup`), 2115–2225 (`/api/monitor/*`),
  2272–2463 (`/api/graph/*`), 2466–2765 (`/api/iterative/*`),
  2770–2838 (`/api/telegram/*`).
