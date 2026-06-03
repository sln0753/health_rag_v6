# Health RAG v6 — API Reference (полный)

**Базовый URL:** `http://localhost:8006` (или `V6_PORT`)  
**Приложение:** `server_v6.py` + роутеры в `routers/`  
**OpenAPI (авто):** `http://localhost:8006/docs` (Swagger UI FastAPI)

> **Не входит в API :8006:** модуль `api/server.py` (legacy monolith) — дублирует часть путей, но **не подключён** к `server_v6`. Ниже только актуальные маршруты v6.

Связанные документы:
- [AGENT_INTEGRATION_RU.md](AGENT_INTEGRATION_RU.md) — **внешние агенты**, компоненты среды, REST vs чат
- [SYSTEM_GUIDE_RU.md](SYSTEM_GUIDE_RU.md) — обзор системы
- [DASHBOARD_API_MAP_RU.md](DASHBOARD_API_MAP_RU.md) — привязка полей дашборда к API

---

## 0. Общие соглашения

### Аутентификация
Нет. Локальный сервер без токенов.

### Формат
- JSON: `Content-Type: application/json`
- PDF/DOCX upload: **raw body** + query-параметры (`Content-Type: application/pdf`)
- SSE: `text/event-stream`, строки `data: {json}\n\n`

### SSE-событие (все фоновые job-каналы)

```json
{
  "msg": "текст лога",
  "level": "info",
  "done": false,
  "error": false,
  "ts": "2026-06-03T12:00:00",
  "ping": false
}
```

| Канал `EventBus` | Stream URL |
|------------------|------------|
| `collect` | `GET /api/collect/stream` |
| `query` | `GET /api/query/stream` |
| `youtube` | `GET /api/youtube/stream` |
| `transcribe` | `GET /api/transcribe/stream` |
| `graph` | `GET /api/graph/stream` |
| `iterative` | `GET /api/iterative/stream` |
| `pubmed_csv` | `GET /api/ingest/pubmed-csv/stream` |
| `web_csv` | `GET /api/ingest/web-csv/stream` |

### Статусы job (`GET …/status` где есть)

```json
{"status": "idle" | "running" | "stopping", "slot": "collect", ...}
```

### Типичные поля ошибок

```json
{"ok": false, "reason": "код", "error": "человекочитаемо"}
```

---

## 1. Статические страницы

| Метод | Путь | Ответ | Handler |
|-------|------|-------|---------|
| GET | `/` | HTML | `server_v6.root_dashboard` → `static/dashboard.html` |
| GET | `/dashboard.html` | HTML | то же |
| GET | `/dashboard_v2.html` | HTML | `static/dashboard_v2.html` |

---

## 2. Система и здоровье

### `GET /api/health`

**Назначение:** Liveness + проверка Chroma и Ollama.  
**Handler:** `server_v6.health` → `status_service.build_health_payload`

**Ответ 200** (или **503** если Chroma недоступна):

```json
{
  "app": {"name": "HealthRAG-v6", "version": "5.1.0", "status": "ok"},
  "chroma": {"reachable": true, "db_chunks": 165617, "chroma_dir": "/path/to/chroma_db"},
  "ollama": {"reachable": true, "url": "http://localhost:11434", "embed_model": "bge-m3:latest"},
  "topics": {"defined": 26, "catalog_paths": ["/path/custom_topics.json"]},
  "port": 8006,
  "application_version": "5.1.0"
}
```

---

### `GET /api/status`

**Назначение:** Полный статус для дашборда (чанки, темы, job-статусы).  
**Handler:** `server_v6.status` → `status_service.get_status`

**Ответ 200:**

```json
{
  "application_version": "5.1.0",
  "v6": {"name": "…", "version": "5.1.0", "port": 8006, "tools": ["get_status", "…"]},
  "status": { "...": "внутренний payload" },
  "db_chunks": 165617,
  "topics": {"topic_key": 1234},
  "topics_docs": {},
  "topics_fulltext": {},
  "topics_abstracts": {},
  "topics_images": {},
  "topics_names": {"topic_key": "Название RU"},
  "topics_defined": 26,
  "chroma_dir": "/path/…",
  "collect": "idle",
  "query": "idle",
  "youtube": "idle",
  "transcribe": "idle",
  "graph": "idle",
  "iterative": "idle",
  "telegram": "stopped",
  "server_ok": true,
  "timestamp": "2026-06-03T12:00:00",
  "ts": 1717420800.0
}
```

При ошибке Chroma: `server_ok: false`, `error: "…"`.

---

### `GET /api/tools`

**Назначение:** Список agent tools для planner.  
**Handler:** `server_v6.tools_discovery` → `orchestrator.tool_registry.list_tools`

**Ответ 200:**

```json
{
  "tools": [
    {"type": "function", "function": {"name": "get_status", "description": "…", "parameters": {}}}
  ]
}
```

---

### `GET /api/models`

**Назначение:** Модели для вкладки «Запрос» / планировщика.  
**Handler:** `routers/stats.list_models`

**Ответ 200:**

```json
{
  "local": ["bge-m3:latest", "qwen3.5:9b", "…"],
  "cloud": ["deepseek/deepseek-v4-flash", "deepseek/deepseek-v4-pro"],
  "models": ["…"],
  "ollama_reachable": true,
  "url": "http://localhost:11434"
}
```

Переменная `V6_CLOUD_MODELS` — список cloud-моделей через запятую.

---

### `GET /api/debug/last_error`

**Назначение:** Последняя записанная ошибка сервера.  
**Handler:** `routers/utils.debug_last_error_endpoint` → `utils_service.debug_last_error`

---

## 3. Темы (`custom_topics.json`)

### `GET /api/topics`

**Назначение:** Каталог тем (dict по ключу). Синхронизирует темы из Chroma в JSON при необходимости.  
**Handler:** `server_v6.topics`

**Ответ 200:** объект `{ "topic_key": { "name_ru", "emoji", "sources": [...] }, … }`

Если каталог пуст — fallback через tool `list_topics`.

---

### `POST /api/topics`

**Назначение:** Создать тему.  
**Handler:** `routers/topics_admin.create_topic` → `topics_admin_service.create_topic`

**Тело:**

```json
{
  "key": "longevity",
  "name_ru": "Долголетие",
  "emoji": "🧬",
  "sources": [{"type": "pubmed", "query": "…", "limit": 10}]
}
```

**Ответ:** `200` + `{ok: true, …}` | `409` `key_exists` | `400` validation

---

### `DELETE /api/topics/{key}`

**Назначение:** Удалить тему из каталога.  
**Handler:** `topics_admin.delete_topic`  
**Ответ:** `200` | `404` `not_found`

---

### `POST /api/topics/{key}/name`

**Назначение:** Переименовать (`name_ru`).  
**Handler:** `topics_admin.rename_topic`

**Тело:** `{"name_ru": "Новое название"}`

---

### `POST /api/topics/plan`

**Назначение:** LLM или Perplexity строит план источников для новой темы.  
**Handler:** `topics_admin.topic_plan` → `autonomous_collect` / Perplexity

**Тело:**

```json
{
  "query": "описание темы",
  "model": "deepseek/deepseek-v4-flash",
  "topic_key": "optional_slug",
  "save": false,
  "name_ru": "если save=true",
  "engine": "llm",
  "max_results": 20,
  "max_queries": 5
}
```

`engine`: `llm` | `perplexity`

**Ответ 200:**

```json
{
  "ok": true,
  "topic_key": "slug",
  "plan": {"key", "name_ru", "emoji", "sources": []},
  "save_result": {}
}
```

**Ошибки:** `400` `query_required` | `502` `llm_error` / `perplexity_error` / `empty_plan`

---

### `POST /api/topics/append-sources`

**Назначение:** Добавить 20–30 источников к существующей теме.  
**Handler:** `topics_admin.append_sources`

**Тело:**

```json
{
  "key": "topic_key",
  "query": "уточнение поиска",
  "model": "deepseek/…",
  "save": true,
  "engine": "llm",
  "max_results": 20,
  "max_queries": 5
}
```

**Ответ 200:** `{ok, topic_key, added, total, new_sources, …}`  
**Ошибки:** `400` `key_and_query_required` | `404` `not_found` | `502` empty plan

---

## 4. Сбор данных (Collect)

### `POST /api/collect`

**Назначение:** Запуск фонового сбора.  
**Handler:** `routers/collect.start_collect` → `dashboard_jobs.start_collect` → `collect_service.collect_articles` → `collect_engine` → `api.server.run_collect_job`

**Тело (`CollectRequest`):**

| Поле | Тип | Default | Описание |
|------|-----|---------|----------|
| `sources` | `string[]` | null | `pubmed`, `core`, `web`, … |
| `topics` | `string[]` | `[]` | Ключи тем; пусто = все |
| `wiki_titles` | `string[]` | `[]` | Доп. статьи Wikipedia |
| `pubmed_queries` | `string[]` | `[]` | Доп. PubMed |
| `core_queries` | `string[]` | `[]` | + `main_query` если задан |
| `main_query` | `string` | null | Поисковая строка для API-источников |
| `lang` | `string` | `"ru"` | Язык Wikipedia |
| `max_per_query` | `int` | `5` | Лимит статей на запрос |
| `core_limit` | `int` | `500` | Квота CORE за сессию |
| `year_from` | `int` | null | Фильтр года |
| `toc_model` | `string` | null | Ollama для TOC |
| `triple_model` | `string` | null | Модель триплетов (если включено в job) |

**Ответ:** `{ok: true, status: "started"}` | `{ok: false, reason: "already_running"}`

---

### `POST /api/collect/stop`

**Handler:** `dashboard_jobs.stop_collect`  
**Ответ:** `{ok: true, status: "stopping"}`

---

### `GET /api/collect/status`

**Handler:** `dashboard_jobs.collect_status` → `job_runner.status("collect")`

---

### `GET /api/collect/log`

**Назначение:** Replay буфера SSE-событий.  
**Handler:** `event_bus.get_bus("collect").replay()`  
**Ответ:** `{"messages": […]}`

---

### `GET /api/collect/stream`

**SSE** канал `collect`, timeout 600s.

---

### `GET /api/collect/failures`

**Query:** `limit=500` (default)  
**Handler:** `failure_logger.read_failures`  
**Ответ:** `{"failures": [{url, error, topic, ts, …}]}`

---

### `DELETE /api/collect/failures`

**Handler:** `failure_logger.clear_failures`  
**Ответ:** `{"cleared": N}`

---

## 5. YouTube

### `POST /api/youtube/collect`

**Тело (`YoutubeCollectRequest`):**

| Поле | Тип | Default |
|------|-----|---------|
| `topics` | `string[]` | `[]` | Сбор по манифесту тем |
| `youtube_urls` | `string[]` | `[]` | Прямые URL |
| `topic` | `string` | null | Тема для `youtube_urls` |
| `max_videos` | `int` | `5` |
| `lang` | `string` | `"ru"` | Whisper/транскрипция |
| `toc_model` | `string` | null | (в модели, опционально в service) |
| `triple_model` | `string` | null | |

**Handler:** `dashboard_jobs.start_youtube` → `youtube_service`  
**Ответ:** `{ok: true}` | `already_running`

---

### `POST /api/youtube/stop`

**Handler:** `dashboard_jobs.stop_youtube`

---

### `GET /api/youtube/status`

**Handler:** `dashboard_jobs.youtube_status`

---

### `GET /api/youtube/stream`

**SSE** канал `youtube`.

---

## 6. Транскрипции (папка .txt)

### `GET /api/transcribe/config`

**Ответ:**

```json
{
  "folder": "/path/data/yt_cache",
  "exists": true,
  "hint": "…"
}
```

---

### `POST /api/transcribe`

**Тело:**

```json
{"folder": "/path/optional", "topic": "topic_key", "lang": "en"}
```

**Handler:** `dashboard_jobs.start_transcribe` → `ingestion_service.ingest_transcriptions`

---

### `POST /api/transcribe/stop` · `GET /api/transcribe/status` · `GET /api/transcribe/stream`

Аналогично другим job (канал `transcribe`).

---

## 7. Импорт PDF

### `POST /api/ingest/pdf`

**Content-Type:** `application/pdf` (или docx по `filename`)  
**Тело:** raw bytes файла

**Query-параметры:**

| Параметр | Default | Описание |
|----------|---------|----------|
| `title` | `""` | Название |
| `topic` | `""` | Slug темы |
| `source` | — | `book` / `pdf` / `report` / `manual` |
| `url` | `""` | URL оригинала |
| `ocr` | `false` | `true`/`1`/`yes` → OCR |
| `filename` | `""` | Имя файла (.pdf/.docx) |
| `extract_triples` | `false` | Граф-триплеты |

**Handler:** `routers/ingest.ingest_pdf_route` → `ingestion_service.ingest_pdf` (sync)

**Ответ 200 (успех):**

```json
{
  "ok": true,
  "mode": "local",
  "skipped": false,
  "title": "…",
  "chunks_added": 42,
  "doc_id": "…",
  "n_pages": 10,
  "n_tables": 2,
  "n_ocr_pages": 0,
  "text_len": 50000,
  "summary": "…",
  "messages": [],
  "errors": []
}
```

**Ответ ошибка:**

```json
{"ok": false, "error": "…", "summary": "…", "errors": ["…"]}
```

---

### `POST /api/ingest/pdf/images`

**Тело:** raw PDF  
**Query:** `title`, `topic`, `filename`, `ocr_lang` (default `rus+eng`)  
**Handler:** `dashboard_jobs.ingest_pdf_images_sync` → `pdf_image_collector`

---

## 8. PubMed CSV

### `POST /api/ingest/pubmed-csv/preview`

**Тело:** `{"file_path": "/abs/path/file.csv"}`  
**Handler:** `pubmed_csv_service.preview_pubmed_csv`  
**Ответ:** `{ok, total, with_pmcid, sample: [{pmid, title, year, journal, pmcid}]}`

---

### `POST /api/ingest/pubmed-csv`

**Тело:**

```json
{
  "file_path": "/path/file.csv",
  "topic": "topic_key",
  "fetch_pmc_fulltext": true
}
```

**Handler:** `dashboard_jobs.start_pubmed_csv` (фон)  
**SSE:** `GET /api/ingest/pubmed-csv/stream`  
**Стоп:** `POST /api/ingest/pubmed-csv/stop`  
**Статус:** `GET /api/ingest/pubmed-csv/status`

---

## 9. Web CSV

### `POST /api/ingest/web-csv/preview`

**Тело:** `{"file_path": "…"}`  
**Ответ:** `{ok, total, sample: [{title, url, year, region}]}`

---

### `POST /api/ingest/web-csv`

**Тело:**

```json
{
  "file_path": "/path/urls.csv",
  "topic": "topic_key",
  "extract_toc": true
}
```

**Handler:** `dashboard_jobs.start_web_csv` → `web_csv_service.ingest_web_csv`  
**SSE / stop / status** — канал `web_csv`.

---

## 10. RAG-запрос (Query)

### `POST /api/query`

**Тело (`QueryRequest`):**

| Поле | Тип | Default | Примечание |
|------|-----|---------|------------|
| `query` | `string` | **обяз.** | Вопрос |
| `model` | `string` | null | Ollama / cloud id |
| `topic` | `string` | null | Одна тема (добавляется в `topics`) |
| `topics` | `string[]` | `[]` | Фильтр тем |
| `hippo` | `bool` | `false` | В модели; передача в runner ограничена* |
| `search_mode` | `string` | `"vector"` | `vector`/`local`/`global`/`hypergraph`/`hybrid` |
| `save` | `bool` | `false` | Сохранить в OUTPUT_DIR |
| `obsidian` | `bool` | `false` | Экспорт в vault |
| `fmt` | `string` | `"detailed"` | `brief`/`detailed`/`presentation` |
| `n_results` | `int` | `16` | Чанков retrieval |
| `max_tokens` | `int` | `8192` | Лимит генерации |

\*Проверьте `query_runner.start_query` — в дашборде `search_mode` передаётся; убедитесь, что `retrieval_service` получает режим в вашей версии.

**Handler:** `query_runner.start_query` (фон, канал `query`)  
**Ответ:** `{ok: true}` | `{ok: false, reason: "query_required"}` | `already_running`

---

### `POST /api/query/stop`

**Handler:** `query_runner.stop_query`  
**Ответ:** `{ok: true, status: "stopping"}`

---

### `GET /api/query/stream`

**SSE** канал `query`. События могут содержать `result` (markdown), `sources`, `done`, `saved_path`.

---

### `GET /api/query/result`

**Назначение:** Последний результат после `done`.  
**Handler:** `query_runner.get_result`  
**Ответ 200:** `{result|answer, sources, citations, saved_path, saved_name, obsidian_path, …}`  
**Ответ 404:** `{ok: false, reason: "no_result"}`

---

### `GET /api/query/article`

**Query:** `title` (обяз.), `fmt=text`  
**Handler:** `query_runner.fetch_article` → vector search по title  
**Ответ:** `{articles: [{title, text, source, url, year, journal}]}`

---

### `POST /api/save`

**Назначение:** Сохранить произвольный markdown в results.  
**Тело:** `{"content": "…", "filename": "optional.md", "topic": "…"}`  
**Handler:** `routers/stats.save_blob`

---

### `GET /api/download`

**Query:** `path` — абсолютный или относительный путь к файлу в разрешённых корнях (results, RAG_DATA_DIR, Downloads)  
**Ответ:** файл (FileResponse) | `404` `not_found_or_outside_results`

---

## 11. GraphRAG

### `GET /api/graph/stats`

**Handler:** `graph_service.stats`  
**Ответ:** узлы, рёбра, пути к БД графа

---

### `POST /api/graph/build`

**Тело:**

```json
{
  "topic": "topic_key_or_null",
  "mode": "resume",
  "communities": true,
  "hypergraph": false,
  "extractor_model": ""
}
```

`mode`: `resume` | `rebuild`  
**Handler:** `graph_service.start_build` (фон)  
**SSE:** `GET /api/graph/stream`

---

### `POST /api/graph/stop` · `GET /api/graph/status`

Стандартные job-операции для слота `graph`.

---

### `POST /api/graph/schema/generate`

**Тело:** `{"topic": "key", "n_samples": 200, "schema_model": ""}`  
**Handler:** `graph_service.generate_schema` → `data/graph/schemas/{topic}.json`

---

### `GET /api/graph/schema/list`

**Ответ:** `{"schemas": ["topic_a", "topic_b"]}`

---

## 12. Iterative RAG

### `POST /api/iterative/start`

**Тело:**

```json
{
  "query": "вопрос",
  "model": null,
  "topic": null,
  "sources": ["pubmed", "arxiv"],
  "max_per_query": 10,
  "n_results": 64,
  "max_tokens": 8192
}
```

**Ответ:** `200` `{ok: true}` | `400` `query_required` | `409` `already_running`  
**SSE:** `GET /api/iterative/stream` (события `level: "waiting"` + `questions[]`)

---

### `POST /api/iterative/select`

**Тело:** `{"questions": ["вопрос 1", "…"]}` или `[]` для остановки ветки  
**Handler:** `iterative_rag_service.select_questions`

---

### `POST /api/iterative/stop` · `GET /api/iterative/status`

---

## 13. Монитор

| Метод | Путь | Query | Handler |
|-------|------|-------|---------|
| GET | `/api/monitor/query-history` | `limit=50` | `monitor_service.query_history` |
| POST | `/api/monitor/query-history/clear` | — | `monitor_service.clear_history` |
| GET | `/api/monitor/entities` | `type`, `search`, `limit=300` | `monitor_service.entities` |
| GET | `/api/monitor/graph-data` | `max_nodes=80` | `monitor_service.graph_data` |

---

## 14. Утилиты

### `POST /api/dedup`

**Тело:** `{"topic": "key"}` или `{}` (вся база)  
**Handler:** `utils_service.dedup_chunks`  
**Ответ:** `{removed_docs, removed_chunks, duplicates: [...]}`

---

### `POST /api/retag`

**Тело:** `{"doc_id": "…", "topic": "new_topic_key"}`  
**Handler:** `utils_service.retag_chunks`  
**Ответ:** `200` `{ok: true, updated: N}` | `404` `doc_not_found`

---

### `GET /api/docs`

**Query:** `topic` (опционально), `source` (опционально)  
**Handler:** `routers/utils.list_docs_endpoint` — скан Chroma metadata  
**Ответ:** `{ok: true, topic, total, docs: [{doc_id, title, source, topic, url, year, region}]}`

---

## 15. Telegram

| Метод | Путь | Тело | Handler |
|-------|------|------|---------|
| POST | `/api/telegram/start` | — | `process_control.start_bot` |
| POST | `/api/telegram/stop` | — | `process_control.stop_bot` |
| GET | `/api/telegram/status` | — | `{status: running|stopped, pid?}` |
| POST | `/api/telegram/send_file` | `{"path": "/file", "caption": "…"}` | `process_control.send_file` |

Требует `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` в окружении бота.

---

## 16. Чат и сессии

### `POST /api/session`

**Тело:** `{"client": "http"}` (опционально)  
**Ответ:** `{"session_id": "uuid", "created_at": "iso"}`

---

### `GET /api/session/{session_id}/history`

**Ответ:** `{session_id, messages[], agent_state, created_at, updated_at}`  
**404:** session not found

---

### `POST /api/session/{session_id}/clear`

**Ответ:** `{status: "cleared", session_id, updated_at}`

---

### `POST /api/chat`

**Тело (`ChatRequest`):**

```json
{
  "message": "вопрос",
  "session_id": "uuid-or-null",
  "topics": ["topic_key"],
  "file_context": "текст вложения до 200KB"
}
```

**Handler:** `chat_service.handle_chat` → `retrieval_service.answer`

**Ответ 200 (достаточно данных):**

```json
{
  "session_id": "…",
  "text": "ответ",
  "sufficient": true,
  "citations": [],
  "code": "ok"
}
```

**Ответ 200 (мало данных):** `sufficient: false`, `code: "retrieval_insufficient"`  
**400:** `message_required` · **404:** `session_not_found`

---

### `POST /api/chat/stream`

**Тело:** как `/api/chat`  
**Ответ:** SSE — события planner: `{type: "mode"|"tool"|"final"|"error", …}`  
История сессии **не** обновляется (только advisory stream).

---

## 17. Черновики (Draft FSM)

Состояния: `draft` → `reviewed` → `published` (см. `services/publish_service`).

| Метод | Путь | Тело | Handler |
|-------|------|------|---------|
| POST | `/api/draft` | см. ниже | `publish_service.save_draft` |
| GET | `/api/draft/{draft_id}` | — | `get_draft` |
| GET | `/api/draft` | `?state=draft` | `list_drafts` |
| POST | `/api/draft/{id}/review` | `{"reviewer": ""}` | `mark_reviewed` |
| POST | `/api/draft/{id}/publish` | `{"obsidian": true}` | `publish_note` |
| POST | `/api/draft/{id}/export` | — | `export_pdf` |

**POST /api/draft тело:**

```json
{
  "text": "markdown body",
  "title": "",
  "topic": "",
  "query": "",
  "tags": [],
  "citations": [],
  "provenance": {},
  "draft_id": "optional-uuid"
}
```

Коды: `400` `empty_text` · `404` `draft_not_found` · `409` `invalid_transition`

---

## 18. Сводная таблица всех API-путей v6

| # | Метод | Путь |
|---|-------|------|
| 1 | GET | `/` |
| 2 | GET | `/dashboard.html` |
| 3 | GET | `/dashboard_v2.html` |
| 4 | GET | `/api/health` |
| 5 | GET | `/api/status` |
| 6 | GET | `/api/tools` |
| 7 | GET | `/api/topics` |
| 8 | POST | `/api/topics` |
| 9 | DELETE | `/api/topics/{key}` |
| 10 | POST | `/api/topics/{key}/name` |
| 11 | POST | `/api/topics/plan` |
| 12 | POST | `/api/topics/append-sources` |
| 13 | POST | `/api/collect` |
| 14 | POST | `/api/collect/stop` |
| 15 | GET | `/api/collect/log` |
| 16 | GET | `/api/collect/status` |
| 17 | GET | `/api/collect/failures` |
| 18 | DELETE | `/api/collect/failures` |
| 19 | GET | `/api/collect/stream` |
| 20 | POST | `/api/youtube/collect` |
| 21 | POST | `/api/youtube/stop` |
| 22 | GET | `/api/youtube/status` |
| 23 | GET | `/api/youtube/stream` |
| 24 | GET | `/api/transcribe/config` |
| 25 | POST | `/api/transcribe` |
| 26 | POST | `/api/transcribe/stop` |
| 27 | GET | `/api/transcribe/status` |
| 28 | GET | `/api/transcribe/stream` |
| 29 | POST | `/api/ingest/pdf` |
| 30 | POST | `/api/ingest/pdf/images` |
| 31 | POST | `/api/ingest/pubmed-csv/preview` |
| 32 | POST | `/api/ingest/pubmed-csv` |
| 33 | POST | `/api/ingest/pubmed-csv/stop` |
| 34 | GET | `/api/ingest/pubmed-csv/status` |
| 35 | GET | `/api/ingest/pubmed-csv/stream` |
| 36 | POST | `/api/ingest/web-csv/preview` |
| 37 | POST | `/api/ingest/web-csv` |
| 38 | POST | `/api/ingest/web-csv/stop` |
| 39 | GET | `/api/ingest/web-csv/status` |
| 40 | GET | `/api/ingest/web-csv/stream` |
| 41 | POST | `/api/query` |
| 42 | POST | `/api/query/stop` |
| 43 | GET | `/api/query/stream` |
| 44 | GET | `/api/query/result` |
| 45 | GET | `/api/query/article` |
| 46 | GET | `/api/models` |
| 47 | POST | `/api/save` |
| 48 | GET | `/api/download` |
| 49 | GET | `/api/graph/stats` |
| 50 | POST | `/api/graph/build` |
| 51 | POST | `/api/graph/stop` |
| 52 | GET | `/api/graph/status` |
| 53 | GET | `/api/graph/stream` |
| 54 | POST | `/api/graph/schema/generate` |
| 55 | GET | `/api/graph/schema/list` |
| 56 | POST | `/api/iterative/start` |
| 57 | POST | `/api/iterative/select` |
| 58 | POST | `/api/iterative/stop` |
| 59 | GET | `/api/iterative/status` |
| 60 | GET | `/api/iterative/stream` |
| 61 | GET | `/api/monitor/query-history` |
| 62 | POST | `/api/monitor/query-history/clear` |
| 63 | GET | `/api/monitor/entities` |
| 64 | GET | `/api/monitor/graph-data` |
| 65 | POST | `/api/dedup` |
| 66 | POST | `/api/retag` |
| 67 | GET | `/api/docs` |
| 68 | GET | `/api/debug/last_error` |
| 69 | POST | `/api/telegram/start` |
| 70 | POST | `/api/telegram/stop` |
| 71 | GET | `/api/telegram/status` |
| 72 | POST | `/api/telegram/send_file` |
| 73 | POST | `/api/session` |
| 74 | GET | `/api/session/{session_id}/history` |
| 75 | POST | `/api/session/{session_id}/clear` |
| 76 | POST | `/api/chat` |
| 77 | POST | `/api/chat/stream` |
| 78 | POST | `/api/draft` |
| 79 | GET | `/api/draft/{draft_id}` |
| 80 | GET | `/api/draft` |
| 81 | POST | `/api/draft/{draft_id}/review` |
| 82 | POST | `/api/draft/{draft_id}/publish` |
| 83 | POST | `/api/draft/{draft_id}/export` |

**Итого: 83 HTTP-маршрута** на `:8006` (включая 3 статические HTML).

---

## 19. Интеграция внешних агентов

Сводка для HTTP-клиентов (не дашборд): единый базовый URL, обязательные компоненты среды (Chroma, Ollama, ключи, интернет), REST vs `/api/chat`, матрица tools↔HTTP, SSE, ограничения — **[AGENT_INTEGRATION_RU.md](AGENT_INTEGRATION_RU.md)**.

---

## 20. Чего нет в этом API

- `api/server.py` — не монтируется в v6
- Legacy `:8000` / `:8003` — отдельные процессы, если запущены вручную
- WebSocket (только SSE)
- OAuth / API keys на уровне HTTP

---

*Документ составлен по `server_v6.py` и `routers/*.py`. Для интерактивной проверки используйте `/docs`.*
