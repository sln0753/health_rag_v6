# V6 Readiness Audit

**Date:** 2026-05-26  
**Scope:** PR1 + PR2 (`6.0.0-pr2`) — **audit only, no new code**  
**Method:** codebase inventory + existing validation artifacts + `V6_READINESS_CRITERIA.md`  
**Verdict:** **NOT READY**

---

## Process followed

1. ✅ Development stopped (audit-only pass)  
2. ✅ v6 vs v5 mandatory features compared  
3. ✅ v6 vs v6 planned mandatory features compared  
4. ✅ Autonomy checked  
5. ✅ Test coverage checked  
6. ✅ Documentation checked  
7. ✅ Honest status recorded below  
8. ✅ Gap list + closure order (no implementation)

---

## 7. Final status

| | |
|---|---|
| **v6 ready for cutover?** | **NO** |
| **PR1+PR2 milestone** | **COMPLETE** (scaffold + contract layer) |
| **Safe to stop v5 and use v6 only?** | **NO** |
| **Safe to start new architecture (GraphRAG, deprecation)?** | **NO** |

---

## 2. Gate 1 — v5 mandatory features (production-used)

Source of truth: v5 `TOOL_DEFS` (6 tools) + `server_v5.py` (6 HTTP routes) + `agent_bot.py` (Telegram).

### Tools

| v5 tool | Used in production | v6 equivalent | Status |
|---------|-------------------|---------------|--------|
| `get_status` | ✅ | `tool_registry.get_status` | ✅ **Done** |
| `list_topics` | ✅ | `tool_registry.list_topics` + `GET /api/topics` | ✅ **Done** |
| `collect_articles` | ✅ | — | ❌ **Missing** |
| `query_rag` | ✅ | — (chat → 501) | ❌ **Missing** |
| `improve_text` | ✅ | — | ❌ **Missing** |
| `save_result` (md/txt/pdf) | ✅ | — | ❌ **Missing** |

**Tools parity: 2 / 6 (33%)**

### HTTP / UX surfaces

| v5 surface | v6 equivalent | Status |
|------------|---------------|--------|
| `GET /api/status` | `GET /api/status` (+ `v6.tools`) | ✅ **Done** (different shape) |
| `GET /api/history` | `GET /api/session/{id}/history` | ✅ **Done** (session-scoped, better) |
| `POST /api/history/clear` | `POST /api/session/{id}/clear` | ✅ **Done** |
| `POST /api/chat` (answers) | `POST /api/chat` | ❌ **501 only** |
| `POST /api/chat/stream` (SSE) | — | ❌ **Missing** |
| `GET /api/chat/stream` | — | ❌ **Missing** |
| — | `GET /api/health` | ✅ v6-only (extra) |
| — | `GET /api/tools` | ✅ v6-only (extra) |
| — | `GET /api/topics` | ✅ v6-only (extra) |
| — | `POST /api/session` | ✅ v6-only (extra) |

**User-facing chat/RAG parity: 0 / 2 chat modes that answer**

### Delivery channels

| Channel | v5 | v6 | Status |
|---------|----|----|--------|
| HTTP sync chat | ✅ | ❌ 501 | **Missing** |
| HTTP SSE agent | ✅ | ❌ | **Missing** |
| Telegram | ✅ `agent_bot.py` → :8005 | ❌ no `bot_v6.py` | **Missing** |
| CLI `agent.py` | ✅ | ❌ no `cli.py` | **Missing** (P1 in backlog) |

### Export / pipeline stages

| Pipeline stage | v5 validated (E2E log) | v6 | Status |
|----------------|------------------------|-----|--------|
| Ingestion / collect | ✅ smoke | ❌ | **Missing** |
| Retrieval | ✅ | ❌ | **Missing** |
| Generation / answer | ✅ | ❌ | **Missing** |
| PDF → `results/` | ✅ | ❌ | **Missing** |
| Telegram delivery | ⚠️ text only | ❌ | **Missing** |

**Gate 1 result: FAIL** — core production workflow not in v6.

---

## 3. Gate 2 — v6 planned mandatory features

Source: `V6_BACKLOG.md` (83 tickets), `V6_ROADMAP.md` (3 sprints).

### Sprint 1 (scaffold) — backlog vs reality

| Ticket | Item | Status |
|--------|------|--------|
| V6-001 | workspace | ✅ |
| V6-002 | start_v6.sh | ✅ |
| V6-003 | bootstrap + requirements | ✅ |
| V6-004 | server skeleton | ✅ (expanded PR2) |
| V6-005 | ToolResult | ✅ |
| V6-010 | SessionStore | ✅ |
| V6-011 | AgentState | ✅ |
| V6-012 | session API | ✅ |
| V6-013 | chat + SSE + session_id | 🟡 **Partial** — contract + 501; no SSE, no answers |
| V6-014 | cli.py | ❌ |
| V6-020 | chroma status adapter | 🟡 as `status_adapter.py` |
| V6-021 | vector_store search adapter | ❌ |
| V6-026 | topics catalog | 🟡 as `topics_adapter.py` |
| V6-060 | tool_registry full | 🟡 **2 tools only** (need 6+) |
| V6-061 | planner ReAct | ❌ |
| V6-070 | GET /api/health | ✅ |
| V6-072 | pytest foundation | 🟡 19 tests (target ≥20 at cutover) |

**Sprint 1: ~60% by ticket count; ~40% by acceptance criteria (chat/SSE/planner missing)**

### Sprint 2 (retrieval + validation) — not started

| Area | P0 tickets | Status |
|------|------------|--------|
| Adapters (query_rag, collect, llm, hippo) | V6-022–025 | ❌ all |
| RetrievalService + modes + rerank | V6-030–032 | ❌ all |
| Provenance | V6-033 | ❌ |
| Sufficiency + citation + improve_text | V6-040–042 | ❌ all |
| Golden tests + parity script | V6-073, V6-080 | ❌ |

**Sprint 2: 0%**

### Sprint 3 (orchestration + publish + Telegram) — not started

| Area | P0 tickets | Status |
|------|------------|--------|
| Publish FSM | V6-050–055 | ❌ all |
| ModeRouter + canonize guard | V6-062, V6-063 | ❌ |
| bot_v6.py | V6-081 | ❌ |
| Cutover README | V6-082 | ❌ |
| GET /api/metrics | V6-074 | ❌ |

**Sprint 3: 0%**

### Files planned in roadmap but absent in v6

```
orchestrator/planner.py          ❌
orchestrator/mode_router.py      ❌
adapters/query_rag_adapter.py    ❌
adapters/collect_adapter.py      ❌
adapters/llm_adapter.py          ❌
services/retrieval_service.py    ❌
services/validation_service.py   ❌
services/publish_service.py        ❌
services/collect_service.py        ❌
bot_v6.py                          ❌
cli.py                             ❌
scripts/parity_check.py            ❌
tests/golden_rag.yaml              ❌
```

**Gate 2 result: FAIL** — ~15–20% of full v6 plan implemented.

---

## 4. Gate 3 — Autonomy (no v5 runtime dependency)

### Code dependency scan

```bash
grep -r "health_rag_v5\|server_v5\|agent_tools\|agent_bot" health_rag_v6/**/*.py
# → no matches
```

| Check | Result |
|-------|--------|
| v6 imports v5 Python modules | ✅ **None** |
| v6 HTTP calls to `:8005` | ✅ **None in code** |
| v6 uses shared Chroma / `knowledge_base` | ✅ **Yes** (allowed) |
| v6 can replace v5 for daily user workflow | ❌ **No** |
| Production Telegram still requires v5 | ✅ **Yes** — blocker for cutover |
| `chat_service.py` mentions v5 in 501 message | ℹ️ UX hint only, not runtime dep |

**Gate 3 result: PARTIAL PASS**

- **Technical autonomy (data layer):** ✅ v6 reads shared stack directly  
- **Operational autonomy (user workflow):** ❌ v5 still required for RAG/PDF/Telegram

---

## 5. Gate 4 — Test coverage

### Automated (v6 pytest)

| File | Covers | Gap |
|------|--------|-----|
| `test_session.py` | SessionStore isolation | — |
| `test_health.py` | health, status tools list, chat 501 | no live Chroma |
| `test_tool_registry.py` | 2 tools, unknown tool | no collect/query |
| `test_topics.py` | topics service + endpoint | — |
| `test_chat_contract.py` | 400/404/501, persist | no real answers |

**Count:** 19 passed — **scaffold only**

### Not covered (required for ready)

| Area | Test exists? |
|------|--------------|
| `query_rag` / RetrievalService | ❌ |
| `collect_articles` | ❌ |
| `improve_text` | ❌ |
| `save_result` / PDF export | ❌ |
| SSE `/api/chat/stream` | ❌ |
| Golden RAG parity vs v5 | ❌ |
| v6 E2E: collect→query→PDF | ❌ |
| v6 Telegram (`bot_v6`) | ❌ |
| Publish FSM | ❌ |

### Existing validation artifacts (what they actually prove)

| Document | Proves v6 ready? |
|----------|------------------|
| `VALIDATION_REPORT.md` | PR2 contract stable — **not E2E** |
| `E2E_VALIDATION_REPORT.md` | **v5** pipeline works — **not v6** |
| `TEST_EXECUTION_LOG.md` | v6 HTTP contract + coexistence |

**Gate 4 result: FAIL** for readiness; **PASS** for PR2 scope only.

---

## 6. Gate 5 — Documentation

| Document | Required for ready | Status |
|----------|---------------------|--------|
| README (run, ports) | ✅ | ✅ present, PR2 level |
| What is implemented | ✅ | 🟡 README says 501; no full feature matrix |
| How to test | ✅ | ✅ TEST_PLAN, MANUAL_QA, E2E plans |
| Known limitations | ✅ | ✅ VALIDATION_REPORT, E2E gaps |
| API contract reference (all endpoints) | ✅ | 🟡 chat only; session errors inconsistent |
| Cutover guide v5→v6 | ✅ | ❌ missing (V6-082) |
| V6_READINESS_CRITERIA | ✅ | ✅ this audit cycle |
| Honest «not ready» statement | ✅ | ✅ this file |

**Gate 5 result: PARTIAL PASS** — validation docs strong; cutover + full API ref missing.

---

## Consolidated gap list

### P0 — blocks «v6 ready»

| ID | Gap | Closes in |
|----|-----|-----------|
| G1 | No `query_rag` / RetrievalService | Sprint 2 |
| G2 | No real chat answers (501 only) | Sprint 2 |
| G3 | No SSE agent stream | Sprint 2 |
| G4 | No `collect_articles` | Sprint 2 |
| G5 | No `improve_text` | Sprint 2 |
| G6 | No PDF / save (`save_draft` + `export_pdf`) | Sprint 3 |
| G7 | No `bot_v6.py` / Telegram on :8006 | Sprint 3 |
| G8 | No publish workflow (draft/review/publish) | Sprint 3 |
| G9 | No planner / full tool_registry (6+ tools) | Sprint 2–3 |
| G10 | No v6 E2E test pass (RAG→PDF→TG) | After G1–G7 |
| G11 | No parity / golden tests vs v5 | Sprint 2 |
| G12 | No cutover documentation | Sprint 3 |

### P1 — should fix before cutover, not block Sprint 2 start

| ID | Gap |
|----|-----|
| G13 | In-memory sessions lost on restart (documented) |
| G14 | Slow `/api/health` + `/api/status` (~4.3s Chroma scan) |
| G15 | Session 404 uses FastAPI `detail` vs flat JSON |
| G16 | `cli.py` optional REPL |

### Out of scope for «ready» (already known)

| Item | Note |
|------|------|
| v5 `save_result("")` empty PDF bug | v5 issue; not v6 |
| v5 Telegram text-only (no PDF attach) | product gap in v5 |

---

## 8. Gap closure order (recommended — no code until approved)

| Phase | Work | Closes | Est. |
|-------|------|--------|------|
| **A** | Sprint 2 core: RetrievalService, adapters, `query_rag` tool, chat answers, SSE, collect, improve_text, validation | G1–G5, G9 (partial), G11 | Large |
| **B** | Sprint 3 publish: save_draft, export_pdf, review API, publish_note | G6, G8 | Medium |
| **C** | Sprint 3 delivery: planner polish, ModeRouter, `bot_v6.py` | G7, G9 (full) | Medium |
| **D** | Testing: golden set, v6 E2E suite, parity script | G10, G11 | Medium |
| **E** | Docs: feature matrix, API ref, CUTOVER.md | G12, Gate 5 | Small |
| **F** | Polish: session persistence, status cache, error JSON | G13–G15 | Small optional |

**Do not start Phase F or new architecture until A–E complete and re-audit passes.**

---

## Scorecard (all six gates)

| # | Gate | Result |
|---|------|--------|
| 1 | v5 feature parity | 🔴 **FAIL** (33% tools) |
| 2 | v6 planned features | 🔴 **FAIL** (~15–20%) |
| 3 | Autonomy | 🟡 **PARTIAL** (data ✅, workflow ❌) |
| 4 | Testing | 🔴 **FAIL** for ready / 🟢 for PR2 |
| 5 | Documentation | 🟡 **PARTIAL** |
| 6 | Next architecture blocked | ✅ **YES** — correctly blocked |

---

## What IS done and validated (do not re-do)

PR1+PR2 deliverables are **complete and tested** for their declared scope:

- SessionStore + session API  
- Health / status / tools / topics  
- Tool registry (2 tools)  
- Chat contract (501 + persist)  
- Coexistence with v5  
- 19 pytest + manual QA logs  

**This is foundation work — not duplication waste.**

---

## Next step (choose one — no code until decision)

1. **Approve Phase A breakdown** (Sprint 2 / ex-PR3) as the only next development track  
2. **Re-audit after Phase A** before starting Phase B  
3. **Optional:** tiny v6 polish PR (G14/G15 only) — only if you want before Phase A  

**Default recommendation:** proceed to **Phase A planning** (not implementation) — write Sprint 2 PR breakdown mapped to G1–G5.

---

*Audit performed without modifying application code. References: `6.0.0-pr2`, commit `98fea0e` on `health-rag-v6-scaffold`.*
