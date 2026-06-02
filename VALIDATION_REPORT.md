# Health RAG v6 — Validation Report

**Date:** 2026-05-26 (re-run)  
**Scope:** PR1 + PR2 only — no PR3, no code changes during this pass  
**Version tested:** `6.0.0-pr2`  
**Evidence:** `TEST_EXECUTION_LOG.md`, `MANUAL_QA_CHECKLIST.md`

---

## Executive summary

Current `health_rag_v6` is **stable and contract-compliant** within its declared PR1+PR2 scope. All automated tests pass (**19/19**). Live API validation covers health, status, tools, topics, chat contract, session lifecycle, restart semantics, v5 coexistence, and performance smoke — **36/36 scenarios pass**.

**No blockers for PR3 planning.** Optional tiny bugfix PR recommended for performance (Chroma scan caching) and error JSON consistency — not required before PR3.

---

## What passed

### Automated

| Check | Result |
|-------|--------|
| `pytest tests/ -q` | ✅ 19/19 |
| v5 untouched (`git diff health_rag_v5/`) | ✅ empty |

### Live API

| Area | Result |
|------|--------|
| `/api/health` — 200, chunks > 0, version pr2 | ✅ |
| `/api/status` — tools, server_ok, chunks match health | ✅ |
| `/api/tools` — 2 tools, schema complete, names match status | ✅ |
| `/api/topics` — count consistency, shape, catalog_paths | ✅ |
| Repeated reads (status/tools ×3) | ✅ stable |
| Chat 400/404/501 contract | ✅ |
| Message persist on 501 + updated_at | ✅ |
| Empty/null session_id → new session | ✅ |
| Session create / clear / reuse | ✅ |
| Parallel session isolation | ✅ |
| Restart → session 404 (expected) | ✅ |
| v5 + v6 coexistence | ✅ |
| v5 chat while v6 up | ✅ |

---

## What did not pass

**No product failures.** One automated harness mistake (empty message + empty session_id) was corrected on retest — not a product bug.

---

## Findings / rough edges

### F1 — Slow `/api/health` and `/api/status` (~4.3s avg)

| | |
|---|---|
| **Cause** | `status_adapter.chroma_chunk_count()` paginates all ~107k chunk metadatas per request |
| **Severity** | Medium (performance) |
| **Blocker?** | No |
| **Fix before PR3?** | Optional — cache with TTL (~60s) |

### F2 — In-memory sessions lost on restart

| | |
|---|---|
| **Cause** | `SessionStore` is process-local |
| **Severity** | Low (PR2) / Medium (production) |
| **Blocker?** | No — documented expected behavior |
| **Fix before PR3?** | No — separate persistence PR later |

### F3 — Inconsistent error JSON on session endpoints

| | |
|---|---|
| **Observed** | Chat/errors: flat `{code, message, ...}`; session 404: FastAPI `{"detail": "session not found"}` |
| **Severity** | Low (paper cut) |
| **Blocker?** | No |
| **Fix before PR3?** | Optional tiny PR |

### F4 — Missing catalog: mock-only validation

| | |
|---|---|
| **Observed** | Logic verified via mock; live env has valid catalog (4 topics) |
| **Severity** | Low |
| **Blocker?** | No |
| **Fix before PR3?** | No — optional manual follow-up |

### F5 — Stale server after code update

| | |
|---|---|
| **Observed** | Running process can show old version until `start_v6.sh` |
| **Severity** | Low (ops) |
| **Blocker?** | No |
| **Fix before PR3?** | Document only |

---

## Contract assessment

| Contract | Verdict |
|----------|---------|
| `POST /api/chat` PR2 | ✅ Meets spec |
| `GET /api/status` + `GET /api/tools` | ✅ Consistent |
| `GET /api/topics` | ✅ Fast, correct shape |
| Session API errors | ⚠️ Legacy FastAPI wrapper |
| Restart semantics | ⚠️ Undocumented in API (404 only) |

---

## Blockers vs non-blockers

| Item | Blocker for PR3? |
|------|------------------|
| Chat contract | No — pass |
| Tool registry | No — pass |
| v5 coexistence | No — pass |
| Slow health/status | No — perf debt |
| Session persistence | No — known limitation |
| Error JSON inconsistency | No — polish |

**Blockers before PR3: none.**

---

## Tiny bugfix PR before PR3?

| Recommendation | Priority |
|----------------|----------|
| Cache Chroma counts for health/status | P2 — nice to have |
| Structured JSON for session 404/clear | P3 — optional |
| **Proceed to PR3 without bugfix PR** | ✅ Acceptable |

---

## Readiness assessment

| Gate | Status |
|------|--------|
| PR1 scaffold | ✅ Ready |
| PR2 contract layer | ✅ Ready |
| PR3 retrieval integration | ✅ Safe to **plan** (not implement yet) |

---

## Sign-off

Validation pass complete. No functional regressions found. Document limitations (in-memory sessions, slow health/status) and proceed to PR3 discussion when approved.
