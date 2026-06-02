# V5 Module Reuse Audit

**Date:** 2026-05-26  
**Purpose:** classify v5 modules for **reuse-first** migration to v6 — not rewrite-from-scratch  
**Rule:** runtime dependency on v5 (`:8005`, imports from `health_rag_v5/`) is **forbidden**; **copy/adapt** of v5 source into `health_rag_v6/` is **preferred**

---

## Architectural principle (fixed)

| Do | Don't |
|----|-------|
| Copy/move working v5 code into v6 tree | Reimplement working logic «clean architecture first» |
| Adapt paths, session model, env prefixes | Import `health_rag_v5.*` at runtime |
| Split monolith **after** parity, by file move | Rewrite retrieval/PDF/Telegram from spec |
| Keep shared stack imports (`collectors/`, `knowledge_base/`) | Duplicate shared stack into v6 |
| Refactor only where v5 structure blocks autonomy or v6 goals | Refactor for style alone |

---

## Classification legend

| Group | Meaning |
|-------|---------|
| **G1** | Move/copy to v6 **almost as-is** |
| **G2** | Move/copy with **small adaptation** (paths, session, env, thin wrapper) |
| **G3** | **Cannot** move as-is — structural refactor required (but reuse **logic**, not rewrite behavior) |
| **G4** | **Do not move** (ops, docs, superseded by v6, or shared stack) |

---

## Already in v6 (reconcile, don’t duplicate blindly)

| v6 module | v5 equivalent | Action |
|-----------|---------------|--------|
| `adapters/status_adapter.py` | `agent_tools.get_status` + catalog helpers | **Keep v6** — already cleaner (uses `vector_store`); drop duplicate copy from v5 |
| `adapters/topics_adapter.py` | `agent_tools.list_topics` + catalog helpers | **Keep v6** |
| `orchestration/session_store.py` | `server_v5._history` global | **Keep v6** — supersedes v5 |
| `orchestrator/tool_registry.py` | partial `agent.call_tool` | **Extend** with copied tool bodies |
| `services/chat_service.py` | — | **Replace 501** with planner hook (G3 wiring only) |
| `bootstrap.py` | inline `sys.path` in v5 | **Keep v6** |

---

## 1. Retrieval

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `agent_tools.query_rag()` | embed → Chroma query → DeepSeek answer | ✅ core | ✅ | **G2** | **Copy** to `v6/services/rag_service.py` or `adapters/rag_adapter.py`; change `BASE_DIR`/env; optional later swap `_get_collection` → `vector_store` | Proven in production E2E; ~70 lines core logic |
| `agent_tools._embed()` | Ollama embedding | ✅ via query_rag | ✅ | **G2** | Copy with rag module; same API | Working |
| `agent_tools._get_collection()` | raw chromadb client | ✅ via query_rag/status | ✅ short-term | **G2** | Copy first for parity; **later** G3 swap to `status_adapter`/`vector_store` path | Fastest parity; refactor optional post-cutover |
| `agent_tools.PROMPT_RAG` usage | RAG system prompt | ✅ | ✅ | **G1** | Copy `prompts.PROMPT_RAG` | Text-only |
| `../query_rag.py` (shared) | multi-section RAG pipeline | ❌ not in v5 agent | 🟡 future | **G4** | Do not block parity; optional adapter **after** v5-path parity | v5 agent doesn't use it today |
| `../knowledge_base/hippo_retriever.py` | HippoRAG | ❌ v5 agent | 🟡 later | **G4** | Import when needed; not parity blocker | Not in user flow |

---

## 2. Query / chat

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `server_v5.py` `POST /api/chat` | sync agent turn | ✅ | ✅ | **G3** | Copy SSE+sync handlers; **wire** `SessionStore` not `_history` | Logic reusable; global state must go |
| `server_v5.py` `_chat_stream_events` | SSE status/tool/answer | ✅ Telegram+HTTP | ✅ | **G3** | Copy to `server_v6.py`; session-scoped history | Same event shape as bot expects |
| `server_v5.py` `_history` global | single session | ✅ v5 limitation | ❌ replace | **G3** | **Do not copy** — use v6 `SessionStore` | v6 already better |
| `agent.py` `run_agent_turn` | ReAct loop (8 steps) | ✅ | ✅ | **G2** | Copy to `orchestrator/planner.py`; pass `SessionRecord.messages` | Core orchestration |
| `agent.py` `deepseek_call` | LLM planner API | ✅ | ✅ | **G2** | Copy to `adapters/llm_adapter.py` or `orchestrator/planner.py` | Working |
| `agent.py` `call_tool` | dispatch + history fallbacks | ✅ | ✅ | **G2** | Copy; register bodies via `tool_registry` | Fallback logic for save/improve tested |
| `agent.py` `TOOL_DEFS` | OpenAI-style schemas | ✅ | ✅ | **G1** | Copy to `orchestrator/tool_defs.py` | JSON schemas |
| `agent.py` `_last_document_from_history` | save/improve fallback | ✅ | ✅ | **G1** | Copy with planner | Prevents empty save loops |
| `services/chat_service.py` (v6) | 501 contract | ✅ interim | — | **G3** | Keep contract tests; **delegate** to planner when copied | PR2 investment preserved |

---

## 3. Collect / ingestion

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `agent_tools.collect_articles()` | entry: API or local | ✅ | ✅ | **G2** | Copy to `services/collect_service.py` | Orchestrates both paths |
| `agent_tools._collect_via_api` | v3 `:8003` collect SSE | 🟡 if RAG_SERVER up | 🟡 optional | **G2** | Copy; env `RAG_SERVER_URL` | Fallback when local slow |
| `agent_tools._collect_local` | PubMed/Wiki/CORE + IngestionAgent | ✅ validated E2E | ✅ | **G2** | Copy; replace `sys.path` hack with v6 `bootstrap` | +4 chunks smoke OK |
| `agent_tools._read_sse_stream` | generic SSE reader | ✅ collect API | ✅ | **G1** | Copy to `adapters/sse_reader.py` | Utility |
| `../collectors/*` | source fetchers | ✅ via local collect | ✅ | **G4** | **Import** via bootstrap — do not copy | Shared stack |
| `../agents/ingestion_agent.py` | chunk + Chroma ingest | ✅ | ✅ | **G4** | **Import** — do not copy | Shared stack |

---

## 4. Save / export PDF

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `agent_tools.save_result()` | md/txt/pdf + Obsidian | ✅ | ✅ | **G2** | Copy to `services/export_service.py`; `OUTPUT_DIR` → `health_rag_v6/results/` | Working paths in E2E |
| `agent_tools._write_pdf()` | Markdown→PDF fpdf2 | ✅ | ✅ | **G1** | Copy **verbatim** (+ helpers) to `services/pdf_export.py` | Cyrillic + tables tested |
| `agent_tools._parse_markdown_blocks` etc. | PDF layout helpers | ✅ | ✅ | **G1** | Copy with `_write_pdf` | ~180 lines stable |
| `agent_tools._find_unicode_font` | font discovery | ✅ | ✅ | **G1** | Copy; optional `v6/fonts/` | macOS paths work |
| Obsidian frontmatter block in save | vault write | ✅ some users | 🟡 | **G2** | Copy; env `OBSIDIAN_V6_*` or same vault subfolder | Isolate experimental publishes |
| Empty-text guard (agent layer) | validation | ✅ | ✅ | **G1** | Copy `call_tool` guard | v5 tool layer bug: empty PDF — add guard on copy |

---

## 5. Telegram workflow

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `agent_bot.py` (whole) | Telegram UI → v5 SSE | ✅ primary UX | ✅ | **G2** | Copy → `bot_v6.py`; `V5_SERVER_URL` → `V6_SERVER_URL` (`:8006`) | ~330 lines proven |
| `agent_bot._iter_chat_events` | POST SSE to server | ✅ | ✅ | **G2** | Copy with URL change | |
| `agent_bot._handle_sse_event` | map events → messages | ✅ | ✅ | **G1** | Copy almost as-is | |
| `agent_bot._split_message` / `_send_safe` | 4k split + Markdown fallback | ✅ | ✅ | **G1** | Copy | |
| `agent_bot` keyboard / status / topics | UI shortcuts | ✅ | ✅ | **G1** | Copy; point status to v6 `/api/status` | |
| `agent_bot` session mapping | none (uses global v5 history) | ✅ | 🟡 v6 better | **G2** | Add `chat_id → session_id` map on copy | v6 isolation win |
| PDF `send_document` | — | ❌ not implemented | 🟡 optional | **G4** | New enhancement post-parity | Not in v5 today |

---

## 6. Session / history

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `server_v5 GET/POST /api/history*` | global history | ✅ v5 | ✅ behavior | **G3** | **Do not copy pattern** — v6 session API already exists | v6 supersedes |
| `orchestration/session_store.py` (v6) | per-session messages | ✅ v6 | ✅ | **G4** | **Keep** — target model | Already done PR1 |
| `orchestration/state.py` (v6) | AgentState | 🟡 future | 🟡 | **G4** | **Keep** — extend when planner copied | |
| Bot clear history | POST v5 clear | ✅ | ✅ | **G2** | Map to `POST /api/session/{id}/clear` in bot_v6 | |

---

## 7. Agent / tool orchestration

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `agent.py` (full) | CLI + shared planner | ✅ CLI | 🟡 optional | **G2** | Copy `run_agent_turn` to planner; CLI optional `cli.py` later | |
| `prompts.py` `SYSTEM_PROMPT` | planner system | ✅ | ✅ | **G1** | Copy → `v6/prompts/system.py` | |
| `prompts.py` `PROMPT_EDITOR` | improve_text | ✅ | ✅ | **G1** | Copy → `v6/prompts/editor.py` | |
| `agent_tools.improve_text()` | DeepSeek edit | ✅ | ✅ | **G2** | Copy → `services/editor_service.py` | Working |
| `orchestrator/tool_registry.py` (v6) | 2 tools | partial | ✅ extend | **G2** | Register **copied** handlers — don't rewrite tool bodies | |
| `models/tool_result.py` (v6) | structured results | partial | ✅ | **G4** | Keep | |

---

## 8. Startup / config / bootstrap

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `start_bot.sh` | server+bot lifecycle | ✅ | ✅ | **G2** | Copy pattern → `start_v6_bot.sh`; ports 8006; `bot_v6.py` | |
| `start_v6.sh` (v6) | server only | ✅ | ✅ | **G4** | **Keep** | Already exists |
| `.env.example` / env vars | config | ✅ | ✅ | **G2** | Merge v5 vars into v6 `.env.example` | DEEPSEEK, TELEGRAM, OUTPUT_DIR |
| `bootstrap.py` (v6) | sys.path | ✅ | ✅ | **G4** | **Keep** | |
| inline env in `agent_tools.py` | constants | ✅ | ✅ | **G2** | Centralize → `v6/core/config.py` on copy | One place for paths |
| `restore_chroma_from_v3.py` | one-off restore | ❌ ops | ❌ | **G4** | Do not move | Maintenance script |

---

## 9. Status / topics (special case)

| Module (v5 path) | Role | User flow? | Parity needed? | Group | Recommendation | Why |
|------------------|------|------------|----------------|-------|----------------|-----|
| `agent_tools.get_status` | Chroma scan | ✅ | ✅ | **G4** | **Do not copy** — v6 `status_adapter` + registry already done | Avoid duplicate slow scan impl |
| `agent_tools.list_topics` | catalog list | ✅ | ✅ | **G4** | **Do not copy** — v6 `topics_adapter` done | |
| Catalog helpers in v5 | `_load_topics_catalog` | ✅ | ✅ | **G4** | Already mirrored in v6 adapters | |

---

## Summary by group

| Group | Count (modules) | Parity-critical |
|-------|-----------------|-----------------|
| **G1** copy as-is | ~12 | prompts, PDF stack, SSE helpers, bot UI helpers, tool_defs fragments |
| **G2** copy + adapt | ~18 | query_rag, collect, save, planner, server SSE, bot_v6, improve_text |
| **G3** refactor wiring | ~4 | global history → SessionStore; chat_service→planner; monolith file split |
| **G4** don't move | ~10 | shared stack, v6-done adapters, ops scripts, future hippo/query_rag.py |

---

## Anti-patterns to avoid

1. **Rewriting `query_rag`** as new RetrievalService before copying v5 function — delays parity  
2. **Importing `health_rag_v5.agent_tools`** from v6 — forbidden runtime dep  
3. **Duplicating `get_status`** from v5 when v6 adapter exists  
4. **Blocking parity** on Sprint 3 publish FSM — v5 uses `save_result`, not draft/review  
5. **Assuming Telegram sends PDF files** — v5 doesn't; parity = text + path first  

---

## v5 monolith split map (file move, not logic rewrite)

When copying `agent_tools.py` (~740 lines), **split by move**:

```
v6/services/rag_service.py       ← query_rag, _embed, _get_collection
v6/services/collect_service.py   ← collect_articles, _collect_*
v6/services/editor_service.py    ← improve_text
v6/services/export_service.py    ← save_result (md/txt/obsidian)
v6/services/pdf_export.py        ← _write_pdf + markdown/table helpers
v6/adapters/sse_reader.py        ← _read_sse_stream
```

Behavior stays identical; imports/env updated.

---

*Audit only — no code changes. Aligns with `V6_READINESS_AUDIT.md` (v6 NOT READY) and reuse-first policy.*
