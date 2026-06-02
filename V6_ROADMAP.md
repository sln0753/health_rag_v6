# V6 Roadmap — 3 Sprints

**Constraint:** `health_rag_v5/` **must remain untouched** (bugfix-only if critical).  
**Workspace:** `health_rag_v6/` on port **8006**.

---

## Sprint overview

| Sprint | Focus | v6 milestone |
|--------|-------|--------------|
| **1** | Scaffold + safe runtime | Boot, session, stub tools, health API |
| **2** | Retrieval + validation | Shared adapters, gates, provenance |
| **3** | Orchestration + publish | Modes, draft/review/canonical, parity |

---

# Sprint 1 — v6 Scaffold and Safe Runtime

## Goals

1. Create minimal `health_rag_v6/` application shell
2. Independent process on port 8006
3. Session isolation from day one
4. Typed `AgentState`
5. Adapters skeleton calling shared stack (read-only / status first)
6. Zero changes to v5 and shared storage contracts

## Scope

**In:** directory structure, server, session, 2–3 stub tools, tests, start script  
**Out:** full RAG quality, publish workflow, Telegram cutover, rerank

## Files / modules (new in v6)

```
health_rag_v6/
├── server_v6.py
├── cli.py
├── start_v6.sh
├── .env.example
├── requirements.txt
├── orchestration/state.py
├── orchestration/session_store.py
├── orchestrator/planner.py          # minimal ReAct
├── orchestrator/tool_registry.py
├── adapters/chroma_status_adapter.py
├── adapters/vector_store_adapter.py  # search only, Sprint 1
├── services/status_service.py
├── models/tool_result.py
├── prompts/system.py
└── tests/test_session.py, test_health.py
```

## Deliverables

- [ ] `bash start_v6.sh` starts server on 8006
- [ ] `GET /api/health` returns chroma + ollama status via adapters
- [ ] `POST /api/session` + chat with `session_id`
- [ ] Tools: `get_status`, `list_topics` (delegate to shared catalog reader)
- [ ] Stub `query_rag`: vector search via adapter + placeholder answer OR passthrough message «Sprint 2»
- [ ] README.md quickstart

## Acceptance criteria

- [ ] v5 on 8005 still runs simultaneously
- [ ] No files modified under `health_rag_v5/` (verify git diff)
- [ ] No new dependencies in shared `knowledge_base/` required for v5
- [ ] Two v6 sessions have isolated histories (test)
- [ ] Shared Chroma read works; v6 does not create new collection name

## Test strategy

- pytest: session CRUD, health endpoint mock
- Manual: curl v5 status + v6 health in parallel
- Smoke: `get_status` chunk count matches v5 ±0

## Rollback plan

Delete `health_rag_v6/` directory — v5 unaffected.

## What must remain untouched in v5

- All of `health_rag_v5/*`
- `start_bot.sh` default behavior
- Telegram bot pointing to v5

---

# Sprint 2 — Retrieval + Validation

## Goals

1. `RetrievalService` fully wired through adapters (no raw chromadb in v6 tools)
2. Sufficiency gate + citation validation
3. `ProvenanceRecord` + `RetrievalTrace` in AgentState
4. Modes `vector`, `hippo`, `research` implemented honestly
5. Lite rerank in service layer
6. Parity script vs v5 on golden questions

## Scope

**In:** retrieval, validation, collect adapter, improve_text, parity script  
**Out:** publish workflow, mode router polish, Telegram v6

## Files / modules

```
health_rag_v6/
├── adapters/query_rag_adapter.py
├── adapters/hippo_adapter.py
├── adapters/collect_adapter.py
├── adapters/llm_adapter.py
├── services/retrieval_service.py
├── services/validation_service.py
├── services/collect_service.py
├── models/provenance.py
├── models/retrieval_trace.py
├── prompts/rag.py, editor.py
├── scripts/parity_check.py
└── tests/test_retrieval.py, test_validation.py, golden_rag.yaml
```

## Deliverables

- [ ] `query_rag` tool uses RetrievalService end-to-end
- [ ] `collect_articles` via CollectAdapter (v3 API + local fallback)
- [ ] `improve_text` with citation guard
- [ ] Sufficiency refusal on empty/low-score retrieval
- [ ] `V6_RETRIEVAL=stub` flag for Sprint 1 behavior rollback inside v6 only
- [ ] Parity report JSON for 5+ golden queries

## Acceptance criteria

- [ ] grep: no `import chromadb` in v6 services (only in adapters if unavoidable via vector_store)
- [ ] `search_mode=hybrid` either works or explicit error — never silent
- [ ] Golden set: ≥80% pass keyword + min citation rules vs v5 baseline
- [ ] Provenance sidecar populated on successful RAG
- [ ] v5 unchanged; shared `vector_store.py` changes only if backward-compatible

## Test strategy

- Unit: SufficiencyGate, CitationValidator
- Integration: RetrievalService with live Ollama (skip in CI)
- Parity: script compares v5:8005 vs v6:8006 (manual/scheduled)

## Rollback plan

- Env `V6_RETRIEVAL=stub` in v6
- Stop v6 process; v5 continues as production

## What must remain untouched in v5

- Entire v5 codebase
- v5 Telegram bot
- Shared adapter changes must not break v5 `agent_tools` direct chromadb usage

---

# Sprint 3 — Orchestration + Publish Discipline

## Goals

1. Explicit `ModeRouter` (ask / research / collect / canonize)
2. Publish workflow: draft → reviewed → canonical
3. Obsidian only via `publish_note`
4. Provenance block in markdown exports
5. Optional `bot_v6.py` for parallel Telegram testing
6. Metrics + expanded tests

## Scope

**In:** publish service, mode router, new tools, review queue, bot optional  
**Out:** GraphRAG hybrid, RAGAS, v5 deprecation

## Files / modules

```
health_rag_v6/
├── orchestrator/mode_router.py
├── services/publish_service.py
├── bot_v6.py                    # optional, separate token
├── results/drafts/, review_queue/
├── server_v6.py                 # /api/publish, /api/draft/*
└── tests/test_publish.py, test_modes.py
```

## Deliverables

- [ ] Tools: `save_draft`, `mark_reviewed`, `publish_note`, `export_pdf`
- [ ] Obsidian path: `{OBSIDIAN_CATEGORY}-v6/` or env `OBSIDIAN_V6_CATEGORY`
- [ ] Review queue index + API list drafts
- [ ] Mode-aware system prompts
- [ ] `GET /api/metrics`
- [ ] README cutover guide (not mandatory switch)

## Acceptance criteria

- [ ] save never writes Obsidian without publish tool
- [ ] Publish blocked unless status=reviewed (409)
- [ ] Canonize mode refuses publish on failed validation
- [ ] ≥20 pytest tests in v6 suite
- [ ] v5 still default for `start_bot.sh`
- [ ] User can run v5 and v6 Telegram bots with different tokens in parallel

## Test strategy

- FSM tests for draft → reviewed → canonical
- E2E: temp Obsidian vault directory
- Manual: full research → draft → review → publish flow

## Rollback plan

- Keep using v5 Telegram + v5 save behavior
- v6 Obsidian subfolder isolates experimental publishes

## What must remain untouched in v5

- All v5 files
- v5 Obsidian category path (v6 uses separate subfolder)

---

# Cross-sprint timeline

```mermaid
gantt
  title v6 parallel to stable v5
  dateFormat YYYY-MM-DD
  section v5
  Stable production           :done, v5, 2026-05-26, 90d
  section v6
  Sprint 1 Scaffold           :s1, 2026-05-27, 14d
  Sprint 2 Retrieval          :s2, after s1, 21d
  Sprint 3 Publish              :s3, after s2, 21d
  Parallel parity run           :par, after s2, 28d
```

---

# Shared module touch policy

| Sprint | May modify shared? | Condition |
|--------|-------------------|-----------|
| 1 | Prefer no | If yes: additive only (new optional params) |
| 2 | Limited | `vector_store.search` expose score; v5 ignores |
| 3 | Limited | Optional shared `utils/pdf_export.py` extraction — separate PR + v5 import optional |

Any shared change requires: **v5 smoke test note in PR description**.

---

# Definition of Done (v6 MVP)

- [ ] Sprints 1–3 acceptance criteria met
- [ ] Parity script documents v5 vs v6 for golden set
- [ ] v5 daily workflow unchanged
- [ ] User can opt into v6 via `start_v6.sh` without data migration
- [ ] `V6_BACKLOG.md` P0 items closed

---

# First PR after planning (see executive summary)

**Sprint 1 / V6-001–005:** scaffold + session + health — no retrieval refactor.
