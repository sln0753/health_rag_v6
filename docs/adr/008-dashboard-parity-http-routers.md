# ADR-008 — Dashboard parity through thin HTTP routers

Status: accepted
Date: 2026-05-27

## Context

`health_rag_v3/v4/v5/v5_1` shipped a single-file HTML dashboard
(`health_knowledge_system/dashboard_v2.html`, ~150 KB) that drives the
entire knowledge base from the browser: collect, YouTube, transcribe,
PDF ingest, topic CRUD, RAG queries, stats, monitor, graph view,
iterative RAG and Telegram process control.

PR-A .. PR-F migrated the underlying logic into modular v6 services
(`adapters/`, `services/`, `orchestrator/`, `bot/`), but only the chat,
draft and discovery endpoints were exposed on `:8006`. The dashboard
therefore broke when pointed at the new server — most tabs failed
because their HTTP contracts had no v6 counterpart.

The user feedback was explicit:

> предыдущие версии имели 3 UI http, terminal, Telegram bot.
> Поэтому в новой версии мне нужно по крайней мере те же UI.

We need to keep parity for the v4 dashboard without rewriting it,
because the dashboard is the primary HTTP UI for the project.

## Decision

Add a thin `routers/` package next to the existing services and mount
each router on `server_v6.py`. Each router maps the legacy HTTP
contract (path, request shape, response shape, SSE event format) to
the modular v6 services. No business logic lives in the routers —
they are mediators only.

Concrete pieces introduced by PR-G:

| Component | Purpose |
| --- | --- |
| `adapters/event_bus.py` | Async pub/sub with replay buffer; one channel per dashboard tab (`collect`, `youtube`, `transcribe`, `query`). |
| `services/job_runner.py` | Per-channel `JobSlot` + stop flag; replaces the global mutable state from `api/server.py`. |
| `services/dashboard_jobs.py` | Background wrappers around `collect_service`, `youtube_service`, `ingestion_service`. Pushes progress to the matching bus. |
| `services/topics_admin_service.py` | CRUD over `data/custom_topics.json` (create / delete / rename / append-sources). |
| `services/query_runner.py` | Background RAG runner + in-memory result store + article lookup. |
| `routers/collect.py` | `/api/collect`, `/api/collect/{stop,log,status,failures,stream}` |
| `routers/youtube.py` | `/api/youtube/{collect,stop,status,stream}` |
| `routers/ingest.py` | `/api/ingest/pdf[/images]`, `/api/transcribe[/stop,/status,/stream]` |
| `routers/topics_admin.py` | `/api/topics` POST / DELETE / rename / plan / append-sources |
| `routers/query.py` | `/api/query[/stop,/stream,/result,/article]` |
| `routers/stats.py` | `/api/models`, `/api/save`, `/api/download` |
| `server_v6.py` | Mounts dashboard on `/` and `/dashboard_v2.html`, mirrors legacy fields in `/api/status`. |

SSE payload contract preserved bit-for-bit:
`data: {"msg": str, "level": "info|warn|error", "done": bool, "error": bool, "ts": float, ...}`

## Why a separate `dashboard_jobs.py` instead of editing the existing services

Existing `collect_service.collect_articles` and friends are pure
synchronous helpers — they are easy to test and are exposed to the
orchestrator/planner. Adding stop-flag + bus.publish() calls inside
them would couple the orchestrator path to the dashboard event bus.

`dashboard_jobs` keeps that coupling at the router layer: it wraps the
pure helper, owns the `JobSlot`, owns the SSE channel, and lets the
underlying service stay simple. This matches the
"adapter ⇨ service ⇨ orchestrator ⇨ router" boundary used elsewhere
in the codebase.

## Why `/api/status` was expanded

The dashboard reads `d.db_chunks` and `d.topics_names` directly from
the top-level response. The v6 `/api/status` response wraps that
behind `"status": {…}`. We mirror the legacy fields at the top level
without removing the v6-specific block, so both the dashboard and the
new v6 tests are happy.

## Why dashboard is served from `/` and `/dashboard_v2.html`

`dashboard_v2.html` uses relative paths for every `fetch()` call —
serving it from `:8006` itself eliminates the legacy two-port setup
(see ADR-002). The file is searched in two locations:

1. `health_rag_v6/static/dashboard_v2.html` — optional local copy.
2. `health_knowledge_system/dashboard_v2.html` — shared source of truth.

This avoids duplicating the 150 KB HTML in the modular tree while
still allowing a self-contained build.

## Tests

- `tests/test_event_bus.py` (9 cases) — publish/replay/unsubscribe/SSE.
- `tests/test_job_runner.py` (9 cases) — slot lifecycle, threaded submit.
- `tests/test_topics_admin_service.py` (11 cases) — CRUD on a temp
  catalog file.
- `tests/test_routers_dashboard.py` (29 cases) — FastAPI TestClient
  contract tests for every new endpoint plus the legacy `/api/status`
  shape and dashboard static mount.

All 261 tests pass on `pytest -m "not live and not golden"`.

## Consequences

- The dashboard works out of the box against `:8006` for everything
  covered by PR-G (collect, YouTube, transcribe, PDF, topics, query,
  stats, save/download, models).
- The graph, monitor, iterative-RAG, utils and Telegram process tabs
  still need backing services — that work is scoped to ADR-009 (PR-H).
- The orchestrator / planner / Telegram bot paths are not touched —
  PR-G is purely additive.
- Stop flags live on a `JobSlot`, not on module globals — easier to
  reason about and unit test.

## References

- `docs/AUDIT_DASHBOARD_V4_PARITY.md` — full inventory of all 45
  endpoints and PR assignment.
- ADR-002 — single port architecture.
- ADR-007 — cutover and bot.
