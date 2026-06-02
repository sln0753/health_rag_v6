# V6 Backlog — Ticket List

**Project:** `health_rag_v6` application layer (parallel to stable v5)  
**Legend:** P0 = blocking/safety · P1 = core · P2 = later  
**v5 policy:** `Touches v5?` should be **no** for all Sprint 1–3 tickets unless bugfix exception documented.

---

## Foundation

### V6-001 · Create v6 workspace directory
- **Priority:** P0
- **Why:** Isolated application layer without touching v5.
- **Files:** `health_rag_v6/` (README, `.env.example`, `requirements.txt`)
- **Plan:** Minimal package layout per `V6_TARGET_ARCHITECTURE.md`; document port 8006, shared `RAG_DATA_DIR`.
- **Acceptance:** Directory exists; README explains coexistence with v5.
- **Dependencies:** none
- **Independent:** yes
- **Touches v5:** no

### V6-002 · start_v6.sh launch script
- **Priority:** P0
- **Why:** Independent process lifecycle mirroring v5 pattern without modifying `start_bot.sh`.
- **Files:** `health_rag_v6/start_v6.sh`, `health_rag_v6/server_v6.py`
- **Plan:** Kill stale v6 on 8006 only; no v5 pid/port logic.
- **Acceptance:** Script starts server; v5 on 8005 unaffected when both run.
- **Dependencies:** V6-001, V6-004
- **Independent:** no
- **Touches v5:** no

### V6-003 · requirements.txt + path bootstrap
- **Priority:** P0
- **Why:** v6 venv imports shared modules via `sys.path` to parent `health_knowledge_system`.
- **Files:** `health_rag_v6/requirements.txt`, `health_rag_v6/bootstrap.py` or inline in server
- **Plan:** fastapi, uvicorn, pytest, requests, python-dotenv; path insert parent dir once.
- **Acceptance:** `from knowledge_base.vector_store import get_vector_store` works from v6 venv.
- **Dependencies:** V6-001
- **Independent:** yes
- **Touches v5:** no

### V6-004 · server_v6.py FastAPI skeleton
- **Priority:** P0
- **Why:** HTTP entry point separate from v5.
- **Files:** `health_rag_v6/server_v6.py`
- **Plan:** App title HealthRAG-v6; CORS; routes placeholder; `V6_PORT=8006`.
- **Acceptance:** `uvicorn` serves `/api/status` stub.
- **Dependencies:** V6-001, V6-003
- **Independent:** no
- **Touches v5:** no

### V6-005 · ToolResult + models package
- **Priority:** P1
- **Why:** Structured tool contracts from day one.
- **Files:** `health_rag_v6/models/tool_result.py`
- **Plan:** Dataclass `ToolResult(ok, text, data, error_code)`.
- **Acceptance:** Used by tool_registry in Sprint 1.
- **Dependencies:** V6-001
- **Independent:** yes
- **Touches v5:** no

---

## Runtime / Session

### V6-010 · SessionStore implementation
- **Priority:** P0
- **Why:** v6 must not repeat v5 global `_history` anti-pattern.
- **Files:** `health_rag_v6/orchestration/session_store.py`
- **Plan:** Thread-safe dict; create/get/clear; UUID sessions.
- **Acceptance:** Unit test: two sessions isolated.
- **Dependencies:** V6-001
- **Independent:** yes
- **Touches v5:** no

### V6-011 · AgentState dataclass
- **Priority:** P0
- **Why:** Typed orchestration state for validation/publish later.
- **Files:** `health_rag_v6/orchestration/state.py`
- **Plan:** Fields: mode, step_count, last_answer, last_provenance (optional null), draft_id, validation.
- **Acceptance:** Serialized in SessionRecord; updated via single helper.
- **Dependencies:** V6-010
- **Independent:** no
- **Touches v5:** no

### V6-012 · Session API endpoints
- **Priority:** P0
- **Why:** Client-managed sessions for API/Telegram v6.
- **Files:** `health_rag_v6/server_v6.py`
- **Plan:** `POST /api/session`, `GET /api/session/{id}/history`, `POST /api/session/{id}/clear`.
- **Acceptance:** FastAPI TestClient tests pass.
- **Dependencies:** V6-010, V6-004
- **Independent:** no
- **Touches v5:** no

### V6-013 · Chat + SSE with session_id
- **Priority:** P0
- **Why:** Parity with v5 UX on new runtime.
- **Files:** `server_v6.py`, `orchestrator/planner.py`
- **Plan:** Mirror v5 SSE event shapes; `asyncio.to_thread` for blocking tools.
- **Acceptance:** Stream returns status/tool/answer events; respects session_id.
- **Dependencies:** V6-012, V6-020
- **Independent:** no
- **Touches v5:** no

### V6-014 · cli.py REPL
- **Priority:** P2
- **Why:** Dev testing without Telegram.
- **Files:** `health_rag_v6/cli.py`
- **Plan:** Local session; calls planner in-process.
- **Acceptance:** One-turn chat works against live Chroma.
- **Dependencies:** V6-013
- **Independent:** yes
- **Touches v5:** no

---

## Adapters (shared seams)

### V6-020 · chroma_status_adapter
- **Priority:** P0
- **Why:** Status without duplicating Chroma logic.
- **Files:** `health_rag_v6/adapters/chroma_status_adapter.py`
- **Plan:** Wrap `get_vector_store()` count + topic stats scan (or reuse v5 logic pattern via shared store).
- **Acceptance:** `get_status` JSON matches v5 counts.
- **Dependencies:** V6-003
- **Independent:** yes
- **Touches v5:** no

### V6-021 · vector_store_adapter
- **Priority:** P0
- **Why:** Single retrieval seam; enables mocking.
- **Files:** `health_rag_v6/adapters/vector_store_adapter.py`
- **Plan:** `search(query, n, topics) -> list[Hit]` with score, metadata.
- **Acceptance:** Returns same ids as direct shared search for sample query.
- **Dependencies:** V6-003
- **Independent:** yes
- **Touches v5:** no

### V6-022 · llm_adapter facade
- **Priority:** P1
- **Why:** Unified local/cloud routing for v6 services.
- **Files:** `health_rag_v6/adapters/llm_adapter.py`
- **Plan:** Wrap `core.llm_router.get_router()` + optional DeepSeek for planner env flag.
- **Acceptance:** `V6_RAG_MODEL=local` uses Ollama.
- **Dependencies:** V6-003
- **Independent:** yes
- **Touches v5:** no

### V6-023 · query_rag_adapter
- **Priority:** P1
- **Why:** Reuse multi-section pipeline without copying `query_rag.py`.
- **Files:** `health_rag_v6/adapters/query_rag_adapter.py`
- **Plan:** Lazy import `query_rag.run(save=False)`; map sources to v6 ProvenanceRecord.
- **Acceptance:** Research mode returns multi-section md + source list.
- **Dependencies:** V6-021
- **Independent:** no
- **Touches v5:** no

### V6-024 · hippo_adapter
- **Priority:** P1
- **Why:** Optional graph-augmented retrieval from shared module.
- **Files:** `health_rag_v6/adapters/hippo_adapter.py`
- **Plan:** Wrap `HippoRetriever.retrieve()`; empty graph → explicit fallback flag.
- **Acceptance:** Returns hits or `graph_empty=True`.
- **Dependencies:** V6-021
- **Independent:** yes
- **Touches v5:** no

### V6-025 · collect_adapter
- **Priority:** P1
- **Why:** Full collect without duplicating collectors.
- **Files:** `health_rag_v6/adapters/collect_adapter.py`
- **Plan:** Try `RAG_SERVER_URL/api/collect` + SSE; fallback local collectors + `IngestionAgent(extract_triples=False)` matching v5 local behavior.
- **Acceptance:** Adds chunks to shared Chroma; idempotent dedup.
- **Dependencies:** V6-003
- **Independent:** yes
- **Touches v5:** no

### V6-026 · topics_catalog_adapter
- **Priority:** P1
- **Why:** Shared topic list reader (v3 json merge logic).
- **Files:** `health_rag_v6/adapters/topics_catalog_adapter.py`
- **Plan:** Read `health_rag_v3/data/custom_topics.json` + `RAG_DATA_DIR` merge — copy **logic** not file from v5.
- **Acceptance:** `list_topics` keys match v5 output.
- **Dependencies:** V6-003
- **Independent:** yes
- **Touches v5:** no

---

## Retrieval

### V6-030 · RetrievalService (vector path)
- **Priority:** P0
- **Why:** Core v6 value — unified retrieval without v5 duplicate stack.
- **Files:** `health_rag_v6/services/retrieval_service.py`, `prompts/rag.py`
- **Plan:** vector adapter → context → llm_adapter; build RetrievalTrace.
- **Acceptance:** `query_rag` tool uses only this service.
- **Dependencies:** V6-021, V6-022
- **Independent:** no
- **Touches v5:** no

### V6-031 · search_mode routing
- **Priority:** P0
- **Why:** Honest contracts (audit gap).
- **Files:** `retrieval_service.py`, tool schema in `tool_registry.py`
- **Plan:** Implement vector, hippo, research; reject unknown modes with error.
- **Acceptance:** Invalid mode never silently ignored.
- **Dependencies:** V6-030, V6-023, V6-024
- **Independent:** no
- **Touches v5:** no

### V6-032 · Lite rerank
- **Priority:** P1
- **Why:** pubmed/core boost for health queries.
- **Files:** `retrieval_service.py`
- **Plan:** Metadata source weights post vector search.
- **Acceptance:** Unit test reorder at equal embedding score.
- **Dependencies:** V6-030
- **Independent:** yes
- **Touches v5:** no

### V6-033 · ProvenanceRecord builder
- **Priority:** P0
- **Why:** Foundation for publish + audit.
- **Files:** `models/provenance.py`, `retrieval_service.py`
- **Plan:** Map Hit → source entries with chunk_id, score, pmid, url.
- **Acceptance:** Stored in AgentState after RAG.
- **Dependencies:** V6-030, V6-011
- **Independent:** no
- **Touches v5:** no

---

## Validation

### V6-040 · Sufficiency gate
- **Priority:** P0
- **Why:** Block confident answers on weak evidence.
- **Files:** `services/validation_service.py`, `core/config.py` (optional env thresholds)
- **Plan:** MIN_CHUNKS, MAX_DISTANCE; return refusal template.
- **Acceptance:** Empty retrieval skips LLM call.
- **Dependencies:** V6-030
- **Independent:** no
- **Touches v5:** no

### V6-041 · Citation validator
- **Priority:** P0
- **Why:** Preserve `[N]` traceability through edit.
- **Files:** `validation_service.py`
- **Plan:** Parse refs; validate range; diff pre/post improve_text.
- **Acceptance:** Edit rejected if >threshold citations lost.
- **Dependencies:** V6-030
- **Independent:** yes
- **Touches v5:** no

### V6-042 · improve_text service
- **Priority:** P1
- **Why:** Editor with validation guard.
- **Files:** `services/retrieval_service.py` or `editor_service.py`, `prompts/editor.py`
- **Plan:** llm_adapter + V6-041 check.
- **Acceptance:** Tool wired in registry; state.last_answer updated.
- **Dependencies:** V6-022, V6-041
- **Independent:** no
- **Touches v5:** no

### V6-043 · UserContext local loader
- **Priority:** P1
- **Why:** Keep PHI out of cloud planner prompt.
- **Files:** `services/context_loader.py`, `data/user_context.md` template in v6
- **Plan:** Load local file; inject only into local RAG prompts.
- **Acceptance:** Cloud planner system prompt has no raw demographics.
- **Dependencies:** V6-022
- **Independent:** yes
- **Touches v5:** no

---

## Publishing

### V6-050 · PublishService save_draft
- **Priority:** P0
- **Why:** Controlled artifact lifecycle.
- **Files:** `services/publish_service.py`, `results/drafts/`
- **Plan:** Write md + `.provenance.json`; return draft_id; status=draft.
- **Acceptance:** No Obsidian write on save.
- **Dependencies:** V6-033
- **Independent:** no
- **Touches v5:** no

### V6-051 · Provenance markdown block
- **Priority:** P0
- **Why:** Human-readable audit in exports.
- **Files:** `publish_service.py`, `models/provenance.py`
- **Plan:** Append `## Provenance` YAML section to draft md.
- **Acceptance:** Every draft contains structured sources.
- **Dependencies:** V6-050
- **Independent:** no
- **Touches v5:** no

### V6-052 · Review status API
- **Priority:** P0
- **Why:** Gate before Obsidian.
- **Files:** `server_v6.py`, `publish_service.py`
- **Plan:** `POST /api/draft/{id}/review`; FSM draft→reviewed.
- **Acceptance:** 409 if invalid transition.
- **Dependencies:** V6-050
- **Independent:** no
- **Touches v5:** no

### V6-053 · publish_note tool
- **Priority:** P0
- **Why:** Obsidian as explicit publishing sink.
- **Files:** `orchestrator/tool_registry.py`, `publish_service.py`
- **Plan:** Copy to vault subfolder `Health/RAG-v6/`; require reviewed.
- **Acceptance:** Unreviewed publish fails with clear message.
- **Dependencies:** V6-052
- **Independent:** no
- **Touches v5:** no

### V6-054 · export_pdf
- **Priority:** P2
- **Why:** PDF for protocols without Obsidian.
- **Files:** `publish_service.py` or shared util extraction PR
- **Plan:** Prefer extract v5 pdf logic to `health_knowledge_system/utils/pdf_export.py` in **shared** optional PR; v6 imports — does not copy into v6 long-term.
- **Acceptance:** PDF from reviewed draft; Cyrillic tables OK.
- **Dependencies:** V6-050
- **Independent:** yes
- **Touches v5:** only if shared util extraction (backward compatible import in v5 optional)

### V6-055 · Review queue index
- **Priority:** P1
- **Why:** Discover pending drafts.
- **Files:** `results/review_queue/queue.json`, API `GET /api/drafts`
- **Plan:** Index draft metadata for UI/bot.
- **Acceptance:** Lists id, query snippet, status, date.
- **Dependencies:** V6-050
- **Independent:** yes
- **Touches v5:** no

---

## Orchestration

### V6-060 · tool_registry + TOOL_DEFS
- **Priority:** P0
- **Why:** Central tool definitions for v6 planner.
- **Files:** `orchestrator/tool_registry.py`
- **Plan:** Tools: get_status, list_topics, collect_articles, query_rag, improve_text, save_draft, publish_note (staged rollout).
- **Acceptance:** JSON schema valid; dispatches to services.
- **Dependencies:** V6-020, V6-030
- **Independent:** no
- **Touches v5:** no

### V6-061 · planner ReAct loop
- **Priority:** P0
- **Why:** Transitional orchestration matching v5 UX.
- **Files:** `orchestrator/planner.py`
- **Plan:** ≤8 steps; DeepSeek default; updates AgentState each tool.
- **Acceptance:** Multi-tool chain works in tests with mocked LLM.
- **Dependencies:** V6-060, V6-011, V6-013
- **Independent:** no
- **Touches v5:** no

### V6-062 · ModeRouter
- **Priority:** P1
- **Why:** Explicit ask/research/collect/canonize workflows.
- **Files:** `orchestrator/mode_router.py`, `prompts/system.py`
- **Plan:** Keyword + optional local classify; sets AgentState.mode.
- **Acceptance:** Mode detected for 4 sample Russian phrases in tests.
- **Dependencies:** V6-011
- **Independent:** yes
- **Touches v5:** no

### V6-063 · Canonize workflow guard
- **Priority:** P0
- **Why:** End-to-end safety for publishing.
- **Files:** `mode_router.py`, `validation_service.py`, `tool_registry.py`
- **Plan:** In canonize mode, publish_note requires validation_report.ok.
- **Acceptance:** Integration test blocks bad publish.
- **Dependencies:** V6-041, V6-053, V6-062
- **Independent:** no
- **Touches v5:** no

---

## Observability / Tests

### V6-070 · GET /api/health
- **Priority:** P0
- **Why:** Ops check for v6 deps.
- **Files:** `server_v6.py`, adapters
- **Plan:** Chroma count, Ollama ping, optional v3 reachable.
- **Acceptance:** 200/503 semantics documented.
- **Dependencies:** V6-020
- **Independent:** yes
- **Touches v5:** no

### V6-071 · Structured JSONL logging
- **Priority:** P1
- **Why:** Debug retrieval without Telegram noise.
- **Files:** `logging/event_log.py`, `logs/v6_events.jsonl`
- **Plan:** tool_start/complete, retrieval trace, session_id.
- **Dependencies:** V6-013
- **Independent:** yes
- **Touches v5:** no

### V6-072 · pytest foundation
- **Priority:** P0
- **Why:** v6 quality from Sprint 1.
- **Files:** `tests/conftest.py`, `tests/test_session.py`, `tests/test_health.py`
- **Plan:** ≥5 tests Sprint 1; grow to ≥20 Sprint 3.
- **Acceptance:** `pytest` green in v6 venv.
- **Dependencies:** V6-010, V6-070
- **Independent:** yes
- **Touches v5:** no

### V6-073 · golden_rag.yaml + tests
- **Priority:** P1
- **Why:** Regression detection vs v5.
- **Files:** `tests/golden_rag.yaml`, `tests/test_golden_rag.py`
- **Plan:** 5–10 health questions; min citations/keywords.
- **Dependencies:** V6-030, V6-040
- **Independent:** no
- **Touches v5:** no

### V6-074 · GET /api/metrics
- **Priority:** P2
- **Why:** Sufficiency fail rate, latency counters.
- **Files:** `server_v6.py`
- **Dependencies:** V6-071
- **Independent:** yes
- **Touches v5:** no

---

## Migration / Parity

### V6-080 · parity_check.py script
- **Priority:** P1
- **Why:** Side-by-side v5 vs v6 comparison.
- **Files:** `health_rag_v6/scripts/parity_check.py`
- **Plan:** POST same message to :8005 and :8006; diff citations, keywords, latency; write JSON report.
- **Acceptance:** Runnable manually; documents baseline drift.
- **Dependencies:** V6-013, v5 running
- **Independent:** yes
- **Touches v5:** no (read-only client to v5 API)

### V6-081 · bot_v6.py optional Telegram
- **Priority:** P2
- **Why:** Parallel user testing without switching v5 bot.
- **Files:** `health_rag_v6/bot_v6.py`
- **Plan:** Separate `TELEGRAM_BOT_TOKEN_V6` or test token; points to :8006.
- **Acceptance:** Does not alter `health_rag_v5/agent_bot.py`.
- **Dependencies:** V6-013
- **Independent:** yes
- **Touches v5:** no

### V6-082 · README + cutover guide
- **Priority:** P1
- **Why:** User knows when/how to switch.
- **Files:** `health_rag_v6/README.md`, `MIGRATION_FROM_V5.md`
- **Plan:** Parallel run instructions; parity criteria; rollback.
- **Dependencies:** V6-080
- **Independent:** yes
- **Touches v5:** no

### V6-083 · Shared util pdf_export extraction (optional)
- **Priority:** P2
- **Why:** Avoid long-term duplicate PDF code.
- **Files:** `health_knowledge_system/utils/pdf_export.py`, optional v5 import later
- **Plan:** Extract from v5 **only with user approval** in separate PR; v6 imports shared module.
- **Acceptance:** v5 behavior unchanged if v5 not switched to import yet.
- **Dependencies:** V6-054
- **Independent:** no
- **Touches v5:** **optional yes** — only if v5 later imports shared util (not required Sprint 1–3)

---

## Priority roll-up

| Group | P0 count | Sprint |
|-------|----------|--------|
| Foundation | 4 | 1 |
| Runtime | 4 | 1 |
| Adapters | 2 (+4 P1) | 1–2 |
| Retrieval | 3 | 2 |
| Validation | 2 | 2 |
| Publishing | 4 | 3 |
| Orchestration | 3 | 1–3 |
| Observability | 2 | 1–3 |
| Migration | 0 P0 | 2–3 |

---

## First PR bundle (recommended)

**Title:** `feat(v6): scaffold application layer on port 8006`

| Ticket | Item |
|--------|------|
| V6-001 | workspace |
| V6-003 | bootstrap + requirements |
| V6-004 | server skeleton |
| V6-010 | SessionStore |
| V6-011 | AgentState |
| V6-012 | session API |
| V6-020 | chroma_status_adapter |
| V6-070 | health endpoint |
| V6-072 | pytest ≥5 |

**Explicitly excluded from PR1:** retrieval refactor, Telegram, publish, shared module edits.

---

## Tickets that must NOT touch v5

All tickets except **V6-083** (optional shared PDF util with separate approval) — **Touches v5: no**.

If any implementation accidentally requires v5 change, **stop** and redesign adapter seam.
