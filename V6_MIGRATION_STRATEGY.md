# V6 Migration Strategy — Parallel Application Layer

**Date:** 2026-05-26  
**Status:** Planning only — `health_rag_v5` remains production-stable, untouched  
**Reference audit:** `health_rag_v5/REVIEW_PACKAGE.md`

---

## Why parallel v6 instead of refactoring v5

| Approach | Problem |
|----------|---------|
| **In-place v5 refactor** | Breaks daily Telegram/API workflow during multi-sprint migration; no rollback except git revert |
| **Big-bang rewrite** | Loses working collect → RAG → save path; high regression risk on ~74k chunks |
| **Full repo fork** | Duplicates `knowledge_base/`, `collectors/`, `data/` — two diverging codebases |

**Chosen strategy:** `health_rag_v6/` as a **new application/orchestration workspace** that imports shared infrastructure via stable seams. v5 keeps running on port **8005** until v6 reaches parity and user opts in.

This matches **branch by abstraction**: introduce interfaces in v6, implement with adapters to existing modules, swap internals later without touching v5.

---

## What stays in v5 (frozen)

Treat `health_rag_v5/` as **stable production surface**:

| Component | Role | Change policy |
|-----------|------|---------------|
| `server_v5.py` | FastAPI :8005 | Bugfixes only; no architecture changes |
| `agent.py` / `agent_tools.py` | ReAct + tools | Bugfixes only |
| `agent_bot.py` | Telegram → v5 | Stays on v5 until explicit cutover |
| `prompts.py` | v5 behavior contract | Frozen |
| `start_bot.sh` | Launch v5 | Unchanged default |

**User rule:** daily use continues via `bash health_rag_v5/start_bot.sh`.

---

## What moves or is rethought in v6

Only the **application/orchestration layer** — not the knowledge stack:

| Concern | v5 today | v6 target |
|---------|----------|-----------|
| Session | Global `_history` | `SessionStore` + `session_id` |
| State | Chat messages only | `AgentState` + messages |
| Retrieval call | Inline chromadb in `agent_tools` | `RetrievalService` → shared modules |
| Validation | Prompt-only | Deterministic gates + citation checks |
| Publish | Immediate Obsidian on save | draft → reviewed → canonical |
| Orchestration | Implicit ReAct | Modes + explicit worker steps (transitional ReAct) |
| Port / process | 8005 | **8006** (v6), side-by-side |

v6 **may copy patterns** from v5 (SSE shape, tool names) but **must not symlink or overwrite v5 files**.

---

## What stays shared (single source of truth)

```
health_knowledge_system/
├── data/                    # ChromaDB, topics, failures — ONE corpus
├── knowledge_base/          # vector_store, hippo_retriever, chunker, …
├── collectors/              # All source collectors
├── agents/ingestion_agent.py
├── core/llm_router.py, config.py
├── query_rag.py             # Multi-section RAG pipeline
└── api/server.py            # Full collect/query :8003 (optional backend)
```

**Contract:** v5 and v6 both read/write the **same** `RAG_DATA_DIR/chroma_db/`. No v6-specific Chroma collection unless explicitly versioned later (not planned).

---

## Abstraction seams (v6 → shared)

```mermaid
flowchart LR
  subgraph v6["health_rag_v6 (new)"]
    APP[server_v6 / bot_v6]
    ORCH[orchestration/*]
    SVC[services/*]
    ADP[adapters/*]
  end
  subgraph shared["shared stack"]
    VS[knowledge_base.vector_store]
    QR[query_rag]
    IA[agents.ingestion_agent]
    LR[core.llm_router]
    AP[api.server collect/query]
    COL[collectors.*]
  end
  APP --> ORCH --> SVC --> ADP
  ADP --> VS & QR & IA & LR & AP & COL
```

| Seam | v6 interface | Shared implementation |
|------|--------------|------------------------|
| **Vector search** | `adapters/vector_store_adapter.py` | `get_vector_store().search()` |
| **Full RAG report** | `adapters/query_rag_adapter.py` | `query_rag.run()` |
| **Hippo / graph** | `adapters/hippo_adapter.py` | `hippo_retriever`, optional `GraphRetriever` via v3 API |
| **Collect** | `adapters/collect_adapter.py` | v3 `POST /api/collect` OR local collectors + `IngestionAgent` |
| **LLM** | `adapters/llm_adapter.py` | `LLMRouter` + optional DeepSeek for planner |
| **Embed** | `adapters/embedder_adapter.py` | `knowledge_base.embedder` |
| **Status** | `adapters/chroma_adapter.py` | `vector_store` count + topic catalog reader |

**Rule:** v6 services depend on **adapters**, not raw `chromadb` or duplicated HTTP logic.

---

## Avoiding code duplication

| Anti-pattern | v6 approach |
|--------------|-------------|
| Copy `agent_tools.py` wholesale | Extract **behaviors** into v6 `services/`; one-time read v5 for API parity |
| Copy `query_rag.py` | `QueryRagAdapter.run(question, mode, topic)` |
| Copy collectors | `CollectAdapter` delegates to shared collectors or `:8003` |
| Copy prompts | New `v6/prompts/` — evolve independently; optional parity tests vs v5 outputs |
| Copy PDF export | Import or thin-wrap v5 `_write_pdf` only if license/ coupling OK — prefer shared util in Sprint 3 |

**Shared utilities extraction (later, optional):** if v5 and v6 both need PDF, move `_write_pdf` to `health_knowledge_system/utils/pdf_export.py` in a **separate small PR** with v5 importing it — not in Sprint 1.

---

## Coexistence v5 / v6

| Dimension | v5 | v6 |
|-----------|----|----|
| Directory | `health_rag_v5/` | `health_rag_v6/` |
| HTTP port | `8005` (`V5_PORT`) | `8006` (`V6_PORT`) |
| Telegram | `agent_bot.py` → v5 | `agent_bot_v6.py` → v6 (opt-in, separate token or command) |
| Env file | `health_rag_v5/.env` | `health_rag_v6/.env` (copy template, different port) |
| Process | `start_bot.sh` | `start_v6.sh` |
| Data | `RAG_DATA_DIR` | **Same** `RAG_DATA_DIR` |

```mermaid
flowchart TB
  U[User]
  U --> TG5[Telegram bot v5]
  U --> TG6[Telegram bot v6 optional]
  TG5 --> S5[server_v5 :8005]
  TG6 --> S6[server_v6 :8006]
  S5 --> DATA[(shared data/chroma_db)]
  S6 --> DATA
  S5 --> SHARED[shared knowledge_base + collectors]
  S6 --> SHARED
```

**No shared in-process state** between v5 and v6 servers.

---

## Rollout strategy

| Phase | Action |
|-------|--------|
| **R0** | Planning docs only (this package) |
| **R1** | v6 scaffold: health, session, stub tools — port 8006 |
| **R2** | Retrieval + validation parity tests vs v5 |
| **R3** | Publish workflow; manual review |
| **R4** | Parallel run 2–4 weeks: same queries to v5 and v6 |
| **R5** | User cutover: switch Telegram to v6; v5 kept for rollback |
| **R6** | v5 maintenance mode (critical fixes only) |

**Cutover gate:** see parity criteria below — not calendar-driven.

---

## Rollback strategy

| Trigger | Action |
|---------|--------|
| v6 regression | Stop `start_v6.sh`; continue v5 — **zero data migration** |
| Bad publish to Obsidian | v6 uses separate vault subfolder `Health/RAG-v6/` until trusted |
| Retrieval quality drop | Env `V6_RETRIEVAL=legacy_vector` inside v6 adapter |
| Shared adapter bug affecting v5 | Fix in shared module with v5 smoke test — v6 did not fork shared code |

Rollback **never** requires reverting ChromaDB schema.

---

## Parity strategy (v5 vs v6)

**Tool:** `health_rag_v6/scripts/parity_check.py` (Sprint 2 deliverable)

| Check | Method |
|-------|--------|
| Same question | POST v5 `/api/chat` vs v6 `/api/chat` with fixed prompts |
| Retrieval overlap | Compare chunk IDs from v6 trace vs v5 implicit order (log v5 temporarily or use vector-only mode) |
| Citation count | Min `[N]` references in both |
| Latency | Record p50; v6 may be slower in `research` mode — document |
| Collect | Same topic key → compare chunk delta in Chroma (dedup aware) |

**Golden set:** reuse questions from audit / `results/*.md` topics (vestibular migraine, mitochondria).

**Report format:** `parity_reports/YYYY-MM-DD.json` with diff summary, not blocking CI initially.

---

## Readiness criteria for partial v6 transition

v6 is ready for **optional daily use** when:

- [ ] All P0 backlog items for Sprint 1–2 complete
- [ ] Session isolation verified (tests)
- [ ] `query` parity: ≥80% golden questions pass citation + keyword checks vs v5
- [ ] Sufficiency gate blocks empty retrieval (no false confident answers in golden set)
- [ ] Save does not auto-publish to Obsidian without explicit publish
- [ ] v5 still runs unchanged on 8005
- [ ] User documentation: `health_rag_v6/README.md` with cutover steps
- [ ] Rollback tested: stop v6, v5 Telegram works

Full cutover (Telegram default → v6) requires additionally:

- [ ] Sprint 3 publish workflow validated on 3+ real protocols
- [ ] 2 weeks parallel use without P0 incidents

---

## Do not copy unless necessary

**Never fork into v6 without written justification in backlog ticket:**

| Path | Verdict |
|------|---------|
| `knowledge_base/*` | **Do not copy** — adapter only |
| `collectors/*` | **Do not copy** |
| `agents/ingestion_agent.py` | **Do not copy** |
| `data/chroma_db/` | **Do not copy** — shared read/write |
| `query_rag.py` | **Do not copy** — adapter |
| `api/server.py` | **Do not copy** — HTTP adapter for collect/query |
| `core/llm_router.py`, `config.py` | **Do not copy** — import |
| `health_rag_v5/agent_tools.py` | **Do not bulk copy** — reimplement via services + adapters; reference for parity |
| `health_rag_v5/agent.py` | **Do not copy** — new orchestrator; same tool *names* for UX continuity optional |
| `health_rag_v5/prompts.py` | **Do not copy verbatim** — v6 prompts evolve; may start from trimmed template |
| `health_rag_v5/_write_pdf` | **Defer** — extract to shared util if needed, don't duplicate |
| `dashboard_v2.html`, v3 telegram | **Unrelated** — out of v6 scope |

**May copy minimally (Sprint 1 shell only):**

- `.env.example` structure (ports differ)
- `requirements.txt` subset (add pytest)
- SSE header patterns from `server_v5.py` (behavior, not file)
- `start_bot.sh` **pattern** → `start_v6.sh` (new file, points to v6)

---

## Migration reversibility checklist

- [ ] v6 in separate directory and port
- [ ] No edits to v5 source during v6 Sprint 1–3 (enforced by review)
- [ ] Shared changes are backward-compatible for v5
- [ ] Obsidian v6 uses distinct category path until canonical trust
- [ ] Feature flags inside v6 only (`V6_*` env vars)
- [ ] Parity scripts read-only on corpus

---

## Relationship to v5 planning docs

Earlier docs in `health_rag_v5/` (`ARCHITECTURE_GAP_ANALYSIS.md`, `TARGET_ARCHITECTURE.md`, …) informed gap analysis. **v6 supersedes implementation target for v5** — those v5 roadmap items are **cancelled for v5**; equivalent work lives in `V6_BACKLOG.md`.
