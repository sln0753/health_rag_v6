# E2E Test Execution Log

**Run:** 2026-05-26 22:25–22:28 UTC  
**Executor:** automated (Cursor) + architecture review  
**Stack:** v5 `:8005` (pipeline), v6 `:8006` (coexistence only)

---

## Preflight

| Step | Command | Output | Result |
|------|---------|--------|--------|
| v6 pytest | `cd health_rag_v6 && .venv/bin/pytest tests/ -q` | 19 passed | **PASS** |
| v5 status | `GET :8005/api/status` | 200, db_chunks=107256 | **PASS** |
| v6 version | `GET :8006/api/health` | 6.0.0-pr2 | **PASS** |
| Telegram bot | `pgrep agent_bot` | pid 18488 running | **PASS** |
| v5 diff untouched | `git diff health_rag_v5/` | 0 bytes | **PASS** |

---

## Scenario A — Known-answer query

| Step | Command / action | Output | Result |
|------|------------------|--------|--------|
| RAG query | `query_rag(..., topics=["vestibular_migraine_elderly"], n_results=8)` | len=1862, refs `[N]`, 12.4s | **PASS** |
| PDF export | `save_result(..., fmt="pdf", filename=e2e_known_*)` | `results/e2e_known_86dccd95.pdf`, 24KB+ | **PASS** |
| PDF header | read first bytes | `%PDF` | **PASS** |
| HTTP agent | `POST :8005/api/chat` CoQ10 question | answer len=797, 17.8s | **PASS** |
| Telegram | not auto-tested | see MANUAL | **MANUAL** |

---

## Scenario B — Multi-condition query

| Step | Command | Output | Result |
|------|---------|--------|--------|
| RAG | magnesium + vit D + triggers + elderly VM | keywords_hit=4, len=4204, 24s | **PASS** |
| PDF | `save_result(..., fmt="pdf")` | `e2e_multi_*.pdf`, 47004 B | **PASS** |

---

## Scenario C — Missing-answer query

| Step | Command | Output | Result |
|------|---------|--------|--------|
| Fake drug query | `query_rag("ZZZ-9999-FAKE...")` | «невозможно ответить» / no dosing fiction | **PASS** |

---

## Scenario D — Repeated query

| Step | Command | Output | Result |
|------|---------|--------|--------|
| Same query ×2 | CoQ10 / mitochondria | len1=1097, len2=1135, no errors | **PASS** |

---

## Scenario E — Failure modes

| Step | Command | Output | Result |
|------|---------|--------|--------|
| Empty retrieval | `topics=["__nonexistent_topic_key__"]` | «Релевантных документов не найдено» | **PASS** |
| Empty text → PDF (direct tool) | `save_result("", fmt="pdf")` | Created `e2e_empty.pdf` 24KB — **should error** | **FAIL** |
| Empty text → agent path | `call_tool save_result` w/o text | Returns error string (agent.py L308) | **PASS** (agent layer) |
| PDF font | `_find_unicode_font()` | Arial Unicode.ttf found | **PASS** |
| v6 not E2E | `POST :8006/api/chat` | HTTP 501, `not_ready_for_chat` | **PASS** (expected) |

---

## Scenario F — Ingestion smoke

| Step | Command | Output | Result |
|------|---------|--------|--------|
| Wikipedia topic-only | `collect_articles(topics=["breathing"], sources=["wikipedia"], max=1)` | «Не найдено запросов…» | **SKIP** (topic has no wiki queries) |
| PubMed explicit | `collect_articles(pubmed_queries=["magnesium vestibular migraine elderly"], max=1)` | +4 chunks, 10s | **PASS** |

---

## Scenario G — Full SSE chain (query → PDF)

| Step | Command | Output | Result |
|------|---------|--------|--------|
| SSE stream | `POST :8005/api/chat/stream` «CoQ10… сохрани PDF e2e_sse_test» | `query_rag` done → `save_result` done → answer | **PASS** |
| PDF file | `results/e2e_sse_test.pdf` | 40380 B | **PASS** |
| PDF content | compressed streams (strings grep inconclusive) | file size + tool result path | **PASS** (weak text verify) |

SSE excerpt:
```
tool query_rag → done (CoQ10 answer with [1][5])
tool save_result → done (results/ → e2e_sse_test.pdf)
answer → "PDF сохранён: results/e2e_sse_test.pdf"
```

---

## Scenario H — Telegram delivery

| Step | Command | Output | Result |
|------|---------|--------|--------|
| Bot process | `pgrep agent_bot` | running | **PASS** |
| Bot → PDF file | grep `send_document` in agent_bot.py | **not found** | **GAP** (text-only delivery) |
| Live message | requires user | see `E2E_MANUAL_STEPS_FOR_USER.md` | **MANUAL** |

---

## v6 coexistence (non-E2E)

| Step | Command | Result |
|------|---------|--------|
| v6 chat | `POST :8006/api/chat` | 501 + session persist — **PASS** (by design) |
| v5 while v6 up | status + chat | **PASS** |

---

## Performance notes (informational)

| Operation | Latency |
|-----------|---------|
| `query_rag` known-answer | ~12s |
| `query_rag` multi-condition | ~24s |
| `POST /api/chat` | ~18s |
| PubMed collect x1 | ~10s |
| v6 `/api/status` | ~4.3s (Chroma scan) |

---

## Summary

| Category | Pass | Fail | Manual | Skip |
|----------|------|------|--------|------|
| v5 pipeline | 14 | 1 | 1 | 1 |
| v6 scope | 2 | 0 | 0 | 0 |

**Single product FAIL:** `save_result("", fmt="pdf")` creates empty PDF instead of error (direct tool path).

**Single GAP:** Telegram does not attach PDF files — text path only.
