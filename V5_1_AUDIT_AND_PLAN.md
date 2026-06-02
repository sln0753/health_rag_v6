# Health RAG v5.1 — финальный аудит и план работ

**Статус:** черновик утверждения, ожидает финального approve перед стартом PR-A
**База:** `health_rag_v6/` (модульный каркас уже наполовину готов; PR #1 scaffold открыт)
**Семантика:** `application_version: "5.1.0"` — модульный релиз в семействе v6-структуры

---

## Часть 1. Аудит существующих версий

### v3 / v4 — `health_rag_v3/`, `health_rag_v4/`

| Критерий | Статус | Факты |
|---|---|---|
| Модульность | 0/10 | Папки `agents/ api/ collectors/ core/ knowledge_base/ tests/ pipeline_v2/` существуют пустыми. Внутри только `.DS_Store`. Реальный код этих версий давно вынесен на уровень `health_knowledge_system/{collectors,agents,api,knowledge_base,core,query_rag.py}` |
| Документация | 0/10 | Нет README, нет docstring (нечему быть) |
| Тесты | 0/10 | `tests/` пусты; в v4 есть только `.pytest_cache/` от прошлых запусков |
| Данные | актив | `data/chroma_db/` — реальный корпус (но его использует сейчас v5 через `RAG_DATA_DIR`) |
| **Вердикт** | удалить из кодовой части | `.env` + `data/` нужны как исторические; саму папку — в `archive/` |

### v5 — `health_rag_v5/` (frozen production)

| Критерий | Статус | Факты |
|---|---|---|
| Модульность | 2/10 | 5 плоских файлов: `agent.py`, `agent_tools.py` (~1300 LOC, мегафайл), `agent_bot.py`, `server_v5.py`, `prompts.py`. SRP нарушен: `agent_tools.py` совмещает embed/Chroma/collect/RAG/edit/PDF/Obsidian |
| Документация | 7/10 архитектура / 2/10 код | Богатые MD: `ARCHITECTURE_GAP_ANALYSIS.md`, `TARGET_ARCHITECTURE.md`, `REVIEW_PACKAGE.md`, `FILE_SUMMARY.md`, `TREE.txt`, `IMPLEMENTATION_ROADMAP.md`, `BACKLOG.md`. Но docstring и type-hints внутри файлов — фрагментарны |
| Тесты | 0/10 | Нет ни одного pytest-теста. Только manual QA логи |
| **Вердикт** | заморожен | Ветка `health-rag-v5-stable`. Никаких изменений в Sprint v5.1, кроме критических багфиксов |

### v5_1 — `health_rag_v5_1/` (текущий плоский test lane)

| Критерий | Статус | Факты |
|---|---|---|
| Модульность | 2/10 | Клон v5 + недавние правки (autonomous collect, кэширование `_TOPICS_CACHE`/`_RAG_PING_CACHE`, `collect_topic_autonomous`, `collect_youtube`, `ingest_pdf`, `ingest_transcriptions`). Те же 5 плоских файлов |
| Документация | 1/10 | Только `README_V5_1.md` (про порт 8051 и токен), `_backup_before_sync/` |
| Тесты | 0/10 | Нет |
| Активный артефакт | Telegram-бот | `@health_m1_ecg_bot` (display "health_rag_bot") на `:8051`. Это **рабочий канал пользователя** |
| **Вердикт** | в архив (кроме бота) | Код мерджится в `health_rag_v6/` через PR-B..F, бот перенаправляется на `:8006` в PR-F |

### v6 — `health_rag_v6/` (модульный каркас, PR2 застрял)

| Критерий | Статус | Факты |
|---|---|---|
| Модульность | 8/10 | Чистый layered подход: `orchestrator/`, `adapters/`, `services/`, `orchestration/`, `models/`. `ToolResult.failure()` с типизированными кодами ошибок, контракт-тесты через `TestClient`, `bootstrap.py` для sys.path. Шапки файлов `# path # description` |
| Документация | 8/10 (планы) / 6/10 (docstring) | Полный пакет планов: `V6_ROADMAP.md`, `V6_BACKLOG.md` (83 тикета), `V6_MIGRATION_STRATEGY.md`, `V6_TARGET_ARCHITECTURE.md`, `V5_MODULE_REUSE_AUDIT.md`, `V6_READINESS_CRITERIA.md`, `V6_READINESS_AUDIT.md`, `TEST_PLAN.md`, `MANUAL_QA_CHECKLIST.md` |
| Тесты | 5/10 (scaffold) | 19 pytest зелёные: `test_session.py`, `test_health.py`, `test_tool_registry.py`, `test_topics.py`, `test_chat_contract.py`. Нет retrieval/collect/PDF тестов |
| Что работает | endpoints | `GET /api/health`, `/api/status`, `/api/tools`, `/api/topics`, `POST /api/session`, `GET/POST /api/session/{id}/*`, `POST /api/chat` (отвечает 501) |
| Что НЕ работает | главное | `/api/chat` = 501 (gaps G1, G2). Нет SSE, нет collect, нет save, нет Telegram, нет publish |
| GitHub | открытый PR | PR #1 `feat(v6): PR1 scaffold` с ветки `health-rag-v6-scaffold` — не мержен |
| **Вердикт** | **база для v5.1** | Реализуем gaps G1–G12 через PR-B..F |

### GitHub-репо `sln0753/ai_expert_group`

| Item | Состояние |
|---|---|
| Default branch | `master` |
| Open PRs | 1 (PR #1, scaffold v6) |
| Локальные ветки | `master`, `health-rag-v5-stable`, `health-rag-v6-scaffold`, `ai_expert_group_workspace`, `ai_expert_group_workspace_pr`, `app` |
| Текущая ветка | `ai_expert_group_workspace_pr` |
| Remotes | `origin` = `sln0753/ai_expert_group`; `rag_uni` = `sln0753/RAG_system_Uni` (другой проект) |

---

## Часть 2. Зафиксированные решения

| # | Решение |
|---|---|
| D1 | **База: `health_rag_v6/`** as-is. Никаких переименований папки/файлов. PR #1 (scaffold) сразу мержится в `master` как baseline |
| D2 | **`application_version: "5.1.0"`** в `/api/status`, `/api/health` и в `pyproject.toml`/`__init__.py`. «v5.1» = семантическая версия модульного релиза в семействе v6-структуры |
| D3 | **Telegram redirect**: в PR-F переносим `agent_bot.py` + `.env` (токен `@health_m1_ecg_bot`) из плоского `health_rag_v5_1/` в `health_rag_v6/bot_v5_1.py` + `health_rag_v6/.env`; меняем `V5_SERVER_URL` → `http://localhost:8006`. Пользовательский бот не меняется |
| D4 | **v5 frozen**: ветка `health-rag-v5-stable`, бугфиксы только. Shared `knowledge_base/`, `collectors/`, `api/server.py` — additive-only |
| D5 | **Архив**: `health_rag_v3/`, `health_rag_v4/`, плоский `health_rag_v5_1/` (минус bot+env) — в `archive/` |
| D6 | **Тесты**: маркеры `live` (Ollama/Chroma) и `golden` (RAG regression). CI gate = `pytest -m "not live and not golden"`. Цель ≥30 тестов всего |
| D7 | **Документация**: на каждый модуль — `# path # one-liner` шапка + module docstring + type hints + раздел в `docs/MODULE_OVERVIEW.md`. ADR в `docs/adr/NNN-slug.md` (Nygard-формат) |

---

## Часть 3. Целевая модульная архитектура

```mermaid
flowchart TB
  subgraph UI [UI Layer]
    BOT[bot_v5_1.py :token health_rag_bot]
    HTTP[server_v6.py :8006]
    CLI[cli.py]
  end
  subgraph ORCH [Orchestration]
    SS[session_store]
    AS[AgentState]
    PL[planner ReAct]
    MR[mode_router]
    TR[tool_registry]
  end
  subgraph SVC [Services]
    RET[retrieval_service]
    COL[collect_service]
    YT[youtube_service]
    ING[ingestion_service]
    AUTO[autonomous_collect]
    ED[editor_service]
    VAL[validation_service]
    PUB[publish_service]
    PDF[pdf_export]
    STA[status_service]
  end
  subgraph ADP [Adapters]
    VSA[vector_store_adapter]
    QRA[query_rag_adapter]
    HPA[hippo_adapter]
    COLA[collect_adapter]
    LLMA[llm_adapter]
    SSEA[sse_reader]
  end
  subgraph SHARED [Shared Stack frozen]
    VS[knowledge_base.vector_store]
    IA[agents.ingestion_agent]
    QR[query_rag.py]
    LR[core.llm_router]
    AP[api.server :8003]
    COLS[collectors.*]
  end
  UI --> ORCH --> SVC --> ADP --> SHARED
```

Финальный layout (всё в `health_rag_v6/`):

```
health_rag_v6/
├── server_v6.py                 existing, расширяется
├── bot_v5_1.py                  PR-F (port из flat v5_1)
├── cli.py                       PR-C
├── bootstrap.py                 existing
├── __init__.py                  PR-A (version="5.1.0")
├── pytest.ini                   PR-A (markers, default not live)
├── .env                         PR-F (token + V5_SERVER_URL=:8006)
├── core/
│   └── config.py                PR-A (единый env reader)
├── orchestration/
│   ├── session_store.py         existing
│   └── state.py                 existing, extend in PR-B/D
├── orchestrator/
│   ├── tool_registry.py         existing, расширяется PR-B..E
│   ├── tool_defs.py             PR-C
│   ├── planner.py               PR-C
│   └── mode_router.py           PR-C
├── adapters/
│   ├── status_adapter.py        existing
│   ├── topics_adapter.py        existing
│   ├── vector_store_adapter.py  PR-B
│   ├── llm_adapter.py           PR-B
│   ├── query_rag_adapter.py     PR-C (lazy import)
│   ├── hippo_adapter.py         PR-C optional
│   ├── collect_adapter.py       PR-C
│   └── sse_reader.py            PR-C
├── services/
│   ├── status_service.py        existing
│   ├── topics_service.py        existing
│   ├── chat_service.py          existing, 501 → real в PR-B
│   ├── retrieval_service.py     PR-B
│   ├── collect_service.py       PR-C
│   ├── youtube_service.py       PR-C
│   ├── ingestion_service.py     PR-C
│   ├── autonomous_collect.py    PR-C
│   ├── editor_service.py        PR-D
│   ├── validation_service.py    PR-D
│   ├── publish_service.py       PR-E
│   └── pdf_export.py            PR-E
├── models/
│   ├── tool_result.py           existing
│   ├── retrieval_trace.py       PR-B
│   └── provenance.py            PR-B
├── prompts/
│   ├── system.py                PR-C
│   ├── rag.py                   PR-B
│   ├── editor.py                PR-D
│   └── topic_planner.py         PR-C
├── scripts/
│   └── parity_check.py          PR-F
├── tests/
│   ├── conftest.py              existing
│   ├── test_session.py          existing (5)
│   ├── test_health.py           existing
│   ├── test_topics.py           existing
│   ├── test_tool_registry.py    existing
│   ├── test_chat_contract.py    existing → updated в PR-B
│   ├── test_retrieval_unit.py   PR-B (mocks)
│   ├── test_retrieval_smoke.py  PR-B (@live)
│   ├── test_collect.py          PR-C
│   ├── test_planner.py          PR-C
│   ├── test_editor.py           PR-D
│   ├── test_validation.py       PR-D
│   ├── test_publish.py          PR-E
│   ├── test_pdf_export.py       PR-E (@live)
│   ├── test_golden_rag.py       PR-F (@golden)
│   └── golden_rag.yaml          PR-F
└── docs/
    ├── README.md                PR-A (rewrite), PR-F (final)
    ├── MODULE_OVERVIEW.md       PR-A→PR-F (incremental)
    ├── CUTOVER.md               PR-F
    └── adr/
        ├── 001-v6-is-base-for-v5_1.md   PR-A
        ├── 002-single-retrieval-service.md  PR-B
        ├── 003-publish-fsm.md             PR-E
        └── 004-telegram-redirect.md       PR-F
```

---

## Часть 4. Соглашения

- **Шапка файла**: `# health_rag_v6/<path>/<file>.py` + 1-строчное описание (правило `CLAUDE.md`)
- **Module docstring**: public API + invariants + dependencies + example
- **Type hints**: 100% public сигнатуры в `services/`, `adapters/`, `models/`. `mypy --strict` на эти три папки (отдельный таргет, не блокирует CI на первой итерации)
- **Тесты**:
  - default — unit + контракт через `TestClient`, без сети
  - `@pytest.mark.live` — Ollama/Chroma; `pytest -m live`
  - `@pytest.mark.golden` — RAG regression; `pytest -m golden`
  - CI gate: `pytest -m "not live and not golden"` зелёный обязательно
- **ADR**: Nygard-формат (Context / Decision / Status / Consequences); ≥1 ADR на значимое решение
- **Ветки**: `feat/v5_1-<scope>` (например `feat/v5_1-retrieval-core`); conventional commits; base = `master`
- **API лейбл**: `application_version: "5.1.0"` всюду

---

## Часть 5. Roadmap по PR-bundle'ам

### PR-A · housekeeping + foundations

**Закрывает:** G0 (base discipline)

- merge PR #1 (`feat(v6): PR1 scaffold`) в `master` → становится baseline
- `git mv health_knowledge_system/health_rag_v3 archive/health_rag_v3` (с сохранением `.env`, `data/`, `.git/`)
- `git mv health_knowledge_system/health_rag_v4 archive/health_rag_v4`
- `git mv health_knowledge_system/health_rag_v5_1 archive/health_rag_v5_1_legacy` (полный архив)
- создать `health_rag_v6/core/config.py` — единый ридер env (DEEPSEEK_API_KEY, OLLAMA_URL, RAG_DATA_DIR, V6_PORT, RAG_SERVER_URL, CUSTOM_TOPICS_FILE, OUTPUT_DIR)
- `health_rag_v6/__init__.py`: `__version__ = "5.1.0"`
- `health_rag_v6/pytest.ini`: markers `live`, `golden`; addopts `-m "not live and not golden"`
- `health_rag_v6/server_v6.py`: `application_version` в `/api/status` и `/api/health`
- `docs/adr/001-v6-is-base-for-v5_1.md`
- `docs/README.md` (overview, ports, что включено, что предстоит)

**Тесты добавляются:** обновление `test_health.py`, `test_topics.py` на новый JSON-shape с `application_version`.

**Acceptance:** `pytest -m "not live"` зелёный (≥20 тестов); `curl :8006/api/status | jq .application_version` → `"5.1.0"`; v5 на `:8005` работает параллельно.

### PR-B · retrieval core + real chat

**Закрывает:** G1 (RetrievalService), G2 (real chat), G9 partial (tool_registry +1)

- `adapters/vector_store_adapter.py`: порт `_embed` + `_get_collection` из v5.1 `agent_tools.py`, поверх `knowledge_base.vector_store.get_vector_store()`
- `adapters/llm_adapter.py`: унификация DeepSeek + `core.llm_router.LLMRouter`
- `models/retrieval_trace.py`, `models/provenance.py`
- `services/retrieval_service.py`: vector mode + sufficiency gate (MIN_CHUNKS, MAX_DISTANCE)
- `prompts/rag.py`: порт `PROMPT_RAG`
- `orchestrator/tool_registry.py`: регистрация `query_rag`
- `services/chat_service.py`: 501 → реальный ответ через `retrieval_service`
- `docs/adr/002-single-retrieval-service.md`

**Тесты:** `test_retrieval_unit.py` (мок adapter), `test_retrieval_smoke.py` (`@live`), `test_chat_real_answer.py` (TestClient + мок), обновление `test_chat_contract.py` (501 теста больше нет).

**Acceptance:** `curl :8006/api/chat -d '{"message":"что такое VEMP"}'` → JSON с реальным ответом + `provenance`. Sufficiency gate отказывает при пустом retrieval.

### PR-C · planner + SSE + collect + autonomous

**Закрывает:** G3 (SSE), G4 (collect), G9 full (tool_registry 6+)

- `orchestrator/planner.py`: порт `run_agent_turn` + `deepseek_call` из v5.1 `agent.py`
- `orchestrator/tool_defs.py`: порт `TOOL_DEFS` (OpenAI-style schemas)
- `orchestrator/mode_router.py`: keyword + LLM classify
- `adapters/sse_reader.py`: порт `_read_sse_stream`
- `adapters/collect_adapter.py`: порт `_collect_via_api` + `_collect_local`
- `adapters/query_rag_adapter.py`: lazy import `query_rag.run()`
- `services/collect_service.py`, `services/youtube_service.py`, `services/ingestion_service.py`, `services/autonomous_collect.py`: порт `collect_articles`, `collect_youtube`, `ingest_pdf`, `ingest_transcriptions`, `collect_topic_autonomous`
- `prompts/system.py`, `prompts/topic_planner.py`
- `server_v6.py`: `POST /api/chat/stream` (SSE)
- регистрация: `collect_articles`, `collect_topic_autonomous`, `collect_youtube`, `ingest_pdf`, `ingest_transcriptions`
- `cli.py`: REPL для локального теста без Telegram

**Тесты:** `test_planner.py` (с мок-LLM), `test_collect.py` (контракт + мок), `test_sse_stream.py` (event shapes), `test_autonomous_collect.py` (мок LLM-плана).

**Acceptance:** SSE стрим работает, agent делает многошаговую цепочку (collect → query); `collect_topic_autonomous` с пустым `custom_topics.json` собирает план через DeepSeek.

### PR-D · editor + validation

**Закрывает:** G5 (improve_text)

- `services/editor_service.py`: порт `improve_text`
- `services/validation_service.py`: citation diff (`[N]` preserved), sufficiency threshold
- `prompts/editor.py`: порт `PROMPT_EDITOR`
- регистрация: `improve_text`

**Тесты:** `test_editor.py`, `test_validation.py` — citation guard, edit отклоняется если потеряно >1 ссылки.

**Acceptance:** edit, который теряет `[3]`, возвращает ошибку и оригинал.

### PR-E · publish + PDF + save

**Закрывает:** G6 (PDF/save), G8 (publish FSM)

- `services/publish_service.py`: FSM draft → reviewed → canonical
- `services/pdf_export.py`: verbatim порт `_write_pdf` + `_parse_markdown_blocks` + `_find_unicode_font`
- `models/provenance.py`: YAML block в md exports
- `server_v6.py`: `POST /api/draft/{id}/review`, `POST /api/draft/{id}/publish`, `GET /api/drafts`
- регистрация: `save_draft`, `mark_reviewed`, `publish_note`, `export_pdf`
- **Obsidian только через `publish_note`** (нельзя случайно записать на `save_draft`)
- `docs/adr/003-publish-fsm.md`

**Тесты:** `test_publish.py` (FSM transitions, 409 на невалидный transit), `test_pdf_export.py` (`@live`, кириллица + таблица).

**Acceptance:** `save_draft` не пишет в Obsidian; `publish_note` требует `status=reviewed`; PDF с кириллицей и таблицей рендерится.

### PR-F · Telegram redirect + parity + cutover

**Закрывает:** G7 (Telegram), G10 (E2E), G11 (parity), G12 (cutover docs)

- `git mv archive/health_rag_v5_1_legacy/agent_bot.py health_rag_v6/bot_v5_1.py` (с правкой: `V5_SERVER_URL = http://localhost:8006`, session map `chat_id → session_id`)
- `cp archive/health_rag_v5_1_legacy/.env health_rag_v6/.env` (токен `@health_m1_ecg_bot`, порт 8006)
- `start_v6.sh` обновляется чтобы поднимать server + bot (по образцу v5 `start_bot.sh`)
- `scripts/parity_check.py`: POST на :8005 vs :8006, diff цитат
- `tests/golden_rag.yaml`, `test_golden_rag.py` (`@golden`)
- `docs/CUTOVER.md`: «как переключиться с v5 на v5.1»
- `docs/MODULE_OVERVIEW.md` финальный (карта всех модулей)
- `docs/adr/004-telegram-redirect.md`
- финальный `docs/README.md`
- удалить `archive/health_rag_v5_1_legacy/` (после успешного smoke)
- tag `v5.1.0` на `master`

**Тесты:** `test_bot_smoke.py` (мок Telegram), golden ≥5 вопросов с эталоном.

**Acceptance:** бот пользователя `@health_m1_ecg_bot` отвечает через `:8006`, parity ≥80% совпадение цитат vs v5.

---

## Часть 6. Что НЕ делаем в v5.1

- Не трогаем `health_rag_v5/` (frozen)
- Не трогаем shared `knowledge_base/`, `collectors/`, `agents/`, `api/server.py`, `core/` без отдельного PR с smoke-тестом v5
- Не вводим LangGraph, Microsoft GraphRAG, RAGAS, multi-agent swarms (это уже после v5.1.0)
- Не переписываем `query_rag.py` — только обёртка через `query_rag_adapter`
- Не переименовываем `health_rag_v6/` в `health_rag_v5_1/` (D1)

---

## Часть 7. Definition of Done

- [ ] 6 PR-bundle'ов мержены, тег `v5.1.0` на `master`
- [ ] `pytest -m "not live and not golden"` зелёный в CI; `pytest -m live` зелёный локально с Ollama/Chroma; ≥30 тестов всего
- [ ] Module docstring + type hints на 100% public API в `services/`, `adapters/`, `models/`
- [ ] `docs/MODULE_OVERVIEW.md` описывает каждый модуль; `docs/CUTOVER.md` объясняет переход
- [ ] ≥4 ADR в `docs/adr/`
- [ ] Telegram-бот `@health_m1_ecg_bot` стабильно работает через `:8006`
- [ ] `/api/status` возвращает `application_version: "5.1.0"` и реальный chunk count за <2s
- [ ] Parity script показывает ≥80% совпадение по citation/keywords на golden set vs v5
- [ ] v3, v4, плоский v5_1 — в `archive/`; v5 в `health-rag-v5-stable` нетронут

---

## Часть 8. Что начнётся после approve

1. Обновление `.cursor/plans/v5.1_modular_architecture_*.plan.md` — замена PR-A на «housekeeping» и фиксация D1, D2, D3
2. PR-A:
   - создание ветки `feat/v5_1-housekeeping` от `master` (если master отстаёт — учесть, что v6 scaffold ещё не в master; **обсудить стратегию merge PR #1** перед `gh pr merge`)
   - архивация v3, v4, плоского v5_1
   - создание `health_rag_v6/core/config.py`, `__init__.py`, `pytest.ini`
   - добавление `application_version` в endpoints
   - написание ADR-001
   - локальная проверка `pytest -m "not live"` зелёный
   - коммит через conventional commits, **показ перед `git push`**

---

*Документ сохранён до начала имплементации. Любые корректировки — в этот файл или в plan-файл `.cursor/plans/v5.1_modular_architecture_*.plan.md`.*
