# Health RAG v6 — Test Plan (PR1 + PR2)

Scope: validation only. No retrieval, planner, collect, Telegram, publish.  
Target: `health_rag_v6` on `:8006`, coexistence with v5 on `:8005`.

**Version under test:** `6.0.0-pr2`  
**Automated baseline:** `pytest tests/ -q` (19 tests)

---

## 1. Startup / shutdown

| Field | Value |
|-------|-------|
| **Goal** | v6 starts on `:8006`, stops cleanly, does not bind `:8005` |
| **Steps** | 1. `cd health_rag_v6 && bash start_v6.sh` 2. `curl :8006/api/health` 3. Re-run `start_v6.sh` (stop + start) 4. Check `logs/server_v6.log` |
| **Expected** | PID file created; health HTTP 200; old process killed; port 8006 only |
| **Severity if broken** | **Critical** — blocks any manual QA |

---

## 2. GET /api/health

| Field | Value |
|-------|-------|
| **Goal** | Structured health payload; Chroma + Ollama probes |
| **Steps** | `curl -s http://localhost:8006/api/health \| python3 -m json.tool` |
| **Expected** | HTTP 200; `app.version` = `6.0.0-pr2`; `chroma.reachable` true; `db_chunks` > 0; `port` = 8006 |
| **Severity if broken** | **High** — ops/monitoring broken |

Note: health currently scans Chroma (~4–5s on ~107k chunks). Slow but functional.

---

## 3. GET /api/status

| Field | Value |
|-------|-------|
| **Goal** | Status via tool registry; tools list exposed |
| **Steps** | `curl -s http://localhost:8006/api/status` |
| **Expected** | HTTP 200; `v6.tools` = `["get_status","list_topics"]`; `status.server_ok` true; `status.db_chunks` matches health |
| **Severity if broken** | **High** — dashboard/clients rely on stats |

---

## 4. GET /api/tools

| Field | Value |
|-------|-------|
| **Goal** | Discovery-only tool metadata |
| **Steps** | `curl -s http://localhost:8006/api/tools` |
| **Expected** | HTTP 200; 2 tools with `name`, `description`, `parameters`; names match `v6.tools` in `/api/status` |
| **Severity if broken** | **Medium** — planner integration prep |

No `POST /api/tools/execute` in PR2.

---

## 5. GET /api/topics

| Field | Value |
|-------|-------|
| **Goal** | Read-only topic catalog from shared JSON |
| **Steps** | `curl -s http://localhost:8006/api/topics` |
| **Expected** | HTTP 200; `topics[]` with `key`, `name_ru`; `count` = len(topics); `catalog_paths` non-empty when catalog exists |
| **Severity if broken** | **Medium** — topic picker / collect prep |

---

## 6. Missing catalog

| Field | Value |
|-------|-------|
| **Goal** | Graceful empty catalog (no 500) |
| **Steps** | Mock empty catalog or temporarily unset `CUSTOM_TOPICS_FILE` / rename catalog in test env |
| **Expected** | HTTP 200; `topics: []`, `count: 0`, `warning: "custom_topics.json не найден"` |
| **Severity if broken** | **Medium** — fresh install UX |

---

## 7. POST /api/chat — contract

| Field | Value |
|-------|-------|
| **Goal** | Contract-first chat without retrieval |
| **Steps** | See MANUAL_QA_CHECKLIST.md |
| **Expected** | Blank message → 400 `message_required`; unknown session → 404 `session_not_found`; valid → 501 `not_ready_for_chat`; flat JSON (no `detail` wrapper) |
| **Severity if broken** | **Critical** — PR2 core contract |

---

## 8. Chat persists message on 501

| Field | Value |
|-------|-------|
| **Goal** | User message saved even when chat not ready |
| **Steps** | 1. POST chat (no session_id) → capture `session_id` 2. POST chat again with same session 3. GET `/api/session/{id}/history` |
| **Expected** | Both return 501; `messages_count` increments; history contains user messages; `updated_at` changes |
| **Severity if broken** | **High** — session contract broken |

---

## 9. Session lifecycle

| Field | Value |
|-------|-------|
| **Goal** | CRUD-ish session API works |
| **Steps** | POST `/api/session` → GET history → POST clear → GET history |
| **Expected** | Create 200; history 200; clear empties messages; unknown session → 404 |
| **Severity if broken** | **High** |

---

## 10. Invalid inputs

| Field | Value |
|-------|-------|
| **Goal** | Predictable errors |
| **Steps** | Empty/whitespace message; zero UUID session; missing JSON fields |
| **Expected** | 400/404 with stable `code` field on chat; no silent 200 |
| **Severity if broken** | **Medium** |

---

## 11. Repeated requests

| Field | Value |
|-------|-------|
| **Goal** | Idempotent read endpoints; stable tool list |
| **Steps** | Call `/api/status` and `/api/tools` 3× in a row |
| **Expected** | All HTTP 200; same tool names; no drift |
| **Severity if broken** | **Medium** |

---

## 12. Two parallel sessions

| Field | Value |
|-------|-------|
| **Goal** | Session isolation |
| **Steps** | Two chat POSTs without `session_id`; verify distinct IDs and isolated histories |
| **Expected** | Different `session_id`; each history has only its own messages |
| **Severity if broken** | **High** — data leak risk |

---

## 13. Restart behavior

| Field | Value |
|-------|-------|
| **Goal** | Document in-memory session semantics |
| **Steps** | 1. Create session + chat message 2. `bash start_v6.sh` 3. GET history |
| **Expected** | Server restarts OK; **sessions lost** (404) — known PR2 limitation |
| **Severity if broken** | **Low** for PR2 (document); **Medium** before production |

---

## 14. Coexistence v5 (:8005) + v6 (:8006)

| Field | Value |
|-------|-------|
| **Goal** | Both stacks run without interference |
| **Steps** | With both up: v5 `/api/status`, v5 `/api/chat`, v6 endpoints |
| **Expected** | v5 status 200; v5 chat 200 with answer; v6 unaffected; separate ports |
| **Severity if broken** | **Critical** — migration strategy invalid |

---

## Execution order (recommended)

1. `pytest tests/ -q`
2. Start v6 (`start_v6.sh`) — confirm `6.0.0-pr2`
3. MANUAL_QA_CHECKLIST.md top to bottom
4. Restart + session loss check
5. Side-by-side v5 + v6
6. Fill VALIDATION_REPORT.md

---

## Pass criteria for PR3 gate

- All pytest green
- Chat contract checks pass manually
- v5 + v6 coexist without regression
- No **Critical** open findings (or documented waivers)
