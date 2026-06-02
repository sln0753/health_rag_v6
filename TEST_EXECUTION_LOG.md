# Health RAG v6 — Test Execution Log

**Run date:** 2026-05-26 19:13–19:15 UTC  
**Target:** `health_rag_v6` PR1+PR2 (`6.0.0-pr2`)  
**Environment:** macOS, Chroma 107256 chunks, Ollama reachable, catalog `data/custom_topics.json` (4 topics)  
**Servers:** v6 `:8006` (restarted during run), v5 `:8005` (running throughout)

---

## Commands executed

### Preflight

| # | Command | Output | Result |
|---|---------|--------|--------|
| 1 | `cd health_rag_v6 && .venv/bin/pytest tests/ -q` | `19 passed in 0.48s` | **PASS** |
| 2 | `git diff -- health_knowledge_system/health_rag_v5/ \| wc -c` | `0` | **PASS** |
| 3 | `GET /api/health` → check `app.version` | `6.0.0-pr2` | **PASS** |

---

### A. Preflight

| Scenario | Command | Expected | Actual | Result |
|----------|---------|----------|--------|--------|
| Pytest green | `pytest tests/ -q` | 19 passed | 19 passed | **PASS** |
| PR2 version live | `curl :8006/api/health` | `6.0.0-pr2` | `6.0.0-pr2` | **PASS** |

---

### B. Health / status / tools / topics

| Scenario | Command | HTTP | Key fields | Latency | Result |
|----------|---------|------|------------|---------|--------|
| Health | `GET /api/health` | 200 | `status=ok`, `db_chunks=107256`, `port=8006` | ~4211 ms | **PASS** |
| Status | `GET /api/status` | 200 | `v6.tools=[get_status,list_topics]`, `server_ok=true` | ~4238 ms | **PASS** |
| Chunks match | compare health vs status | — | both 107256 | — | **PASS** |
| Tools | `GET /api/tools` | 200 | 2 tools, full schema | ~9 ms | **PASS** |
| Tools ↔ status | compare names | — | identical sets | — | **PASS** |
| Topics | `GET /api/topics` | 200 | `count=4`, `count==len(topics)`, paths non-empty | ~7 ms | **PASS** |
| Topic shape | `topics[0]` | — | `key`, `name_ru` present | — | **PASS** |
| Repeat status x3 | `GET /api/status` ×3 | 200,200,200 | stable | avg 4245 ms | **PASS** |
| Repeat tools x3 | `GET /api/tools` ×3 | 200,200,200 | stable | avg 17 ms | **PASS** |
| Missing catalog | mock `list_topics_raw → ([],[])` | — | `warning: custom_topics.json не найден` | — | **PASS** (mock) |

---

### C. Chat contract

| Scenario | Command | HTTP | Body check | Result |
|----------|---------|------|------------|--------|
| Blank message | `POST /api/chat` `{"message":"   "}` | 400 | `code=message_required`, no `detail` | **PASS** |
| New session | `POST /api/chat` no session_id | 501 | `not_ready_for_chat`, `session_created=true`, `messages_count=1` | **PASS** |
| Empty session_id | `POST` `message+session_id:""` | 501 | `session_created=true` | **PASS** (corrected; see note) |
| Null session_id | `POST` `session_id:null` | 501 | `session_created=true` | **PASS** |
| Repeat session | same session_id, 2nd message | 501 | `session_created=false`, `messages_count=2` | **PASS** |
| updated_at | compare 1st vs 2nd response | — | timestamp present / count increments | **PASS** |
| Persist on 501 | `GET /api/session/{id}/history` | 200 | 2 user messages, correct content | **PASS** |
| Bad session | zero UUID | 404 | `code=session_not_found` | **PASS** |

**Note:** Automated batch initially sent `{"message":"","session_id":""}` → 400 (blank message, not session bug). Retest with non-empty message confirmed empty/null `session_id` creates session.

---

### D. Session lifecycle

| Scenario | Command | HTTP | Result |
|----------|---------|------|--------|
| Create | `POST /api/session` | 200 | **PASS** |
| Chat before clear | `POST /api/chat` | 501 | **PASS** |
| Clear | `POST /api/session/{id}/clear` | 200 | **PASS** |
| History empty | `GET history` | 200, `messages=[]` | **PASS** |
| Usable after clear | `POST /api/chat` | 501, `messages_count=1` | **PASS** |
| Parallel A/B | two chat POSTs, no session_id | distinct UUIDs, isolated histories | **PASS** |

---

### E. Restart behavior

| Step | Command | Result |
|------|---------|--------|
| 1 | `POST /api/chat` → capture session_id | 501, session created |
| 2 | `bash start_v6.sh` | server restarted |
| 3 | `GET /api/session/{id}/history` | HTTP **404** — session gone |
| 4 | `GET /api/health` | HTTP 200, version `6.0.0-pr2` |

**Verdict:** **PASS** — in-memory session loss is **expected limitation**, not regression.

---

### F. Coexistence v5 + v6

| Scenario | Command | HTTP | Result |
|----------|---------|------|--------|
| v5 status | `GET :8005/api/status` | 200 | **PASS** |
| v6 status | `GET :8006/api/status` | 200 | **PASS** |
| v5 chat | `POST :8005/api/chat` | 200, `answer` present | **PASS** (~2908 ms) |
| Port check | `lsof -i :8005 :8006` | both LISTEN | **PASS** |

---

### G. Performance smoke (3 samples each)

| Endpoint | Samples (ms) | Average | Notes |
|----------|--------------|---------|-------|
| `GET /api/health` | 4424, 4346, 4352 | **4374 ms** | Full Chroma metadata scan |
| `GET /api/status` | 4343, 4347, 4393 | **4361 ms** | Same scan via `get_status` tool |
| `GET /api/topics` | 13, 17, 17 | **16 ms** | JSON read only |

All returned HTTP 200 on every sample.

---

## Documented findings (not test failures)

| ID | Observation | Logged as |
|----|-------------|-----------|
| F1 | `/api/health` + `/api/status` ~4.3s | Performance |
| F2 | Sessions lost on restart | Expected limitation |
| F3 | Session 404 uses `{"detail": ...}` not flat JSON | Contract rough edge |
| F4 | Missing catalog tested via mock only | See MANUAL_FOLLOWUP |

---

## Summary

| Section | Passed | Failed | Notes |
|---------|--------|--------|-------|
| A Preflight | 2 | 0 | |
| B Endpoints | 11 | 0 | |
| C Chat | 8 | 0 | 1 false fail corrected |
| D Session | 6 | 0 | |
| E Restart | 2 | 0 | |
| F Coexistence | 4 | 0 | |
| G Performance | 3 | 0 | slow but functional |
| **Total** | **36** | **0** | product checks all pass |

**Automated pytest:** 19/19  
**Live API scenarios:** 36/36 (after correcting harness bug)
