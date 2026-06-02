# Подготовка коммита — health_rag_v6 (2026-06)

Чеклист перед `git commit`. **Не коммитить:** `.env`, `logs/`, `*.pid`, `.DS_Store`, `__pycache__/`.

## Что входит в изменения

### v6 — самодостаточное приложение (`:8006`)

Пакеты **`agents/`**, **`api/`**, **`collectors/`**, **`core/`**, **`knowledge_base/`**, **`query_rag.py`** скопированы/синхронизированы внутрь `health_rag_v6/` (`bootstrap.py` добавляет только `V6_DIR` в `sys.path`).

Данные RAG **не в коммите**: Chroma и topics — только `RAG_DATA_DIR` / `CUSTOM_TOPICS_FILE` в `.env` (см. `.env.example`).

### Новые возможности

| Функция | Файлы |
|---------|--------|
| **Web CSV → RAG** | `collectors/web_csv_collector.py`, `services/web_csv_service.py`, `routers/ingest.py`, dashboard **Web CSV** |
| **PubMed CSV** | `services/pubmed_csv_service.py`, тесты, dashboard |
| **Collect: стоп между URL** | `api/server.py` → `run_collect_job` + `bail()` |
| **Collect: триплеты off** | `run_collect_job` → `IngestionAgent(extract_triples=False)` |
| **TOC: off / fast / llm** | `agents/ingestion_agent.py`, `knowledge_base/toc_extractor.py` |
| **Perplexity / YouTube API** | `adapters/perplexity_adapter.py`, `services/perplexity_source_service.py`, `adapters/youtube_api_adapter.py` |
| **Dashboard** | `static/dashboard.html` — сбор, CSV, чат, монитор |
| **Скрипты** | `scripts/ingest_urban_governance_csv.py`, `export_youtube_channel_plan.py` |

### Только `health_rag_v6/` (без дублей в корне)

`agents/`, `api/`, `collectors/`, `knowledge_base/`, `core/`, `query_rag.py` **уже внутри** `health_rag_v6/` — байт-в-байт те же файлы, что в корне `health_knowledge_system/`.  
`bootstrap.py` добавляет в `sys.path` только `V6_DIR`.

**В коммит не включать** корневые:

- `health_knowledge_system/agents/ingestion_agent.py`
- `health_knowledge_system/api/server.py`
- `health_knowledge_system/collectors/web_csv_collector.py`
- `health_knowledge_system/knowledge_base/toc_extractor.py`

Данные RAG: `../data/` (Chroma, topics json) — **вне** v6, по задумке.

## Тесты (перед merge)

```bash
cd health_knowledge_system/health_rag_v6
python3 -m pytest tests/ -q --ignore=tests/test_retrieval_smoke.py
```

Перед merge: `python3 -m pytest tests/ -q` (ожидается 0 failed, 1 skipped — pdf font).

## Команды staging

```bash
cd /path/to/AI_expert_group

git add health_knowledge_system/health_rag_v6/

# НЕ добавлять: корневые agents/api/collectors/knowledge_base (дубли v6)
# НЕ добавлять: .env, data/custom_topics.json, collect_failures.jsonl
git status
```

**В index:** только `health_knowledge_system/health_rag_v6/**` (~108 файлов). Проверка: `git diff --cached --name-only | grep -v health_rag_v6` → пусто.

## Предлагаемое сообщение коммита

```
feat(health_rag_v6): self-contained RAG app on :8006 only

- Full stack under health_rag_v6/ (agents, api, collectors, knowledge_base, …)
- Dashboard, collect with stop, Web/PubMed CSV ingest, SSE jobs
- Single port 8006; no v3/8003 dependency in this tree
- Docs: INGEST_CSV.md, COMMIT_PREP.md; tests for CSV and routers
```

## После коммита

1. Запуск: `cd health_rag_v6 && bash start_v6.sh`
2. UI: http://localhost:8006/dashboard.html
3. Импорт CSV: см. [`INGEST_CSV.md`](INGEST_CSV.md)
