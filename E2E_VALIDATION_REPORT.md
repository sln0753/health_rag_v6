# E2E Validation Report

**Date:** 2026-05-26  
**Scope:** Full pipeline — collect → RAG → answer → PDF → Telegram  
**Primary stack:** `health_rag_v5` (production)  
**Parallel check:** `health_rag_v6` (PR1+PR2 — not E2E-capable by design)

---

## Executive summary

The **v5 production pipeline works end-to-end** for retrieval, generation, PDF export to disk, and agent-orchestrated flows (HTTP + SSE). Ingestion smoke test added 4 PubMed chunks successfully.

**Two gaps found:**

1. **Bug:** direct `save_result(text="", fmt="pdf")` creates an empty PDF instead of returning an error (agent layer blocks empty text; tool layer does not).
2. **Product gap:** Telegram bot sends **text replies only** — it does **not** `send_document` PDF files to the chat.

**v6 does not participate in this pipeline** — chat returns `501 not_ready_for_chat` as designed. v6 does not block v5.

**Blockers before PR3:** none for v6 contract work; one optional tiny bugfix for v5 `save_result` empty PDF.

---

## What works end-to-end (v5)

| Stage | Status | Evidence |
|-------|--------|----------|
| **Ingestion** | ✅ Partial smoke | PubMed collect +4 chunks in ~10s |
| **Retrieval** | ✅ | Chroma query returns docs; empty topic → explicit message |
| **Generation** | ✅ | DeepSeek answers with `[N]` citations; ~12–24s |
| **Agent orchestration** | ✅ | HTTP `/api/chat` and SSE `/api/chat/stream` invoke tools |
| **PDF export** | ✅ | Valid `%PDF` files in `results/` (known, multi, SSE tests) |
| **SSE chain query→PDF** | ✅ | `query_rag` → `save_result` → answer with path |
| **Missing-answer safety** | ✅ | Refusal on fake drug query |
| **Repeated queries** | ✅ | Stable second run |
| **v5 + v6 coexistence** | ✅ | Both ports up; v5 chat works |

---

## What works partially

| Item | Status | Detail |
|------|--------|--------|
| **Telegram delivery** | ⚠️ Partial | Bot running; forwards SSE events as text; **no PDF attachment** |
| **PDF content verification** | ⚠️ Weak auto-check | Files created with correct size/header; text extraction not run (no pypdf) |
| **Ingestion via topic key only** | ⚠️ Depends on config | `breathing` + wikipedia-only failed — needs queries in topic or explicit pubmed_queries |
| **Collection as full E2E start** | ⚠️ Not timed end-to-end | Smoke only (1 PubMed article); full 5–30 min collect not run |

---

## What is broken / gaps

### B1 — Empty PDF on empty text (bug)

| | |
|---|---|
| **Repro** | `agent_tools.save_result("", fmt="pdf", filename="e2e_empty")` |
| **Actual** | Creates `e2e_empty.pdf` (~24KB, title-only) + «Сохранено» |
| **Expected** | Error like agent path: «параметр text обязателен» |
| **Severity** | **Medium** |
| **Blocker?** | No — agent path protected; direct/tool misuse edge case |
| **Fix** | Tiny bugfix in `agent_tools.save_result` — validate non-empty text before `_write_pdf` |

### B2 — Telegram does not deliver PDF files

| | |
|---|---|
| **Observed** | `agent_bot.py` has no `send_document`; user gets text + path `results/foo.pdf` |
| **Expected (user ask)** | «отправка результата в Telegram» may imply file delivery |
| **Severity** | **Medium** (expectation vs implementation) |
| **Blocker?** | No for PR3 v6; product decision for v5 |
| **Fix** | Optional enhancement — attach PDF when `save_result` completes |

### B3 — v6 not E2E (by design, not a bug)

| | |
|---|---|
| **Observed** | `POST /api/chat` → 501 `not_ready_for_chat` |
| **Severity** | N/A |
| **Note** | Full pipeline remains on v5 until PR3 |

---

## Blockers

| Blocker | For PR3 v6? | For v5 daily use? |
|---------|-------------|-------------------|
| Empty PDF bug | No | No (agent guards) |
| Telegram no PDF attach | No | No (text works) |
| v6 no retrieval | **Expected** | N/A |

**No critical blockers.**

---

## Manual follow-up required

See `E2E_MANUAL_STEPS_FOR_USER.md`:

1. **Telegram live message** — confirm text delivery in your chat
2. **Optional:** confirm PDF path in Telegram message is actionable for you
3. **Optional:** open `results/e2e_sse_test.pdf` visually

---

## Tiny bugfix PR before PR3?

| Item | Recommend? |
|------|------------|
| v5 `save_result` empty-text guard | **Optional** — 5-line fix in v5 (user said don't change v5 unless needed — **propose only, don't implement**) |
| Telegram `send_document` | Separate product PR, not PR3 |
| v6 retrieval | **PR3 scope** — not this pass |

**Recommendation:** Proceed to PR3 planning without mandatory bugfix. Optionally file tiny v5 guard PR separately if you want tool-layer parity with agent layer.

---

## Readiness assessment

| System | E2E pipeline | Ready for PR3 design? |
|--------|--------------|------------------------|
| **v5** | ✅ Works (text Telegram; PDF on disk) | N/A (frozen) |
| **v6** | ❌ Intentionally incomplete | ✅ Yes — contract layer validated separately |

---

## Sign-off

End-to-end validation of the **assembled production chain (v5)** is **successful** with documented gaps. v6 remains a scaffold/orchestration layer until PR3 adds retrieval.
