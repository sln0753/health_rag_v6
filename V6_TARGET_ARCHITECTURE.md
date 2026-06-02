# V6 Target Architecture — Personal Research OS Application Layer

**Scope:** `health_rag_v6/` only — shared stack unchanged  
**Principle:** v6 orchestrates; shared stack executes

---

## High-level architecture

```mermaid
flowchart TB
  subgraph clients["Clients"]
    CLI[cli.py]
    HTTP[server_v6 :8006]
    TG[bot_v6 optional]
  end

  subgraph v6app["health_rag_v6 — Application Layer"]
    direction TB
    API[server_v6.py]
    ORCH[orchestrator/]
    STATE[session + AgentState]
    MODES[mode_router]
    TOOLS[tool_registry]
    subgraph services["services/"]
      COLSVC[CollectService]
      RETSVC[RetrievalService]
      VALSVC[ValidationService]
      PUBSVC[PublishService]
    end
    subgraph adapters["adapters/ — seams to shared"]
      VA[vector_store_adapter]
      QA[query_rag_adapter]
      CA[collect_adapter]
      LA[llm_adapter]
      EA[embedder_adapter]
    end
  end

  subgraph shared["Shared Infrastructure — import only"]
    KB[knowledge_base/*]
    QR[query_rag.py]
    AP[api/server.py :8003]
    AG[agents/ingestion_agent]
    CO[collectors/*]
    CR[core/llm_router]
  end

  subgraph storage["Shared Storage"]
    CH[(chroma_db)]
    TOP[custom_topics.json]
    RES[results/ v6 subdir]
    RQ[review_queue/]
    OBS[Obsidian vault]
  end

  clients --> API --> ORCH
  ORCH --> STATE & MODES & TOOLS
  TOOLS --> services
  services --> adapters
  adapters --> shared
  AG & KB --> CH
  PUBSVC --> RES & RQ & OBS
  COLSVC --> TOP
```

---

## Request lifecycle

```mermaid
sequenceDiagram
  participant U as User
  participant S as server_v6
  participant SS as SessionStore
  participant MR as ModeRouter
  participant O as Orchestrator
  participant T as ToolRegistry
  participant RS as RetrievalService
  participant VA as vector_store_adapter
  participant VAL as ValidationService

  U->>S: POST /api/chat (session_id, message)
  S->>SS: load session + AgentState
  S->>MR: detect mode (ask/research/collect/canonize)
  MR->>SS: update AgentState.mode
  S->>O: run_turn(history, state)
  loop max 8 steps
    O->>O: planner LLM (tools)
    alt tool query_rag
      O->>T: execute query_rag
      T->>RS: answer(question, mode, topics)
      RS->>VA: search + build context
      RS->>VAL: sufficiency_gate
      alt insufficient
        VAL-->>U: refusal + suggest collect
      else sufficient
        RS->>RS: generate via llm_adapter
        RS-->>SS: last_provenance, last_answer
      end
    end
  end
  O-->>S: final answer + state
  S->>SS: persist
  S-->>U: SSE / JSON response
```

---

## Publish / review flow

```mermaid
stateDiagram-v2
  [*] --> ChatAnswer: query_rag + optional improve
  ChatAnswer --> Draft: save_draft tool
  Draft --> Draft: edit / re-validate fail
  Draft --> Reviewed: mark_reviewed (user/API)
  Reviewed --> Canonical: publish_note → Obsidian
  Reviewed --> Draft: reject revision
  Canonical --> [*]

  note right of Draft
    results/v6/drafts/
    + .provenance.json
  end note
  note right of Canonical
    Obsidian Health/RAG-v6/
    never auto from chat
  end note
```

---

## v6 module layout (target)

```
health_rag_v6/
├── server_v6.py              # FastAPI :8006
├── cli.py                    # Optional CLI
├── bot_v6.py                 # Optional Telegram (later)
├── start_v6.sh
├── .env.example
├── requirements.txt
├── prompts/
│   ├── system.py             # Planner system prompt (no PHI)
│   ├── rag.py
│   └── editor.py
├── orchestrator/
│   ├── planner.py            # ReAct loop (transitional)
│   ├── mode_router.py      # ask | research | collect | canonize
│   └── tool_registry.py
├── orchestration/
│   ├── state.py              # AgentState
│   └── session_store.py
├── services/
│   ├── collect_service.py
│   ├── retrieval_service.py
│   ├── validation_service.py
│   └── publish_service.py
├── adapters/
│   ├── vector_store_adapter.py
│   ├── query_rag_adapter.py
│   ├── hippo_adapter.py
│   ├── collect_adapter.py
│   ├── llm_adapter.py
│   └── chroma_status_adapter.py
├── models/
│   ├── tool_result.py
│   ├── provenance.py
│   └── retrieval_trace.py
├── results/                  # v6-local outputs (drafts, not v5 results/)
├── tests/
└── scripts/
    └── parity_check.py
```

---

## Session model

| Entity | Fields | Storage |
|--------|--------|---------|
| `SessionRecord` | `session_id`, `created_at`, `client`, `messages[]`, `agent_state` | In-memory Sprint 1; SQLite optional P2 |
| `AgentState` | `mode`, `step_count`, `last_answer`, `last_provenance`, `last_retrieval_trace`, `draft_id`, `validation_report` | Inside session |

**API:**

- `POST /api/session` → `{session_id}`
- All chat endpoints require or default `session_id`
- Telegram: `chat_id` → stable `session_id` mapping in bot process

---

## Explicit AgentState

Replaces v5 implicit `_last_document_from_history()`:

```python
# Conceptual — see orchestration/state.py at implementation
@dataclass
class AgentState:
    mode: Literal["ask", "research", "collect", "canonize"] = "ask"
    step_count: int = 0
    last_answer: str | None = None
    last_provenance: ProvenanceRecord | None = None
    last_retrieval: RetrievalTrace | None = None
    draft_id: str | None = None
    validation: ValidationReport | None = None
```

Every mutating tool updates state through `SessionStore.update_state()` — single code path.

---

## Retrieval abstraction

**RetrievalService** — v6-specific orchestration; **no duplicate vector logic**.

| Mode | Adapter chain | Use case |
|------|---------------|----------|
| `vector` | `vector_store_adapter.search()` → context → `llm_adapter` | Fast `ask` |
| `hippo` | `hippo_adapter.retrieve()` fallback vector | Topic graph queries |
| `research` | `query_rag_adapter.run()` | Long structured reports |
| `hybrid` | vector + hippo merge + lite rerank | Sprint 2 end |

**Rerank (Sprint 2):** service-layer score fusion — metadata boost (pubmed/core > wiki), optional cross-encoder P2.

---

## Validation pipeline

| Stage | When | Type |
|-------|------|------|
| Sufficiency gate | After retrieve, before generate | Deterministic |
| Generation | RetrievalService | LLM with grounded prompt |
| Citation parse | After generate | Deterministic |
| Editor guard | After `improve_text` | Deterministic diff on `[N]` |
| Publish gate | Before `publish_note` | Status + validation report |

**Fail-safe:** insufficient context → structured refusal, suggest `collect` with topic keys — never silent confident medical advice.

---

## Publish / review workflow

| Action | Tool/API | Side effects |
|--------|----------|--------------|
| Save locally | `save_draft` | `health_rag_v6/results/drafts/{id}.md` + provenance JSON |
| Mark reviewed | `POST /api/draft/{id}/review` | status → reviewed |
| Publish Obsidian | `publish_note` | Copy to `{OBSIDIAN_CATEGORY-v6}/` only if reviewed |
| PDF | `export_pdf` | Local only, from draft/reviewed |

**v5 `results/` untouched.** v6 writes under `health_rag_v6/results/`.

---

## Provenance model

```yaml
# ProvenanceRecord — stored as JSON sidecar + markdown section
query: "..."
session_id: "..."
retrieved_at: ISO8601
search_mode: vector | hippo | research
model: "..."
sources:
  - ref: "[1]"
    chunk_id: "..."
    doc_id: "..."
    source: pubmed
    title: "..."
    url: "..."
    pmid: "..."
    score: 0.78
    topic: "..."
validation:
  sufficient: true
  citations_valid: true
```

Built by `RetrievalService` from adapter raw hits — not reconstructed from LLM text.

---

## Model routing strategy

| Task | Default | Override |
|------|---------|----------|
| Embeddings | Local bge-m3 via `embedder_adapter` | — |
| Planner (tool choice) | DeepSeek cloud | `V6_PLANNER=local` → Qwen9b (Sprint 3) |
| RAG answer (`ask`) | Local Qwen9b via `llm_adapter` | `V6_RAG_MODEL=cloud` |
| Research report | `query_rag` default model | per-request |
| Validation heuristics | Local Qwen4b SIMPLE | — |
| Health profile | Local file `data/user_context.md` | Never full text to cloud planner |

---

## Mode routing

| Mode | Trigger hints | Preferred tool chain |
|------|---------------|----------------------|
| `ask` | «что известно», «ответь по базе» | `query_rag` (vector) |
| `research` | «протокол», «обзор», «таблица» | `query_rag(research)` → `improve_text` → `save_draft` |
| `collect` | «собери», «добавь статьи» | `list_topics`? → `collect_articles` |
| `canonize` | «опубликуй», «в Obsidian» | validate → `publish_note(draft_id)` |

`ModeRouter` sets `AgentState.mode` — planner still uses tools but system prompt biases workflow.

---

## Adapter vs direct import vs thin facade

| Module | Pattern | Rationale |
|--------|---------|-----------|
| `knowledge_base.vector_store` | **Adapter** | v6 may add trace wrapping, test mocks |
| `knowledge_base.embedder` | **Adapter** | Single embed entry, timeout policy |
| `query_rag.run` | **Adapter** | Map v6 params → v3 function signature |
| `hippo_retriever` | **Adapter** | Fallback logic v6-specific |
| `api/server.py` collect | **Adapter (HTTP)** | Avoid importing 2800-line server |
| `collectors.*` | **Direct import** via `CollectService` | Same process, already stable |
| `agents.ingestion_agent` | **Direct import** | Used by local collect adapter |
| `core.llm_router` | **Thin facade** `llm_adapter` | Uniform complete() for v6 services |
| `core.config` | **Direct import** | Paths, thresholds |
| v5 `agent_tools` | **Do not import** | Reference only for parity |

---

## How v6 uses shared infrastructure (examples)

**Collect:**

```text
CollectService.collect(topics, sources, ...)
  → CollectAdapter.try_v3_api()  # POST :8003/api/collect + SSE
  → else CollectAdapter.local()  # shared collectors + IngestionAgent
```

**Retrieve (ask):**

```text
RetrievalService.answer(...)
  → VectorStoreAdapter.search(question, topics, n)
  → ValidationService.check_sufficiency(trace)
  → LlmAdapter.complete(PROMPT_RAG, context)  # local default
  → build ProvenanceRecord
```

**Research:**

```text
RetrievalService.answer(..., mode=research)
  → QueryRagAdapter.run(question, topic, save=False)
  → map returned sources → ProvenanceRecord
```

---

## Observability (v6)

- JSONL: `health_rag_v6/logs/v6_events.jsonl`
- `GET /api/health` — Chroma + Ollama + optional v3
- `GET /api/metrics` — Sprint 3
- Retrieval trace attached to `AgentState` for parity script

---

## Non-goals for v6 architecture

- Replacing `api/server.py` dashboard server
- New Chroma collection or re-embedding corpus
- Multi-user auth / RBAC
- LangGraph mandatory in Sprint 1
- Modifying v5 runtime
