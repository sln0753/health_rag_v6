# Module overview — v5.1 modular release

`health_rag_v6/` is a self-contained FastAPI application that exposes
the v5.1 feature surface (RAG, collect, edit, publish, Telegram bot)
through a single HTTP port (`:8006`) and a single Python process.
Internal modules are layered top-down with no upward calls.

```
┌─────────────────────────────────────────────────────────────────────┐
│                            server_v6.py                              │
│  FastAPI app · /api/health · /api/status · /api/chat[/stream]        │
│  /api/draft · /api/draft/{id}[/review|/publish|/export]              │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ HTTP handlers call services + planner
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                            orchestrator/                             │
│   tool_defs · tool_registry · planner (run_turn/stream_turn) ·       │
│   mode_router                                                       │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ planner dispatches tool calls
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                              services/                               │
│  chat_service · retrieval_service · editor_service ·                 │
│  collect_service · youtube_service · ingestion_service ·             │
│  autonomous_collect · publish_service · validation_service           │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ services use facades
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                              adapters/                               │
│  vector_store_adapter · llm_adapter · sse_reader · collect_adapter   │
│  query_rag_adapter · pdf_export · draft_store                        │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ adapters wrap shared codebase
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│   Vendored in v6/: knowledge_base/ · core/ · collectors/ · agents/ ·   │
│   api/ · query_rag.py — data/ still ../data (ChromaDB, topics json)   │
└─────────────────────────────────────────────────────────────────────┘
```

Auxiliary packages (no upward calls into the layers above):

- `bot/` — Telegram front-end. Lazy imports `python-telegram-bot`;
  pure logic lives in `bot/formatters.py` and `bot/v6_client.py`.
- `scripts/` — operational CLIs (`parity_check.py`).
- `cli.py` — REPL on top of `orchestrator.planner.run_turn`.
- `models/` — DTOs (`Provenance`, `RetrievalTrace`, `EditResult`,
  `Draft`, `Citation`, `CitationDiff`).
- `prompts/` — all LLM prompt strings (RAG, planner system, editor,
  topic planner).
- `app_core/` — typed env-var access (`config.py`). Renamed from
  `core/` to avoid a namespace collision with the shared
  `health_knowledge_system/core/`.
- `bootstrap.py` — `sys.path` shim so the modular tree can import the
  shared `knowledge_base.*`, `agents.*`, `collectors.*`, `core.*`.

## Test layout

`tests/` mirrors the source tree:

| Module                     | Test file                            |
|----------------------------|--------------------------------------|
| `app_core/config.py`       | `test_app_core_config.py`            |
| `services/retrieval_*`     | `test_retrieval_unit.py`, `test_retrieval_smoke.py` (`@live`) |
| `services/chat_service.py` | `test_chat_contract.py`              |
| `services/collect_*`       | `test_collect.py`, `test_autonomous_collect.py`, `test_dashboard_jobs_collect.py` |
| `services/web_csv_*`       | `test_web_csv_collector.py` |
| `services/pubmed_csv_*`    | `test_pubmed_csv_collector.py` |
| `services/youtube_*`       | `test_youtube_service.py`, `test_youtube_api_adapter.py` |
| `routers/ingest`           | `test_routers_dashboard.py` (CSV, PDF, transcribe) |
| `services/editor_service`  | `test_editor.py`                     |
| `services/validation_*`    | `test_validation.py`                 |
| `services/publish_service` | `test_publish.py`, `test_publish_endpoints.py` |
| `adapters/pdf_export.py`   | `test_pdf_export.py`                 |
| `orchestrator/planner.py`  | `test_planner.py`, `test_sse_stream.py` |
| `orchestrator/mode_router` | `test_mode_router.py`                |
| `orchestrator/tool_registry`| `test_tool_registry.py`             |
| `bot/formatters.py`        | `test_bot_formatters.py`             |
| `bot/v6_client.py`         | `test_v6_client.py`                  |
| `scripts/parity_check.py`  | `test_parity_check.py`               |
| Golden set                 | `tests/golden/golden_rag.yaml`, `test_golden_rag.py` (`@golden`) |
| Health endpoint            | `test_health.py`                     |

Markers:

- `@pytest.mark.live` — requires running Ollama + populated ChromaDB.
- `@pytest.mark.golden` — runs the curated parity set with mocked LLM.

Default run (`pytest`) deselects both markers via `pytest.ini`.

## Versioning

`version.py` is the single source of truth. Bump the `APPLICATION_VERSION`
string there, then update `docs/CUTOVER.md` and the changelog.

## ADRs

| ID  | Title                                  |
|-----|----------------------------------------|
| 001 | v6 is the base for v5.1                |
| 002 | Single port + direct imports           |
| 003 | Single retrieval service               |
| 004 | Planner + collect pipeline             |
| 005 | Editor + citation guard                |
| 006 | Publish FSM + PDF export               |
| 007 | Cutover + Telegram bot                 |
