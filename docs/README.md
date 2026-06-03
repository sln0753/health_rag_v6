# Health RAG — modular release (v5.1)

This directory (`health_rag_v6/`) hosts the **modular v5.1 release** of the
Health RAG application. The directory name is a historical deployment artefact
from the v6 scaffold; the **public version contract** is exposed via
`application_version: "5.1.0"` in `/api/status` and `/api/health`.

## Why v5.1 lives in `health_rag_v6/`

- v5 (`health_rag_v5/`) is the frozen production monolith — bugfixes only.
- v6 (`health_rag_v6/`) was scaffolded as the modular successor (orchestrator /
  adapters / services / models / tests + pytest foundation).
- Instead of renaming directories and rewriting docs, we chose to **fill** the
  v6 scaffold with reused logic from v5/v5.1 monolith files. The semantic
  version `5.1.0` keeps the user-facing promise of "v5.1".

See [`docs/adr/001-v6-is-base-for-v5_1.md`](adr/001-v6-is-base-for-v5_1.md)
for the full rationale.

## Layout (current)

```
health_rag_v6/
├── server_v6.py            FastAPI surface, single port :8006
├── bootstrap.py            sys.path: V6_DIR only (self-contained tree)
├── version.py              APPLICATION_VERSION = "5.1.0"
├── static/dashboard.html   canonical UI (/, /dashboard.html)
├── agents/ api/ collectors/ core/ knowledge_base/   # shared stack vendored here
├── query_rag.py            RAG planner + answer pipeline
├── app_core/config.py      env (V6_PORT, RAG_DATA_DIR, CUSTOM_TOPICS_FILE)
├── orchestration/ orchestrator/ adapters/ services/ routers/ models/ prompts/
├── bot/                    Telegram (v6_client, formatters)
├── scripts/                parity_check, ingest_urban_governance_csv, …
├── tests/
└── docs/
    ├── README.md              this file
    ├── AGENT_INTEGRATION_RU.md  external agents, runtime components
    ├── API_REFERENCE_RU.md      full HTTP API (:8006)
    ├── SYSTEM_GUIDE_RU.md       operator guide (RU)
    ├── DASHBOARD_API_MAP_RU.md  UI field → endpoint map
    ├── MODULE_OVERVIEW.md       layer map + tests
    ├── INGEST_CSV.md            Web CSV + PubMed CSV import
    ├── COMMIT_PREP.md           staging checklist for this release
    ├── CUTOVER.md
    └── adr/
```

## Ports

Single port: **`:8006`** (configurable via `V6_PORT`).
HTTP calls to the old shared backend on `:8003` are **not used** — every
collector and pipeline is invoked via direct Python imports through
`bootstrap.py` and the shared stack in `health_knowledge_system/`.

## Coexistence with v5

| | v5 | v5.1 (this dir) |
|---|----|------------------|
| Port | `:8005` | `:8006` |
| Start | `health_rag_v5/start_bot.sh` | `health_rag_v6/start_v6.sh` |
| Tests | 0 | 25+ pytest (CI-gated) |
| Telegram | `@DeepSeekSN_bot` | `@health_m1_ecg_bot` (PR-F) |
| Data | `data/chroma_db/` | **same** `data/chroma_db/` |

## Running

```bash
cd health_rag_v6
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
bash start_v6.sh

curl -s http://localhost:8006/api/health | jq .
curl -s http://localhost:8006/api/status | jq .application_version  # "5.1.0"
```

## Tests

```bash
.venv/bin/pytest                   # CI-safe set (excludes live and golden)
.venv/bin/pytest -m live           # requires Ollama + Chroma
.venv/bin/pytest -m golden         # RAG regression suite
```

## Operating the release

- **[`docs/SYSTEM_GUIDE_RU.md`](SYSTEM_GUIDE_RU.md)** — полное руководство (установка, `.env`, компоненты среды, RAG)
- **[`docs/AGENT_INTEGRATION_RU.md`](AGENT_INTEGRATION_RU.md)** — **интеграция внешних агентов** (единый API `:8006`, Chroma/Ollama/ключи, SSE)
- **[`docs/API_REFERENCE_RU.md`](API_REFERENCE_RU.md)** — **полный справочник API** (83 маршрута `:8006`)
- **[`docs/DASHBOARD_API_MAP_RU.md`](DASHBOARD_API_MAP_RU.md)** — каждый элемент дашборда → HTTP → сервис
- [`docs/MODULE_OVERVIEW.md`](MODULE_OVERVIEW.md) — top-down map of all
  layers (server → orchestrator → services → adapters → shared stack)
  and the test layout that mirrors them.
- [`docs/CUTOVER.md`](CUTOVER.md) — operator runbook for migrating
  from the legacy flat v5.1 (`:8051`) to this modular release
  (`:8006`), including parity verification and rollback.
- [`scripts/parity_check.py`](../scripts/parity_check.py) — live
  parity harness that compares the legacy and modular servers on the
  golden set in [`tests/golden/golden_rag.yaml`](../tests/golden/golden_rag.yaml).
- [`bot/bot_v5_1.py`](../bot/bot_v5_1.py) — Telegram front-end. Pure
  rendering logic lives in `bot/formatters.py`; HTTP/SSE lives in
  `bot/v6_client.py`. `python-telegram-bot` is imported lazily.

## Dashboard

**URL:** http://localhost:8006/ (не `:8000` / `:8003` — там нет Web CSV API).

`static/dashboard.html` — вкладки: Статус, Темы, Сбор, **PubMed CSV**, **Web CSV**, PDF, YouTube, Запрос, GraphRAG, …

CSV-импорт: [`docs/INGEST_CSV.md`](INGEST_CSV.md).

Parity audit: [`AUDIT_DASHBOARD_V4_PARITY.md`](AUDIT_DASHBOARD_V4_PARITY.md), ADR-008.

## Audit and roadmap

The full audit of v3 / v4 / v5 / v5.1 / v6 and the PR-bundle roadmap
(PR-A through PR-F) lives in
[`../V5_1_AUDIT_AND_PLAN.md`](../V5_1_AUDIT_AND_PLAN.md). Dashboard
parity is covered by:

- ADR-008 ([`adr/008-dashboard-parity-http-routers.md`](adr/008-dashboard-parity-http-routers.md))
  — thin HTTP routers, dashboard mount, services for collect / YouTube
  / transcribe / PDF / topics / query / stats.
- ADR-009 ([`adr/009-graph-monitor-iterative-utils-parity.md`](adr/009-graph-monitor-iterative-utils-parity.md))
  — GraphRAG, Monitor, Iterative RAG, dedup/retag/debug, and Telegram
  process control.

After ADR-008 + ADR-009 the dashboard works end-to-end against `:8006`.
