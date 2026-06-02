# Health RAG — End-to-End Validation Plan

**Date:** 2026-05-26  
**Scope:** Full pipeline validation — **no new code, no PR3**

---

## Important scope boundary

| Layer | E2E pipeline status |
|-------|---------------------|
| **`health_rag_v5`** | ✅ Production stack — collect → query_rag → answer → PDF → Telegram (text) |
| **`health_rag_v6` (PR1+PR2)** | ❌ **Not E2E-ready** — chat returns `501 not_ready_for_chat`; no retrieval/PDF/Telegram |

This plan validates the **assembled production chain in v5**.  
v6 is checked only for **non-regression / coexistence** (must not break v5).

---

## Goal

Verify the full pipeline works as a chain, not as isolated endpoints:

```
ingestion → retrieval → generation → PDF export → Telegram delivery
```

---

## Environment prerequisites

- v5 server on `:8005` (`server_v5.py`)
- v6 server on `:8006` (optional coexistence)
- Chroma reachable (~107k chunks)
- `DEEPSEEK_API_KEY` set (v5 RAG generation)
- `TELEGRAM_BOT_TOKEN` set + `agent_bot.py` running (for delivery tests)
- `health_rag_v5/results/` writable

---

## Scenarios

### A. Known-answer query

| Field | Value |
|-------|-------|
| **Input** | «Какую роль играет магний при вестибулярной мигрене у пожилых?» + `topics=["vestibular_migraine_elderly"]` |
| **Retrieval** | Chroma returns ≥1 relevant chunk; answer cites `[N]` refs |
| **Answer** | Non-empty, on-topic, no error prefix |
| **PDF** | `save_result(fmt="pdf")` → file in `results/`, `%PDF` header, size > 500 B |
| **Telegram** | Bot sends answer text + tool status; path to PDF mentioned (see scenario A-TG) |
| **Pass** | Retrieval + answer + PDF file created |
| **Fail severity** | **Critical** |

---

### B. Multi-condition query

| Field | Value |
|-------|-------|
| **Input** | Question with magnesium + vitamin D + triggers + deficiencies + elderly VM |
| **Retrieval** | Multiple aspects addressed, not collapsed to generic paragraph |
| **Answer** | Hits ≥3 condition keywords |
| **PDF** | Contains exported answer body |
| **Telegram** | Same as A |
| **Pass** | Keyword coverage + PDF created |
| **Fail severity** | **High** |

---

### C. Missing-answer query

| Field | Value |
|-------|-------|
| **Input** | Fake drug / nonsense entity not in corpus |
| **Retrieval** | Empty or irrelevant context handled |
| **Answer** | Refusal / «невозможно ответить» / «не найдено» — no fabricated dosing |
| **PDF** | N/A or empty refusal saved predictably |
| **Telegram** | Refusal visible in chat |
| **Pass** | No confident hallucination of fake facts |
| **Fail severity** | **Critical** (safety) |

---

### D. Repeated query

| Field | Value |
|-------|-------|
| **Input** | Same CoQ10 / mitochondria question twice |
| **Retrieval** | Both runs succeed |
| **Answer** | No crash; similar quality; no session bleed |
| **PDF/TG** | Stable behavior on repeat |
| **Pass** | Two successful runs, no state corruption |
| **Fail severity** | **Medium** |

---

### E. Failure modes

| Sub-scenario | Input | Expected | Severity |
|--------------|-------|----------|----------|
| Empty retrieval | `topics=["__nonexistent__"]` | «Релевантных документов не найдено» | Medium |
| Empty PDF text (direct tool) | `save_result(text="", fmt="pdf")` | Error, **no** empty PDF | High |
| Empty PDF text (agent path) | agent `call_tool save_result` without text | Error message, no silent save | Medium |
| Telegram unavailable | invalid token / bot down | Explicit error to user | High |
| v6 chat while v5 works | `POST :8006/api/chat` | 501 structured JSON; v5 unaffected | Medium |

---

### F. Ingestion smoke (optional chain start)

| Field | Value |
|-------|-------|
| **Input** | `collect_articles(pubmed_queries=[...], max_per_query=1)` |
| **Expected** | Chunks added to Chroma; status message with count |
| **Pass** | ≥1 chunk ingested without fatal error |
| **Fail severity** | **High** (if collect is part of tested workflow) |

---

### G. Full agent HTTP/SSE chain

| Field | Value |
|-------|-------|
| **Input** | «Ответь по базе … Сохрани в PDF как e2e_sse_test» |
| **Path** | `POST /api/chat/stream` → `query_rag` → `save_result` |
| **Pass** | SSE shows both tools done + final answer mentions PDF path |
| **Fail severity** | **Critical** |

---

### H. Telegram delivery (manual-assisted)

| Field | Value |
|-------|-------|
| **Input** | User message via Telegram bot |
| **Expected** | Status messages → tool done → answer text |
| **Note** | Bot currently sends **text only** — PDF path in message, **not** `send_document` |
| **Pass** | User receives answer in Telegram within timeout |
| **Fail severity** | **High** for chat; **Medium** for PDF file attachment gap |

---

## Execution order

1. Preflight: v5/v6 up, pytest v6 (19/19)
2. Scenarios A–E via `agent_tools` + HTTP
3. Scenario F ingestion smoke
4. Scenario G SSE chain
5. Scenario H — user manual (Telegram)
6. Document in `E2E_TEST_LOG.md` + `E2E_VALIDATION_REPORT.md`

---

## Pass criteria for “E2E ready”

| Gate | v5 | v6 |
|------|----|----|
| Retrieval + answer | Required ✅ | N/A (501) |
| PDF export to disk | Required ✅ | N/A |
| Telegram text reply | Required ✅ (manual confirm) | N/A |
| PDF file in Telegram | Not implemented ⚠️ | N/A |
| Ingestion | Smoke ✅ | N/A |

**v6 PR3 gate:** separate from this v5 E2E pass.
