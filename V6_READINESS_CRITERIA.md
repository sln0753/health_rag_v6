# V6 Readiness Criteria — Definition of Done

**Status:** policy document (2026-05-26)  
**Rule:** v6 is **not ready for cutover** until **all six gates** below pass.  
**Current milestone:** PR1+PR2 complete — **scaffold only**, not v6-ready.

---

## The six gates

### Gate 1 — v5 feature parity (used in production)

Every capability that exists in v5 **and is actually used** must have a v6 equivalent.

| v5 capability | v6 status | Target sprint |
|---------------|-----------|---------------|
| `get_status` / Chroma stats | ✅ PR2 (`tool_registry`) | Sprint 1 ✓ |
| `list_topics` | ✅ PR2 | Sprint 1 ✓ |
| `collect_articles` | ❌ not in v6 | Sprint 2 |
| `query_rag` (retrieval + answer) | ❌ chat returns 501 | Sprint 2 |
| `improve_text` | ❌ | Sprint 2 |
| `save_result` (md/txt/pdf → `results/`) | ❌ | Sprint 3 (`save_draft` + `export_pdf`) |
| Obsidian publish (via save) | ❌ | Sprint 3 (`publish_note`, gated) |
| `POST /api/chat` (sync) | ❌ 501 contract only | Sprint 2–3 |
| `POST /api/chat/stream` (SSE) | ❌ | Sprint 2–3 |
| Telegram bot | ❌ still v5 `agent_bot.py` | Sprint 3 (`bot_v6.py`) |
| Session per client | ✅ v6 SessionStore | Sprint 1 ✓ |
| CLI (`agent.py`) | ❌ optional `cli.py` in roadmap | Sprint 3 optional |

**Pass condition:** all rows implemented and callable on `:8006` without v5 HTTP.

---

### Gate 2 — v6 planned features

All features planned for v6 (see `V6_ROADMAP.md`, `V6_BACKLOG.md`) must be implemented.

| Planned v6 feature | Status |
|--------------------|--------|
| Tool registry + structured `ToolResult` | ✅ PR2 |
| Contract-first session + chat errors | ✅ PR2 |
| `RetrievalService` + adapters (no raw chromadb in services) | ❌ Sprint 2 |
| Sufficiency + citation validation | ❌ Sprint 2 |
| `ProvenanceRecord` / `RetrievalTrace` | ❌ Sprint 2 |
| `collect` via CollectAdapter | ❌ Sprint 2 |
| `ModeRouter` (ask/research/collect/canonize) | ❌ Sprint 3 |
| Publish FSM: draft → reviewed → canonical | ❌ Sprint 3 |
| `publish_note` (Obsidian only via explicit tool) | ❌ Sprint 3 |
| `bot_v6.py` (parallel Telegram) | ❌ Sprint 3 |
| Parity script vs v5 golden queries | ❌ Sprint 2 |
| Metrics endpoint | ❌ Sprint 3 |

**Pass condition:** backlog P0/P1 tickets for Sprints 2–3 closed.

---

### Gate 3 — Autonomous runtime (no v5 dependency)

v6 must run **without** calling v5 on `:8005` at runtime.

| Dependency | Allowed? | Notes |
|------------|----------|-------|
| Shared Chroma (`data/chroma_db/`) | ✅ | shared stack, not v5 |
| Shared `knowledge_base/`, collectors, `query_rag.py` | ✅ | read/adapt via v6 adapters |
| v5 `server_v5.py` / `:8005` API | ❌ must not be required |
| v5 `agent_bot.py` | ❌ cutover requires `bot_v6.py` |
| v5 `agent_tools.py` imported by v6 | ❌ reimplement via v6 services |

**Current state:** v6 reads shared data directly ✅; production E2E still flows through v5 ❌.

**Pass condition:** `start_v6.sh` + optional `bot_v6.py` cover full user workflow; v5 can be stopped.

---

### Gate 4 — Testing

| Layer | Required | Current |
|-------|----------|---------|
| Unit / integration (pytest) | All v6 modules | 19 tests — scaffold only |
| HTTP contract tests | health, status, tools, topics, chat, SSE | PR2 partial |
| Retrieval golden set | ≥5 queries, parity vs v5 | ❌ |
| E2E: collect → query → answer | HTTP | ❌ (validated on v5 only) |
| E2E: PDF export | file on disk + content | ❌ v6 |
| E2E: Telegram workflow | bot_v6 message flow | ❌ |
| Failure modes | empty retrieval, save errors, delivery errors | partial (v5 E2E log) |
| Coexistence | v5 + v6 parallel without conflict | ✅ validated |

**Pass condition:** v6-specific `E2E_*` reports all green; pytest count ≥ roadmap target (≥20+).

---

### Gate 5 — Documentation

| Document | Purpose | Status |
|----------|---------|--------|
| README | run, ports, coexistence | ✅ PR2 (needs expansion at cutover) |
| V6_ROADMAP / BACKLOG | plan | ✅ |
| API contract reference | all endpoints + error shapes | partial (chat only) |
| Testing guide | pytest + manual QA + E2E | ✅ TEST_PLAN, MANUAL_QA, E2E_* |
| Known limitations | in-memory sessions, perf, etc. | ✅ VALIDATION_REPORT |
| Cutover guide | v5 → v6 for Telegram/users | ❌ Sprint 3 |
| **This file** | definition of done | ✅ |

**Pass condition:** README lists every tool/endpoint; limitations current; cutover guide exists.

---

### Gate 6 — Gate for new architecture work

**No new architecture phases** (GraphRAG, RAGAS, v5 deprecation, etc.) until Gates 1–5 pass.

Current position: **stay on Sprint 2/3 execution** — not Phase 4+ features.

---

## Summary scorecard (2026-05-26)

| Gate | Status |
|------|--------|
| 1. v5 parity | 🔴 ~25% (2/8 core tools) |
| 2. v6 planned features | 🔴 ~15% |
| 3. Autonomous runtime | 🟡 data-independent; workflow still v5 |
| 4. Testing | 🟡 scaffold QA ✅; v6 E2E ❌ |
| 5. Documentation | 🟡 validation docs ✅; cutover ❌ |
| 6. Next architecture | ⏸️ blocked until above green |

**Verdict:** PR1+PR2 = **foundation complete**. **v6-ready = false.**

---

## Remaining work (ordered)

1. **Sprint 2 / PR3+** — RetrievalService, query_rag tool, chat answers, collect, improve_text, SSE
2. **Sprint 3** — publish workflow, export_pdf, mode router, bot_v6
3. **Parity + E2E** — golden queries, full pipeline tests on `:8006`
4. **Docs cutover** — README + CUTOVER.md
5. **Then** — new architecture / v5 deprecation discussion

---

## Relationship to current validation artifacts

| Artifact | What it proves |
|----------|----------------|
| `VALIDATION_REPORT.md` | v6 PR1+PR2 contract layer stable |
| `E2E_VALIDATION_REPORT.md` | **v5** production pipeline works; v6 not E2E |
| This file | when v6 may replace v5 |

Do not interpret PR2 green tests as v6 production-ready.
