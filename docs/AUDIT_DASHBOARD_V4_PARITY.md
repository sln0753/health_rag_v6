# Audit — dashboard v4 vs modular v5.1 (PR-G + PR-H scope)

**Date:** 2026-05-28
**Purpose:** Fix the scope omission from the original PR-A..F roadmap.
The first audit (V4_V5_SOURCE_COLLECTION_AUDIT, lost to chat-only
output) did surface the dashboard as a feature reference. The PR-A..F
plan failed to inherit it. This document re-fixes the inventory in a
durable file so PR-G and PR-H can deliver true UI parity.

**Reference artefacts:**
- `health_knowledge_system/dashboard_v2.html` — single-file HTML/JS
  shipped against the shared `api/server.py` (port `:8000`).
- `health_knowledge_system/api/server.py` — backend that today serves
  the dashboard.
- `health_knowledge_system/health_rag_v6/` — modular v5.1 release
  (`:8006`); current state of PR-A..F.

---

## 1. Scope

- All HTTP endpoints `dashboard_v2.html` hits are in scope.
- All dashboard tabs (left nav) are in scope.
- Shared modules under `knowledge_base/`, `collectors/`, `agents/`,
  `api/server.py` that back those endpoints are in scope (for adapter
  surface).
- **Out of scope:** the dashboard's `.html`/`.js` rewrite, new look,
  new features. Parity = same dashboard works against `:8006`.

---

## 2. Dashboard tabs (left nav)

`dashboard_v2.html:386-423`.

| Tab id      | Label (visible in nav) | Primary endpoint group                            |
|-------------|------------------------|---------------------------------------------------|
| `status`    | Status                 | `/api/status`, `/api/models`                      |
| `topics`    | Topics                 | `/api/topics*`, `/api/retag`                      |
| `collect`   | Collect                | `/api/collect*`, `/api/save`                      |
| `pdf`       | PDF ingest             | `/api/ingest/pdf*`                                |
| `youtube`   | YouTube                | `/api/youtube/*`                                  |
| `failures`  | Failures               | `/api/collect/failures*`                          |
| `query`     | Query (RAG)            | `/api/query*`, `/api/save`                        |
| `graphrag`  | GraphRAG               | `/api/graph/*`                                    |
| `iterative` | Iterative RAG          | `/api/iterative/*`                                |
| `monitor`   | Monitor                | `/api/monitor/*`, `/api/status` polling           |
| `telegram`  | Telegram               | `/api/telegram/*`                                 |

---

## 3. Endpoint inventory and parity verdict

For each endpoint we record:
- where it is called from in the dashboard (line in `dashboard_v2.html`),
- where it is implemented in the legacy backend (line in `api/server.py`),
- whether the modular v6 has a Python service that already implements
  the logic, and
- the target PR (PR-G = thin HTTP wrapper over existing v6 service or
  `dashboard_v2.html` mount; PR-H = new v6 service + wrapper; ✅ = already
  in v6; skip = out of scope for parity).

### 3.1 Status / models / dashboard mount

| Endpoint                  | Dashboard line | Shared impl line  | v6 service today                  | PR verdict      |
|---------------------------|----------------|-------------------|-----------------------------------|-----------------|
| `GET /`                   | n/a (root)     | `server.py:2230`  | —                                 | **PR-G** (mount `dashboard_v2.html`) |
| `GET /dashboard_v2.html`  | n/a            | `server.py:2231`  | —                                 | **PR-G** (mount) |
| `GET /api/status`         | 1434           | `server.py:374`   | `services/status_service.py` (partial) | **PR-G** (extend) |
| `GET /api/models`         | 1598           | `server.py:1798`  | —                                 | **PR-H** (`utils_service.list_models`) |
| `GET /api/debug/last_error` | 2646         | `server.py:155`   | —                                 | **PR-H** |
| `GET /api/debug/version`  | n/a (server-side only) | `server.py:161` | —                          | skip (not used by dashboard) |

### 3.2 Topics

| Endpoint                              | Dashboard line | Shared impl   | v6 service              | PR verdict |
|---------------------------------------|----------------|---------------|-------------------------|------------|
| `GET /api/topics`                     | 1641           | `server.py:606` | `orchestrator.tool_registry.list_topics` | **PR-G** (HTTP wrapper, already exists in v6 but minimal) |
| `POST /api/topics`                    | 1848           | `server.py:655` | `services/autonomous_collect.merge_topic_plan` | **PR-G** |
| `POST /api/topics/plan`               | 1817           | `server.py:622` | `services/autonomous_collect.plan_topic_via_llm` | **PR-G** |
| `POST /api/topics/append-sources`     | 1872           | `server.py:683` | `services/autonomous_collect` (partial) | **PR-G** (needs `append_sources_to_topic`) |
| `DELETE /api/topics/{key}`            | 1801           | `server.py:761` | —                       | **PR-G** (new service helper `delete_topic`) |
| `POST /api/topics/{key}/name` (rename) | 2816          | not standalone in shared (uses `/api/topics` payload) | — | **PR-G** (new helper `rename_topic`) |
| `POST /api/retag`                     | 2793           | `server.py:437` | —                       | **PR-H** (`utils_service.retag_chunks`) |

### 3.3 Collect

| Endpoint                          | Dashboard line | Shared impl     | v6 service                      | PR verdict |
|-----------------------------------|----------------|-----------------|---------------------------------|------------|
| `POST /api/collect`               | 1931           | `server.py:776` | `services/collect_service.collect_articles` | **PR-G** |
| `POST /api/collect/stop`          | 1936           | `server.py:787` | needs `services/collect_service.stop()` | **PR-G** |
| `GET /api/collect/log`            | 1457           | `server.py:796` | needs `services/collect_service.tail_log()` | **PR-G** |
| `GET /api/collect/failures`       | 2168           | `server.py:802` | `collectors/failure_logger.py` (shared) | **PR-G** (wrapper) |
| `DELETE /api/collect/failures`    | 2203           | `server.py:809` | `collectors/failure_logger.py` | **PR-G** (wrapper) |
| `GET /api/collect/stream` (SSE)   | 1921, 1469     | `server.py:817` | `services/collect_service` + async queue | **PR-G** |
| `POST /api/save`                  | n/a (dashboard uses URL only) | `server.py:2259` | `services/publish_service.save_draft` | **PR-G** (maps to draft flow) |
| `GET /api/download?path=…`        | 2154           | `server.py:2243` | —                               | **PR-H** (`utils_service.download_path`) |

### 3.4 YouTube

| Endpoint                       | Dashboard line | Shared impl      | v6 service                                | PR verdict |
|--------------------------------|----------------|------------------|-------------------------------------------|------------|
| `POST /api/youtube/collect`    | 2083           | `server.py:1457` | `services/youtube_service.collect_youtube` | **PR-G** |
| `POST /api/youtube/stop`       | 2097           | `server.py:1467` | needs `services/youtube_service.stop()`   | **PR-G** |
| `GET /api/youtube/stream` (SSE) | 2071           | `server.py:1475` | `services/youtube_service` + async queue  | **PR-G** |

### 3.5 PDF / Transcribe

| Endpoint                                  | Dashboard line | Shared impl     | v6 service                              | PR verdict |
|-------------------------------------------|----------------|-----------------|-----------------------------------------|------------|
| `POST /api/ingest/pdf`                    | 2624           | `server.py:1818` | `services/ingestion_service.ingest_pdf` | **PR-G** |
| `POST /api/ingest/pdf/images`             | 2706           | `server.py:1920` | needs `services/ingestion_service.ingest_pdf_images` | **PR-G** (uses `collectors/pdf_image_collector.py`) |
| `POST /api/transcribe`                    | 2123           | `server.py:1387` | `services/ingestion_service.ingest_transcriptions` | **PR-G** |
| `GET /api/transcribe/stream` (SSE)        | 2116           | `server.py:1399` | `services/ingestion_service` + async queue | **PR-G** |

### 3.6 Query

| Endpoint                          | Dashboard line | Shared impl      | v6 service                                | PR verdict |
|-----------------------------------|----------------|------------------|-------------------------------------------|------------|
| `POST /api/query`                 | 1993           | `server.py:1562` | `services/retrieval_service.answer`        | **PR-G** (wrapper or alias of `/api/chat`) |
| `GET /api/query/stream` (SSE)     | 1963           | `server.py:1573` | `orchestrator.planner.stream_turn`         | **PR-G** (alias of `/api/chat/stream`) |
| `GET /api/query/result`           | dashboard uses pagination | `server.py:1582` | needs result store              | **PR-G** (in-memory result store) |
| `GET /api/query/article`          | 2042           | `server.py:1721` | needs `services/retrieval_service.fetch_article` | **PR-G** |
| `GET /api/query/failed`           | dashboard reads via `failures` tab | embedded in `failures` payload | — | skip (subsumed by `/api/collect/failures`) |

### 3.7 GraphRAG

| Endpoint                              | Dashboard line | Shared impl      | v6 service today | PR verdict |
|---------------------------------------|----------------|------------------|------------------|------------|
| `GET /api/graph/stats`                | 2211, 2340     | `server.py:2298` | none              | **PR-H** (`services/graph_service.stats`) |
| `POST /api/graph/build`               | 2263           | `server.py:2327` | none              | **PR-H** (`services/graph_service.build`) |
| `GET /api/graph/stream` (SSE)         | 2251           | `server.py:2339` | none              | **PR-H** |
| `POST /api/graph/schema/generate`     | 2287           | `server.py:2430` | none              | **PR-H** |
| `GET /api/graph/schema/list`          | 2311           | `server.py:2455` | none              | **PR-H** |

Shared backing modules:
- `collectors/graph_builder.py`
- `collectors/graph_extractor.py`
- `collectors/graph_store.py`
- `collectors/graph_retriever.py`
- `collectors/hypergraph_builder.py`
- `knowledge_base/knowledge_graph.py`
- `knowledge_base/hippo_retriever.py`

PR-H wraps these through `adapters/graph_adapter.py`.

### 3.8 Iterative RAG

| Endpoint                          | Dashboard line | Shared impl       | v6 service today | PR verdict |
|-----------------------------------|----------------|-------------------|------------------|------------|
| `POST /api/iterative/start`       | 2932           | `server.py:2715`  | none              | **PR-H** |
| `POST /api/iterative/select`      | 2886, 2895     | `server.py:2727`  | none              | **PR-H** |
| `POST /api/iterative/stop`        | 2948           | `server.py:2739`  | none              | **PR-H** |
| `GET /api/iterative/status`       | 2927           | `server.py:2747`  | none              | **PR-H** |
| `GET /api/iterative/stream` (SSE) | 2915           | `server.py:2759`  | none              | **PR-H** |

**No standalone shared module** — the iterative logic is **inline** in
`api/server.py:2466-2765`. PR-H must extract it into
`services/iterative_rag_service.py`.

### 3.9 Monitor

| Endpoint                                | Dashboard line | Shared impl       | v6 service today | PR verdict |
|-----------------------------------------|----------------|-------------------|------------------|------------|
| `GET /api/monitor/query-history`        | 2341, 2553     | `server.py:2115`  | none              | **PR-H** |
| `GET /api/monitor/entities`             | 2354           | `server.py:2121`  | none              | **PR-H** |
| `GET /api/monitor/graph-data`           | 2425           | `server.py:2169`  | none              | **PR-H** |

Inline in `api/server.py`; PR-H extracts into `services/monitor_service.py`.

### 3.10 Dedup

| Endpoint            | Dashboard line | Shared impl      | v6 service today | PR verdict |
|---------------------|----------------|------------------|------------------|------------|
| `POST /api/dedup`   | 1555           | `server.py:2019` | none              | **PR-H** (`utils_service.dedup_chunks`) |

### 3.11 Telegram control (dashboard side)

These are NOT replacements for `bot/bot_v5_1.py`. The dashboard uses
them to start/stop the bot process from the UI.

| Endpoint                          | Dashboard line | Shared impl       | v6 service today | PR verdict |
|-----------------------------------|----------------|-------------------|------------------|------------|
| `POST /api/telegram/start`        | 2139           | `server.py:2770`  | none              | **PR-H** (`services/process_control.start_bot`) |
| `POST /api/telegram/stop`         | 2145           | `server.py:2785`  | none              | **PR-H** |
| `GET /api/telegram/status`        | implicit       | `server.py:2795`  | none              | **PR-H** |
| `POST /api/telegram/send_file`    | not directly used by dashboard JS | `server.py:2806` | none | skip (not a dashboard surface; document only) |

---

## 4. Summary by verdict

| Verdict   | Count | Note                                            |
|-----------|-------|-------------------------------------------------|
| ✅ in v6   | 3     | `/api/status` (partial), `/api/topics` (GET), `/api/chat[/stream]` (new contract) |
| **PR-G**  | 26    | HTTP wrappers + dashboard mount + SSE adapters  |
| **PR-H**  | 13    | New services for graph / monitor / iterative / utils / process control |
| skip      | 3     | `debug/version`, `query/failed`, `telegram/send_file` |
| **Total** | **45**| (some endpoints have several HTTP methods)       |

---

## 5. PR-G scope (concrete deliverables)

1. **Static mount.** `health_rag_v6/static/dashboard_v2.html` is a copy
   of `health_knowledge_system/dashboard_v2.html`. `server_v6.py` mounts
   it at `GET /` and `GET /dashboard_v2.html`. Same UI, served from
   `:8006`.
2. **`routers/collect.py`** — POST/stop/log/failures/SSE around
   `services/collect_service`. Add `stop()`, `tail_log()`, async event
   queue to that service.
3. **`routers/youtube.py`** — POST/stop/SSE around
   `services/youtube_service`. Add `stop()` + queue.
4. **`routers/ingest.py`** — `/api/ingest/pdf`, `/api/ingest/pdf/images`,
   `/api/transcribe`, `/api/transcribe/stream`. Adds
   `services/ingestion_service.ingest_pdf_images`.
5. **`routers/topics_admin.py`** — `/api/topics` POST/DELETE/rename,
   `/api/topics/plan`, `/api/topics/append-sources`. Reuses
   `services/autonomous_collect` and adds
   `services/topics_admin_service.py` for delete/rename.
6. **`routers/query.py`** — `/api/query`, `/api/query/stream`,
   `/api/query/result`, `/api/query/article` as thin wrappers over
   `services/retrieval_service` + a small in-memory result store.
7. **`routers/stats.py`** — `/api/status` extended with the legacy
   payload shape used by the dashboard (topics_names, db_chunks per
   topic) and a stubbed `/api/models` that delegates to
   `services/utils_service.list_models` once that exists in PR-H.
8. **Tests** — TestClient contract checks for every router (one
   happy-path + one validation error per endpoint).
9. **ADR-008** — dashboard parity decision, why routers (not a single
   monolith), how SSE bridges in-process services.

## 6. PR-H scope (concrete deliverables)

1. **`adapters/graph_adapter.py`** — facade over
   `collectors/graph_builder`, `collectors/graph_store`,
   `knowledge_base/knowledge_graph`, `knowledge_base/hippo_retriever`.
2. **`services/graph_service.py`** — `stats`, `build`, `stream`,
   `schema_generate`, `schema_list`.
3. **`services/monitor_service.py`** — `query_history`, `entities`,
   `graph_data` (extracted from inline shared code).
4. **`services/iterative_rag_service.py`** — `start`, `select`, `stop`,
   `status`, `stream` (extracted from `api/server.py:2466-2765`).
5. **`services/utils_service.py`** — `dedup`, `retag_chunks`,
   `list_models`, `download_path`, `debug_last_error`.
6. **`services/process_control.py`** — subprocess-managed
   `telegram_start`, `telegram_stop`, `telegram_status`.
7. **`routers/graph.py`**, `routers/monitor.py`,
   `routers/iterative.py`, `routers/utils.py`, `routers/process.py`.
8. **Tests** — service-level unit tests with fakes for the shared
   graph/monitor modules + router contract tests.
9. **ADR-009** — graph/monitor/iterative parity, extraction strategy.

---

## 7. Non-goals

- Rewriting `dashboard_v2.html` in React or splitting it into modules.
- Removing the legacy `:8000` server. Both servers can run in parallel
  until the user opts to retire the legacy one (separate decision).
- Building new dashboard features that didn't exist in v4.
- Touching shared modules (`api/server.py`, `collectors/`,
  `knowledge_base/`) — PR-G + PR-H only **add** code in `health_rag_v6/`.

## 8. Verification plan

After PR-G + PR-H land:

1. `pytest -m "not live and not golden"` — all green.
2. Start v6 server alone (`uvicorn server_v6:app --port 8006`).
3. Open `http://localhost:8006/dashboard_v2.html`.
4. Click through every nav tab; verify each button either succeeds or
   surfaces a structured error (no JS console 404 spam).
5. Compare a representative sample of payloads with the legacy `:8000`
   server using `scripts/parity_check.py` for the chat/query paths
   (golden set already exists from PR-F).

If any tab breaks, fix in a follow-up patch on the same branch before
landing — the dashboard either works in full or the audit must be
amended.
