# V6 Reuse-First Migration Plan

**Date:** 2026-05-26  
**Strategy:** **port working v5 code → adapt → wire** — not greenfield rewrite  
**Goal:** fastest path to v6 parity + autonomy on `:8006`  
**Prerequisite:** PR1+PR2 scaffold ✅ (session, health, tools registry, chat contract)

---

## Principles

1. **Copy first, refactor later** — parity before elegance  
2. **Keep v6 wins** — `SessionStore`, `tool_registry`, contract-first chat errors  
3. **Keep shared stack imports** — `collectors/`, `ingestion_agent`, `vector_store`  
4. **No runtime v5** — all copied code lives under `health_rag_v6/`  
5. **Defer v6-only features** (publish FSM, ModeRouter, HippoRAG) until **parity re-audit passes**

---

## What NOT to rewrite from scratch

| Component | Instead |
|-----------|---------|
| RAG answer generation | Copy `agent_tools.query_rag` |
| PDF export | Copy `_write_pdf` + helpers verbatim |
| Collect local path | Copy `_collect_local` + `_collect_via_api` |
| improve_text | Copy function |
| save_result | Copy function + empty-text guard |
| ReAct planner loop | Copy `run_agent_turn` + `deepseek_call` |
| SSE streaming | Copy `_chat_stream_events` |
| Telegram bot | Copy `agent_bot.py` → `bot_v6.py` |
| Prompts | Copy `prompts.py` |

---

## Minimal path to parity (fastest)

**4 phases, reuse-heavy.** Estimated **~15–20 source files moved/adapted**, not ~50 rewritten.

```
Phase R0 ──► Phase R1 ──► Phase R2 ──► Phase R3 ──► RE-AUDIT
(scaffold)   (tools)      (HTTP+SSE)   (Telegram)    (ready gate)
   ✅           copy         copy         copy          test
```

---

## Phase R0 — Already done (PR1+PR2)

**Do not redo.**

- [x] `bootstrap.py`, `start_v6.sh`, `.env.example`
- [x] `SessionStore`, session API
- [x] `status_adapter`, `topics_adapter`, `tool_registry` (2 tools)
- [x] Chat contract (501) + tests
- [x] `GET /api/health`, `/api/status`, `/api/tools`, `/api/topics`

**Reconcile:** do **not** copy v5 `get_status` / `list_topics` — wire copied tools to existing adapters.

---

## Phase R1 — Copy tool bodies (parity core)

**Objective:** all 6 v5 tools callable from v6 via `tool_registry.execute()`.

| Step | Action | Source (v5) | Target (v6) | Adaptation |
|------|--------|-------------|-------------|------------|
| R1.1 | Copy prompts | `prompts.py` | `prompts/system.py`, `prompts/rag.py`, `prompts/editor.py` | rename only |
| R1.2 | Copy PDF stack | `agent_tools._write_pdf*` | `services/pdf_export.py` | paths |
| R1.3 | Copy export | `agent_tools.save_result` | `services/export_service.py` | `OUTPUT_DIR=v6/results`; add empty-text guard |
| R1.4 | Copy editor | `agent_tools.improve_text` | `services/editor_service.py` | env from `core/config.py` |
| R1.5 | Copy RAG | `agent_tools.query_rag`, `_embed`, `_get_collection` | `services/rag_service.py` | env paths; keep logic |
| R1.6 | Copy collect | `collect_articles`, `_collect_*`, `_read_sse_stream` | `services/collect_service.py`, `adapters/sse_reader.py` | use `bootstrap` not sys.path |
| R1.7 | Copy config | env constants from `agent_tools` top | `core/config.py` | single source |
| R1.8 | Register tools | — | `orchestrator/tool_registry.py` | 6 handlers → services |
| R1.9 | Copy tool dispatch | `agent.call_tool` + `_last_document_from_history` | `orchestrator/tool_dispatch.py` | thin wrapper |
| R1.10 | Copy TOOL_DEFS | `agent.TOOL_DEFS` | `orchestrator/tool_defs.py` | G1 |

**Tests (no new behavior):**

- Port-style tests: each copied tool returns same shape as v5 on fixture/mocks  
- `save_result("")` → error (fix on copy)  
- `query_rag` on known topic — smoke (reuse E2E scenario A)

**Exit criteria:** `tool_registry.execute("query_rag", …)` returns real answer; all 6 tools registered.

**Explicitly NOT in R1:** new RetrievalService, citation validator, publish FSM.

---

## Phase R2 — Copy HTTP agent + SSE (replace 501)

**Objective:** v6 answers chat; SSE event shape matches v5/Telegram expectations.

| Step | Action | Source | Target | Adaptation |
|------|--------|--------|--------|------------|
| R2.1 | Copy planner | `agent.run_agent_turn`, `deepseek_call` | `orchestrator/planner.py` | accept `SessionRecord`, not global list |
| R2.2 | Wire chat | `services/chat_service.py` | same | call planner; keep 400/404 JSON; 501 only if planner stub |
| R2.3 | Copy sync chat | `server_v5.chat` | `server_v6.py` | session_id from body |
| R2.4 | Copy SSE | `server_v5._chat_stream_events` | `server_v6.py` | session-scoped messages; same event types |
| R2.5 | Add routes | `POST/GET /api/chat/stream` | `server_v6.py` | mirror v5 |

**Tests:**

- Extend `test_chat_contract.py` — valid message → 200 + answer (not 501)  
- SSE integration test — events: status, tool, answer  
- Re-run E2E scenarios A–D against `:8006`

**Exit criteria:** `POST :8006/api/chat/stream` completes query_rag → save_result chain.

---

## Phase R3 — Copy Telegram (autonomy)

**Objective:** user workflow works with v5 **stopped**.

| Step | Action | Source | Target | Adaptation |
|------|--------|--------|--------|------------|
| R3.1 | Copy bot | `agent_bot.py` | `bot_v6.py` | `V6_SERVER_URL=http://localhost:8006` |
| R3.2 | Session map | — | `bot_v6.py` | `chat_id → session_id` persisted in memory |
| R3.3 | Clear/history | bot clear button | call v6 session clear API | |
| R3.4 | Start script | `start_bot.sh` | `start_v6_bot.sh` | server_v6 + bot_v6; port 8006 only |
| R3.5 | Env | v5 `.env` keys | v6 `.env.example` | `TELEGRAM_BOT_TOKEN`, `DEEPSEEK_*`, `OUTPUT_DIR` |

**Manual:** E2E scenario A via Telegram (see `E2E_MANUAL_STEPS_FOR_USER.md`).

**Exit criteria:** Telegram message → RAG answer → PDF path on disk; v5 process not required.

---

## Phase R4 — Re-audit (no new features)

Run `V6_READINESS_AUDIT.md` checklist again:

- [ ] 6/6 tools  
- [ ] chat + SSE  
- [ ] bot_v6  
- [ ] v6 E2E log green  
- [ ] v5 can be stopped  
- [ ] documentation updated  

**Only after green:** consider v6-only enhancements (publish FSM, ModeRouter, HippoRAG, `query_rag.py` adapter).

---

## Optional Phase R+ (post-parity, not blocking)

| Enhancement | Approach |
|-------------|----------|
| Replace `_get_collection` with `vector_store` | G3 refactor **after** parity tests pass |
| Wire `query_rag.py` multi-section | adapter, don't delete v5-path until parity script OK |
| Publish draft/review | **new** v6 feature on top of copied `save_result` |
| Telegram PDF attachment | `send_document` in bot_v6 |
| Session persistence (Redis/SQLite) | infra PR |
| Status cache (4s scan) | tiny perf PR |

---

## File tree after Phase R1–R3 (target)

```
health_rag_v6/
├── bot_v6.py                    ← copy agent_bot.py
├── start_v6_bot.sh              ← copy start_bot.sh pattern
├── core/config.py               ← env constants
├── prompts/
│   ├── system.py                ← SYSTEM_PROMPT
│   ├── rag.py                   ← PROMPT_RAG
│   └── editor.py                ← PROMPT_EDITOR
├── services/
│   ├── rag_service.py           ← query_rag
│   ├── collect_service.py       ← collect_articles
│   ├── editor_service.py        ← improve_text
│   ├── export_service.py        ← save_result
│   ├── pdf_export.py            ← _write_pdf*
│   ├── chat_service.py          ← wired to planner
│   └── status_service.py        ← existing
├── orchestrator/
│   ├── planner.py               ← run_agent_turn
│   ├── tool_defs.py             ← TOOL_DEFS
│   ├── tool_dispatch.py         ← call_tool
│   └── tool_registry.py         ← 6 tools
├── adapters/
│   ├── status_adapter.py        ← keep (no v5 copy)
│   ├── topics_adapter.py        ← keep
│   └── sse_reader.py            ← _read_sse_stream
└── results/                     ← PDF/md output
```

---

## PR mapping (reuse-first, not old Sprint rewrite plan)

| Old label | Reuse-first phase | Content |
|-----------|-------------------|---------|
| PR3 (old) | **R1 + R2** | copy tools + planner + SSE — **not** new RetrievalService |
| PR4 | **R3** | bot_v6 |
| PR5 | **R4** | re-audit + docs |
| Sprint 3 publish | **R+** | after parity |

---

## Risk controls

| Risk | Mitigation |
|------|------------|
| Copy drift from v5 bugfixes | Document «v5 frozen»; cherry-pick bugfixes into v6 copies explicitly |
| Monolith split breaks imports | One PR per service file; run tests after each move |
| Dual maintenance | v5 frozen; v6 becomes sole edit target after parity |
| Empty PDF bug | Fix on copy in R1.3 |
| Slow status scan | Defer cache to R+ |

---

## Success metric

**v6 ready** when:

- User can run **only** `start_v6_bot.sh`  
- Complete flow: ask → RAG → save PDF → Telegram text reply  
- `V6_READINESS_AUDIT.md` → all gates green  
- **Without** importing any `health_rag_v5` module  

---

## Immediate next step (planning only)

**Approve Phase R1 file list** → first implementation PR title:

`feat(v6): port v5 tool bodies into services (reuse-first parity R1)`

No code until explicit go.

---

*Companion doc: `V5_MODULE_REUSE_AUDIT.md`*
