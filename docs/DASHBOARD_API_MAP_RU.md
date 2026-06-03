# Дашборд → API → сервер (Health RAG v6)

Источник UI: `static/dashboard.html`  
Базовый URL: `const API = window.location.origin` (обычно `http://localhost:8006`)

Формат таблицы:

- **Элемент** — id поля / кнопка / действие в дашборде  
- **HTTP** — метод и путь  
- **Тело / query** — что уходит на сервер  
- **Роутер** — файл FastAPI  
- **Сервис / код** — куда попадает запрос дальше  

SSE-логи: формат `data: {"msg","level","done","error","ts"[, "ping"]}` через `adapters/event_bus.py`.

---

## Общие (все вкладки)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| Загрузка при старте | `GET /api/status` | — | `server_v6.py` | `services/status_service.get_status()` + `adapters/status_adapter` (Chroma scan) |
| Загрузка тем | `GET /api/topics` | — | `server_v6.py` | `topics_admin_service.sync_chroma_topics_to_catalog()` + `status_adapter.load_topics_catalog()` |
| Список моделей | `GET /api/models` | — | `routers/stats.py` | Ollama + DeepSeek списки |
| Шапка: чанки, сбор, запрос, граф, TG | из `/api/status` | — | — | поля `db_chunks`, `collect`, `query`, `graph`, `telegram` |

---

## Вкладка «Статус» (`panel-status`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| Кнопка **↻ Обновить** | `GET /api/status` | — | `server_v6.py` | `status_service` |
| Таблица тем (клик по строке) | `GET /api/docs` | `?topic={ключ_темы}` | `routers/utils.py` | `vector_store.collection.get` — агрегация doc_id по метаданным |
| Фильтр источников в списке документов `#docs-source-filter` | (клиент) | фильтр по `source` в уже загруженном списке | — | — |
| `#dedup-topic-sel` + **🧹 Дедупликация** | `POST /api/dedup` | `{"topic":"ключ"}` или `{}` | `routers/utils.py` | `services/utils_service.dedup_chunks(topic=…)` |
| (после дедупа) | `GET /api/status` | — | — | обновление счётчиков |

---

## Вкладка «Монитор» (`panel-monitor`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| KPI / обновить | `GET /api/status` + `GET /api/graph/stats` + `GET /api/monitor/query-history` | `limit=1000` | `server_v6.py`, `routers/graph.py`, `routers/monitor.py` | `status_service`, `graph_service`, `monitor_service` |
| Поиск сущностей | `GET /api/monitor/entities` | `search`, `type`, `limit=200` | `routers/monitor.py` | `monitor_service` |
| Граф монитора | `GET /api/monitor/graph-data` | `max_nodes` | `routers/monitor.py` | `monitor_service` |
| История запросов | `GET /api/monitor/query-history` | `limit=50` | `routers/monitor.py` | `monitor_service` |
| Очистить историю | `POST /api/monitor/query-history/clear` | — | `routers/monitor.py` | `monitor_service` |

---

## Вкладка «Темы» (`panel-topics`)

### Список тем (левая колонка)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| Загрузка списка | `GET /api/topics` | — | `server_v6.py` | `topics_admin_service` + catalog JSON |
| Удалить тему | `DELETE /api/topics/{key}` | — | `routers/topics_admin.py` | `topics_admin_service.delete_topic` |
| Переименовать (inline) | `POST /api/topics/{key}/name` | `{"name_ru":"…"}` | `routers/topics_admin.py` | `topics_admin_service.rename_topic` |

### Создать тему

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#t-query` | — | текст для плана | — | — |
| `#t-plan-model` | — | модель DeepSeek | — | — |
| **✨ LLM** `generateTopicPlan('llm')` | `POST /api/topics/plan` | `{"query","model","engine":"llm","max_results":20,"max_queries":5}` | `routers/topics_admin.py` | `autonomous_collect.plan_topic_via_llm` → DeepSeek |
| **🔍 Perplexity** | `POST /api/topics/plan` | `engine":"perplexity"` | то же | `autonomous_collect.plan_topic_via_perplexity` |
| `#t-key`, `#t-name`, `#t-emoji` | — | предпросмотр плана | — | — |
| **✅ Создать** `confirmCreateTopic()` | `POST /api/topics` | `{"key","name_ru","emoji","sources":[]}` | `routers/topics_admin.py` | `topics_admin_service.create_topic` → запись в `custom_topics.json` |

### Добавить источники

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#ap-topic` | — | ключ темы | — | — |
| `#ap-model` | — | модель LLM | — | — |
| `#ap-query` | — | уточнение (опционально) | — | — |
| **➕ LLM** | `POST /api/topics/append-sources` | `{"key","query","model","engine":"llm","max_results":20,"max_queries":5}` | `routers/topics_admin.py` | `append_sources_via_llm` |
| **🔍 Perplexity** | то же | `engine":"perplexity"` | то же | `append_sources_via_perplexity` |

---

## Вкладка «Сбор данных» (`panel-collect`)

### Запуск

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#topic-checkboxes` (теги тем) | в теле collect | `topics: string[]` | — | пусто = все темы из catalog |
| `#collect-main-query` | | `main_query` | | поиск для API-источников; **web** — только URL из плана темы |
| `#extra-wiki` | | `wiki_titles: string[]` | | доп. статьи Wikipedia |
| `#extra-pubmed` | | `pubmed_queries: string[]` | | доп. PubMed |
| `#wiki-lang` | | `lang` (`ru`/`en`) | | |
| `#max-pq` | | `max_per_query` (default 5) | | |
| `#core-limit` | | `core_limit` (default 500) | | квота CORE |
| `#collect-year-from` | | `year_from` | | CORE, OpenAlex, arXiv |
| `#collect-toc-model` | | `toc_model` | | Ollama для TOC |
| `#collect-triple-model` | | `triple_model` | | триплеты (если включены в job) |
| Кнопки источников `.src-btn[data-source]` | | `sources: string[]` | | см. типы в SYSTEM_GUIDE |
| **▶ Запустить сбор** | `POST /api/collect` | JSON `CollectRequest` (см. выше) | `routers/collect.py` | `dashboard_jobs.start_collect` |
| SSE лог `#collect-log` | `GET /api/collect/stream` | EventSource | `routers/collect.py` | `event_bus` канал `collect` |
| **⛔ Стоп** | `POST /api/collect/stop` | — | `routers/collect.py` | `dashboard_jobs.stop_collect` → флаг stop |

**Цепочка сбора:**  
`dashboard_jobs` → `collect_service` → `collect_engine.run_full_collect` → **`api/server.py:run_collect_job`** → коллекторы + `IngestionAgent(extract_triples=False)`.

При открытии вкладки (если сбор уже идёт): `GET /api/collect/log` + подключение к stream.

---

## Вкладка «PubMed CSV» (`panel-pubmed-csv`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#pubmed-csv-path` | preview / ingest | `file_path` | | путь к CSV на диске сервера |
| `#pubmed-csv-topic` | ingest | `topic` | | slug темы |
| `#pubmed-csv-pmc` | ingest | `fetch_pmc_fulltext: bool` | | PMC OA full text |
| **Предпросмотр** | `POST /api/ingest/pubmed-csv/preview` | `{"file_path"}` | `routers/ingest.py` | `pubmed_csv_service.preview_pubmed_csv` |
| **▶ Загрузить** | `POST /api/ingest/pubmed-csv` | `{"file_path","topic","fetch_pmc_fulltext"}` | `routers/ingest.py` | `dashboard_jobs.start_pubmed_csv` → `pubmed_csv_service.ingest_pubmed_csv` |
| SSE `#pubmed-csv-log` | `GET /api/ingest/pubmed-csv/stream` | — | `routers/ingest.py` | bus `pubmed_csv` |
| **Стоп** | `POST /api/ingest/pubmed-csv/stop` | — | `routers/ingest.py` | `dashboard_jobs.stop_pubmed_csv` |

Коллектор: `collectors/pubmed_csv_collector.py` (PMID → PubMed/Europe PMC API).

---

## Вкладка «Web CSV» (`panel-web-csv`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#web-csv-path` | | `file_path` | | CSV: колонки `title`, `url` |
| `#web-csv-topic` | | `topic` | | |
| `#web-csv-toc` | | `extract_toc: bool` | | TOC через Ollama (default true) |
| **Предпросмотр** | `POST /api/ingest/web-csv/preview` | `{"file_path"}` | `routers/ingest.py` | `web_csv_service.preview_web_csv` |
| **▶ Загрузить** | `POST /api/ingest/web-csv` | `{"file_path","topic","extract_toc"}` | `routers/ingest.py` | `dashboard_jobs.start_web_csv` → `web_csv_service.ingest_web_csv` |
| SSE `#web-csv-log` | `GET /api/ingest/web-csv/stream` | — | `routers/ingest.py` | bus `web_csv` |
| **Стоп** | `POST /api/ingest/web-csv/stop` | — | `routers/ingest.py` | `stop_web_csv` |

На каждый URL: `WebCollector` → `IngestionAgent` (триплеты выкл.).

---

## Вкладка «PDF» (`panel-pdf`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#pdf-file` | POST body | **raw bytes** PDF/DOCX | | `Content-Type: application/pdf` |
| `#pdf-title` | query | `title` | | |
| `#pdf-topic` | query | `topic` | | slug |
| `#pdf-source` | query | `source` | | `book` / `pdf` / `report` / `manual` |
| `#pdf-url` | query | `url` | | |
| `#pdf-ocr` | query | `ocr=true/false` | | pytesseract |
| `#pdf-triples` | query | `extract_triples=true/false` | | |
| `#filename` | query | имя файла | | |
| **📥 Загрузить в базу** | `POST /api/ingest/pdf?…` | body = файл | `routers/ingest.py` | `ingestion_service.ingest_pdf` → `PdfCollector` + `IngestionAgent` |
| **🖼 Обработать картинки** | `POST /api/ingest/pdf/images?…` | body = PDF | `routers/ingest.py` | `dashboard_jobs.ingest_pdf_images_sync` → `pdf_image_collector` |
| `#pdf-img-mode` | query | `mode` (auto/ollama/text) | | |
| `#pdf-img-model` | query | модель vision | | |
| **🏷 Перетегировать** `#btn-retag` | `POST /api/retag` | `{"doc_id","topic"}` | `routers/utils.py` | `utils_service.retag_chunks` |

Ответ успешного PDF: `title`, `chunks_added`, `n_pages`, `n_tables`, `n_ocr_pages`, `text_len`, `doc_id`, `skipped`.

---

## Вкладка «YouTube» (`panel-youtube`)

### Сбор по темам

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#yt-collect-topic-checkboxes` | | `topics: string[]` | | |
| `#yt-max-videos` | | `max_videos` | | |
| **▶ Запустить сбор** | `POST /api/youtube/collect` | `{"topics","max_videos"}` | `routers/youtube.py` | `dashboard_jobs.start_youtube` → `youtube_service` |
| SSE `#yt-collect-log` | `GET /api/youtube/stream` | — | `routers/youtube.py` | bus `youtube` |
| **Стоп** | `POST /api/youtube/stop` | — | `routers/youtube.py` | `stop_youtube` |

### Одно видео по URL

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#yt-url` | | `youtube_urls: [url]` | | |
| `#yt-url-topic` | | `topic` | | |
| `#yt-url-lang` | | `lang` | | |
| **▶ Загрузить в RAG** | `POST /api/youtube/collect` | `{"youtube_urls","topic","max_videos":1,"lang"}` | `routers/youtube.py` | yt-dlp + Whisper → ingest |

### Транскрипции из папки

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| (при открытии вкладки) | `GET /api/transcribe/config` | — | `routers/ingest.py` | путь к `yt_cache` |
| `#yt-folder`, `#yt-transcribe-topic` | | | | |
| **▶ Загрузить транскрипции** | `POST /api/transcribe` | `{"folder","topic"}` | `routers/ingest.py` | `dashboard_jobs.start_transcribe` → `ingestion_service.ingest_transcriptions` |
| SSE | `GET /api/transcribe/stream` | — | `routers/ingest.py` | bus `transcribe` |
| Стоп | `POST /api/transcribe/stop` | — | `routers/ingest.py` | |

---

## Вкладка «Неудачи» (`panel-failures`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| Загрузка таблицы | `GET /api/collect/failures` | `?limit=500` | `routers/collect.py` | `collectors/failure_logger.read_failures` |
| Очистить | `DELETE /api/collect/failures` | — | `routers/collect.py` | `failure_logger.clear_failures` |

Файл: `{RAG_DATA_DIR}/collect_failures.jsonl`.

---

## Вкладка «Запрос» (`panel-query`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#q-query` | | `query` | | |
| `#q-model` | | `model` | | Ollama / DeepSeek id |
| `#q-topic-checkboxes` | | `topics: string[]` | | фильтр; пусто = все |
| `#q-fmt` | | `fmt`: `brief`/`detailed`/`presentation` | | |
| `#q-n-results` | | `n_results` | | |
| `#q-max-tokens` | | `max_tokens` | | |
| `#q-search-mode` | | `search_mode` | | vector/local/global/hypergraph/hybrid |
| `#q-save` | | `save: bool` | | файл в `OUTPUT_DIR` |
| `#q-save-obsidian` | | `obsidian: bool` | | vault |
| **▶ Выполнить** | `POST /api/query` | JSON выше | `routers/query.py` | `query_runner.start_query` → `retrieval_service` + `query_rag` |
| SSE `#query-log` | `GET /api/query/stream` | — | `routers/query.py` | bus `query` |
| После `done` | `GET /api/query/result` | — | `routers/query.py` | полный ответ, sources, `saved_path` |
| **⬇️ Скачать** | `GET /api/download` | `?path=` | `routers/stats.py` | файл результата |
| Кнопка «текст» в таблице источников | `GET /api/query/article` | `?title=&fmt=text` | `routers/query.py` | чанки статьи из Chroma |

---

## Вкладка «Чат» (`panel-chat`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#chat-topic-sel` | | `topics: [key]` или null | | |
| `#chat-input` + файл | | `message`, `session_id`, `file_context` | | текст файла ≤200 KB |
| Отправить | `POST /api/chat` | JSON выше | `server_v6.py` | `services/chat_service.handle_chat` → planner/tools |
| Новая сессия | (клиент) | сброс `session_id` | — | — |
| Очистить историю | `POST /api/session/{id}/clear` | — | `server_v6.py` | `session_store` |

*(SSE-стрим чата: `POST /api/chat/stream` — в UI основной вкладки может не использоваться.)*

---

## Вкладка «GraphRAG» (`panel-graphrag`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| Статистика | `GET /api/graph/stats` | — | `routers/graph.py` | `graph_service.stats` |
| `#gr-topic` | build | `topic` | | |
| `#gr-mode` | | `mode` | | |
| `#gr-communities` | | `communities: bool` | | |
| `#gr-hypergraph` | | `hypergraph: bool` | | |
| `#gr-model` | | `extractor_model` | | |
| **▶ Построить** | `POST /api/graph/build` | JSON выше | `routers/graph.py` | `graph_service` + `graph_builder` |
| SSE `#gr-log` | `GET /api/graph/stream` | — | `routers/graph.py` | bus `graph` |
| `#sg-topic`, `#sg-samples`, `#sg-model` | | | | |
| **✨ Схема** | `POST /api/graph/schema/generate` | `{"topic","n_samples","schema_model"}` | `routers/graph.py` | LLM схема → `data/graph/schemas/` |
| Список схем | `GET /api/graph/schema/list` | — | `routers/graph.py` | |

---

## Вкладка «Iterative» (`panel-iterative`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| `#ir-query` | | `query` | | |
| `#ir-model` | | `model` | | |
| `#ir-topic` | | `topic` | | |
| Источники (чекбоксы) | | `sources: string[]` | | как collect |
| `#ir-max-per-query` | | `max_per_query` | | |
| `#ir-n-results` | | `n_results` | | |
| `#ir-max-tokens` | | `max_tokens` | | |
| **Старт** | `POST /api/iterative/start` | JSON | `routers/iterative.py` | `iterative_rag_service` |
| SSE `#ir-log` | `GET /api/iterative/stream` | — | `routers/iterative.py` | |
| Выбор вопросов | `POST /api/iterative/select` | `{"questions":[]}` | `routers/iterative.py` | |
| **Стоп** | `POST /api/iterative/stop` | — | `routers/iterative.py` | |
| Статус | `GET /api/iterative/status` | — | `routers/iterative.py` | |

---

## Вкладка «Telegram» (`panel-telegram`)

| Элемент | HTTP | Тело / query | Роутер | Сервис |
|---------|------|--------------|--------|--------|
| **▶ Запустить** | `POST /api/telegram/start` | — | `routers/process.py` | subprocess `bot/bot_v5_1.py` |
| **■ Остановить** | `POST /api/telegram/stop` | — | `routers/process.py` | |
| Статус в шапке | из `/api/status` | `telegram` | — | |

Требует `TELEGRAM_BOT_TOKEN` в `.env`.

---

## Справка: `CollectRequest` (тело `/api/collect`)

```json
{
  "sources": ["core", "pubmed", "web", ...],
  "topics": ["topic_key"],
  "wiki_titles": ["..."],
  "pubmed_queries": ["..."],
  "lang": "ru",
  "max_per_query": 5,
  "core_limit": 500,
  "year_from": 2020,
  "main_query": "optional search string",
  "toc_model": "qwen3.5:4b",
  "triple_model": null
}
```

---

## Справка: ответ PDF (`POST /api/ingest/pdf`)

Успех:

```json
{
  "ok": true,
  "title": "...",
  "chunks_added": 42,
  "n_pages": 10,
  "n_tables": 2,
  "n_ocr_pages": 0,
  "text_len": 50000,
  "doc_id": "...",
  "skipped": false
}
```

Ошибка (показывать в UI, не «успех с undefined»):

```json
{
  "ok": false,
  "error": "текст ошибки",
  "summary": "текст ошибки",
  "errors": ["текст ошибки"]
}
```

---

## Диаграмма потока (типовой collect)

```mermaid
flowchart LR
  UI[dashboard.html startCollect]
  R[routers/collect.py]
  J[dashboard_jobs.start_collect]
  E[collect_engine.run_full_collect]
  S[api/server.run_collect_job]
  C[collectors/*]
  A[IngestionAgent]
  V[(ChromaDB)]

  UI -->|POST /api/collect| R --> J --> E --> S --> C --> A --> V
  UI -->|SSE /api/collect/stream| R
```

---

*Файл сгенерирован по `static/dashboard.html` и роутерам v6. При изменении API сверяйте `routers/` и JS-функции в дашборде.*
