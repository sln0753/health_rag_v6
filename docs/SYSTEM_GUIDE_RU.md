# Health RAG v6 — полное руководство

**Версия:** 5.1.0 · **Порт:** 8006 · **UI:** `static/dashboard.html`  
**Сервер:** `server_v6.py` + `routers/*`  
**Данные:** `RAG_DATA_DIR` (Chroma, `custom_topics.json`)

- **Полный API:** [API_REFERENCE_RU.md](API_REFERENCE_RU.md) (все 83 маршрута `:8006`)
- **Внешние агенты:** [AGENT_INTEGRATION_RU.md](AGENT_INTEGRATION_RU.md) (единый API, компоненты среды, REST vs чат)
- **Поля дашборда → API → сервис:** [DASHBOARD_API_MAP_RU.md](DASHBOARD_API_MAP_RU.md)

---

## 1. Назначение

Сбор научных и прикладных материалов → чанки в **ChromaDB** → ответы **RAG** (Ollama, опционально граф).  
Управление через **дашборд** `http://localhost:8006/` или HTTP API.

Цепочка на сервере (упрощённо):

```
dashboard.html  →  fetch /api/*  →  routers/*.py  →  services/*  →  collectors / agents / knowledge_base
```

Legacy `:8000` / `:8003` для v6 **не используются** (см. [AGENT_INTEGRATION_RU.md §1](AGENT_INTEGRATION_RU.md#1-единственный-внешний-api)).

---

## 2. Необходимые компоненты среды v6

v6 — **один автономный HTTP-процесс** (`server_v6` на `:8006`), но он опирается на внешние ресурсы. Это штатная часть архитектуры, не «зависимость от legacy-сервера».

| Уровень | Компонент | Настройка |
|---------|-----------|-----------|
| **Обязательно** | Каталог данных + Chroma | `RAG_DATA_DIR`, `chroma_db/` |
| **Обязательно** | Каталог тем | `custom_topics.json` в `RAG_DATA_DIR` |
| **Для RAG/ingest** | Ollama + эмбеддинги | `OLLAMA_URL`, `EMBED_MODEL` |
| **Для collect** | Интернет | API PubMed, arXiv, web, … |
| **По функциям** | API-ключи | `DEEPSEEK_API_KEY`, `PERPLEXITY_API_KEY`, `CORE_API_KEY`, `GITHUB_TOKEN`, … |
| **По функциям** | Локальное ПО | yt-dlp, Whisper, pdfplumber, Tesseract — см. §3 установки |

Полная таблица (что ломается без каждого компонента, чеклист для агента): **[AGENT_INTEGRATION_RU.md §2](AGENT_INTEGRATION_RU.md#2-необходимые-компоненты-среды-v6)**.

---

## 3. Установка

```bash
cd health_rag_v6
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
bash start_v6.sh
```

**Нужно:** Ollama (`bge-m3`, `qwen3.5:4b`/`9b`), для PDF — `pdfplumber`, `pymupdf`, Tesseract; для YouTube — `yt-dlp`, Whisper.

---

## 4. Данные (`RAG_DATA_DIR`)

| Путь | Назначение |
|------|------------|
| `chroma_db/` | Векторная база |
| `custom_topics.json` | Темы и планы источников |
| `collect_failures.jsonl` | Ошибки сбора |
| `yt_cache/` | Транскрипции YouTube |
| `graph/` | Триплеты, схемы GraphRAG |

Пути: `app_core/data_paths.py` (`rag_data_dir()`, `custom_topics_path()`, `chroma_dir()`).

---

## 5. Переменные `.env`

| Переменная | Default | Описание |
|------------|---------|----------|
| `V6_PORT` | 8006 | HTTP-порт |
| `RAG_DATA_DIR` | `./data` | Корень данных |
| `CUSTOM_TOPICS_FILE` | `{RAG_DATA_DIR}/custom_topics.json` | Каталог тем |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama |
| `EMBED_MODEL` | `bge-m3:latest` | Эмбеддинги |
| `DEEPSEEK_API_KEY` | — | План тем / облачные модели |
| `PERPLEXITY_API_KEY` | — | Поиск источников (вкладка Темы) |
| `CORE_API_KEY` | — | core.ac.uk |
| `GITHUB_TOKEN` | — | GitHub collector (лимиты API) |
| `YOUTUBE_API_KEY` | — | Экспорт планов каналов (скрипты) |
| `RETRIEVAL_*` | см. `app_core/config.py` | Параметры RAG-запроса |

---

## 6. Вкладки дашборда (обзор)

| Вкладка | `panel-*` | Назначение |
|---------|-----------|------------|
| Статус | `status` | Статистика Chroma, дедуп, список документов темы |
| Монитор | `monitor` | KPI, сущности, граф запросов |
| Темы | `topics` | CRUD тем, LLM/Perplexity план источников |
| Сбор данных | `collect` | Мульти-источниковый collect + SSE |
| PubMed CSV | `pubmed-csv` | Импорт экспорта PubMed |
| Web CSV | `web-csv` | Импорт списка URL |
| PDF | `pdf` | Загрузка PDF/DOCX |
| YouTube | `youtube` | Сбор по темам / одно видео |
| Неудачи | `failures` | `collect_failures.jsonl` |
| Запрос | `query` | RAG + сохранение ответа |
| Чат | `chat` | `/api/chat` + сессии |
| GraphRAG | `graphrag` | Построение графа, схема |
| Iterative | `iterative` | Итеративный RAG |
| Telegram | `telegram` | Старт/стоп бота |

Подробная таблица каждого поля и кнопки: **[DASHBOARD_API_MAP_RU.md](DASHBOARD_API_MAP_RU.md)**.

---

## 7. Типы источников (`custom_topics.json`)

`pubmed`, `core`, `openalex`, `semantic_scholar`, `arxiv`, `europe_pmc`, `biorxiv`, `doaj`, `econpapers`, `nber`, `wikipedia`, `web`, `habr`, `github`, `huggingface`, `paperswithcode`, `youtube`

---

## 8. IngestionAgent

| Опция | Значения | Когда |
|-------|----------|-------|
| `extract_triples` | bool | Граф (медленно) |
| `extract_toc` | bool | Оглавление |
| `toc_mode` | `off` / `fast` / `llm` | PDF, web CSV, collect (TOC) |

Сбор статей: триплеты обычно **выкл.**; TOC — Ollama `qwen3.5:4b`.

---

## 9. Режимы поиска (Запрос)

`vector` | `local` | `global` | `hypergraph` | `hybrid` (рекомендуется)  
→ `services/query_runner.py` → `services/retrieval_service.py`

---

## 10. Agent tools (Чат)

`get_status`, `list_topics`, `collect_topic_autonomous`, `collect_articles`, `collect_youtube`, `ingest_pdf`, `ingest_transcriptions`, `query_rag`, `build_graph`, `list_failures`  
→ `orchestrator/tool_registry.py` (вызов через `POST /api/chat` или явные REST — см. [AGENT_INTEGRATION_RU.md §4](AGENT_INTEGRATION_RU.md#4-соответствие-внутренних-tools--http))

---

## 11. Связанные документы

- [AGENT_INTEGRATION_RU.md](AGENT_INTEGRATION_RU.md) — **интеграция внешних агентов**, компоненты среды
- [API_REFERENCE_RU.md](API_REFERENCE_RU.md) — **полный справочник HTTP API** (`/docs` — OpenAPI)
- [DASHBOARD_API_MAP_RU.md](DASHBOARD_API_MAP_RU.md) — **все поля UI → API → сервис**
- [INGEST_CSV.md](INGEST_CSV.md) — Web/PubMed CSV
- [MODULE_OVERVIEW.md](MODULE_OVERVIEW.md) — слои кода
- [README.md](README.md) — обзор релиза

---

*Документ соответствует `health_rag_v6` на порту 8006. При расхождении с UI приоритет у `static/dashboard.html` и `routers/`.*
