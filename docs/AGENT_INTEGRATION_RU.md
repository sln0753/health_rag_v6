# Health RAG v6 — интеграция внешних агентов

Документ для **скриптов, ботов, Cursor-агентов и любых HTTP-клиентов**, которые управляют системой **без дашборда**.

Связанные файлы:
- [API_REFERENCE_RU.md](API_REFERENCE_RU.md) — все маршруты `:8006`
- [SYSTEM_GUIDE_RU.md](SYSTEM_GUIDE_RU.md) — установка и `.env`
- `bot/v6_client.py` — минимальный эталонный HTTP-клиент

---

## 1. Единственный внешний API

| Параметр | Значение |
|----------|----------|
| **Базовый URL** | `http://<хост>:<порт>/` (по умолчанию `http://localhost:8006/`) |
| **Приложение** | `server_v6.py` + `routers/*.py` |
| **Схема** | `GET /openapi.json`, UI: `/docs` |
| **Версия** | `GET /api/health` → `application_version` (сейчас `5.1.0`) |

**Не использовать как HTTP-backend для агентов:**

- `api/server.py` (`uvicorn api.server:app` на `:8000` / `:8003`) — legacy-монолит с **дублирующими** путями. В релизе v6 он **не монтируется** в `server_v6`: нет второго `app.include_router(api.server)`.
- Файл `api/server.py` внутри v6 **импортируется только как библиотека** (например `run_collect_job` для сбора in-process). Агентам на него **не ходить**.

**Самодостаточность v6 (процесс):**

- Один процесс: `uvicorn server_v6:app` (см. `start_v6.sh`).
- Код коллекторов, RAG, графа — внутри каталога `health_rag_v6/` (`bootstrap.py` → только `V6_DIR` в `sys.path`).
- Нет обязательных HTTP-вызовов на legacy `:8003` / `:8005` (см. ADR-002).

Дашборд (`static/dashboard.html`) и внешние агенты используют **один и тот же** API.

---

## 2. Необходимые компоненты среды v6

Ниже — то, без чего v6 **не является полноценной** knowledge-base системой, или без чего **отдельные возможности API** не работают. Это **нормальная** часть архитектуры, а не «нарушение автономности».

### 2.1 Обязательно (ядро)

| Компонент | Настройка | Роль |
|-----------|-----------|------|
| **Каталог данных** | `RAG_DATA_DIR` | Корень всех персистентных данных |
| **ChromaDB** | `{RAG_DATA_DIR}/chroma_db/` | Векторное хранилище; без него нет ingest/RAG |
| **Каталог тем** | `{RAG_DATA_DIR}/custom_topics.json` (или `CUSTOM_TOPICS_FILE`) | Планы сбора, фильтр по темам |
| **Процесс v6** | `V6_PORT` (default `8006`) | Единственная HTTP-точка входа |
| **Python-зависимости** | `requirements.txt` | FastAPI, Chroma client, коллекторы и т.д. |

Проверка для агента: `GET /api/health` — поле `chroma.reachable`; `GET /api/status` — `server_ok`, `db_chunks`.

### 2.2 Нужно для типичного RAG и сбора (почти всегда)

| Компонент | Настройка | Если недоступно |
|-----------|-----------|-----------------|
| **Ollama** | `OLLAMA_URL`, `EMBED_MODEL` (напр. `bge-m3:latest`) | Нет эмбеддингов → ingest/query падают или деградируют |
| **LLM для ответов** | модели в Ollama или cloud через роутер | `POST /api/query`, `POST /api/chat` без генерации |
| **Интернет** | — | Коллекторы (PubMed, arXiv, web, …) не получают материалы |

### 2.3 Опционально (по функциям API)

| Компонент | Переменные / ПО | Какие API / действия |
|-----------|-----------------|----------------------|
| **DeepSeek (облако)** | `DEEPSEEK_API_KEY` | `POST /api/topics/plan`, append-sources, облачные модели в query |
| **Perplexity** | `PERPLEXITY_API_KEY` | `engine: "perplexity"` в plan / append-sources |
| **CORE** | `CORE_API_KEY` | Источник `core` в collect |
| **GitHub** | `GITHUB_TOKEN` | Коллектор `github` (лимиты API) |
| **YouTube Data API** | `YOUTUBE_API_KEY` | Экспорт планов каналов (скрипты); не обязателен для `POST /api/youtube/collect` |
| **yt-dlp + Whisper** | PATH, `data/yt_cache` | YouTube + `POST /api/transcribe` |
| **pdfplumber, pymupdf** | pip | `POST /api/ingest/pdf` |
| **Tesseract** | системный | OCR в PDF (`ocr=true`) |
| **Telegram** | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | `POST /api/telegram/*` |
| **Obsidian vault** | пути в publish_service / `.env` | `POST /api/draft/.../publish` с `obsidian: true` |

### 2.4 Что v6 **не** предоставляет сама

| Ожидание | Реальность |
|----------|------------|
| Встроенная LLM без Ollama/ключей | Нет — нужен Ollama и/или облачные ключи |
| Публичный SaaS с auth | Нет — HTTP без токена; защита — сеть / reverse proxy (на стороне деплоя) |
| Загрузка CSV «с диска агента» без общего FS | PubMed/Web CSV часто требуют `file_path` **на сервере** |
| Отдельный `POST /api/tools/execute` | Нет — см. §4 |

### 2.5 Минимальный чеклист перед подключением агента

```bash
curl -s http://localhost:8006/api/health | jq .
curl -s http://localhost:8006/api/status | jq '{server_ok, db_chunks, topics_defined, collect, query}'
curl -s http://localhost:8006/api/topics | jq 'keys | length'
```

Ожидается: `chroma.reachable: true`, `server_ok: true`, ненулевой или пустой каталог тем — по задаче.

---

## 3. Два режима интеграции

### 3.1 Прямой REST (рекомендуется для автоматизации)

Каждое действие дашборда имеет свой endpoint — см. [API_REFERENCE_RU.md](API_REFERENCE_RU.md).

**Паттерн фоновой задачи:**

```mermaid
sequenceDiagram
  participant Agent
  participant API as server_v6 :8006
  Agent->>API: POST /api/collect (или query, youtube, …)
  API-->>Agent: {ok: true, status: started}
  Agent->>API: GET /api/collect/stream (SSE)
  API-->>Agent: events {msg, done, error}
  Agent->>API: GET /api/query/result (для query)
```

| Шаг | Действие |
|-----|----------|
| 1 | `POST …/start` (collect, query, youtube, graph, iterative, pubmed-csv, web-csv, transcribe) |
| 2 | `GET …/stream` — читать SSE до `done: true` |
| 3 | При необходимости `POST …/stop` |
| 4 | Для query: `GET /api/query/result` после завершения |

**SSE-событие** (все каналы):

```json
{"msg": "…", "level": "info", "done": false, "error": false, "ts": "…"}
```

Каналы: `collect`, `query`, `youtube`, `transcribe`, `graph`, `iterative`, `pubmed_csv`, `web_csv` — таблица в API Reference §0.

### 3.2 Высокоуровневый чат (планировщик)

| Endpoint | Назначение |
|----------|------------|
| `POST /api/session` | Создать сессию |
| `POST /api/chat` | Синхронный ответ + обновление истории сессии |
| `POST /api/chat/stream` | SSE: mode, tool steps, final (история **не** пишется из stream) |
| `GET /api/tools` | JSON-схемы инструментов (как для function calling) |

Планировщик внутри процесса вызывает `orchestrator/tool_registry.execute(name, args)`. **Отдельного HTTP `execute` нет.**

Подходит для диалога («собери всё по теме X»), но для предсказуемых пайплайнов CI лучше явные REST-вызовы.

---

## 4. Соответствие внутренних tools ↔ HTTP

Имена из `GET /api/tools` / `orchestrator/tool_defs.py`:

| Tool | HTTP (внешний агент) | Примечание |
|------|----------------------|------------|
| `get_status` | `GET /api/status` | Расширенный статус |
| `list_topics` | `GET /api/topics` | Dict по ключу темы |
| `collect_articles` | `POST /api/collect` + SSE | Тело `CollectRequest` |
| `collect_youtube` | `POST /api/youtube/collect` + SSE | |
| `ingest_pdf` | `POST /api/ingest/pdf` | Raw body файла + query |
| `ingest_transcriptions` | `POST /api/transcribe` + SSE | Папка `yt_cache` или `folder` |
| `query_rag` | `POST /api/query` + SSE + `GET /api/query/result` | Или `POST /api/chat` |
| `build_graph` | `POST /api/graph/build` + SSE | |
| `list_failures` | `GET /api/collect/failures` | |
| `collect_topic_autonomous` | Цепочка REST **или** `POST /api/chat` | plan → create/append → collect → youtube |

**Только REST** (нет полного аналога одним tool-call):

- PubMed CSV / Web CSV — `POST /api/ingest/pubmed-csv`, `web-csv`
- Iterative RAG — `/api/iterative/*`
- Monitor — `/api/monitor/*`
- Draft FSM — `/api/draft/*`
- Dedup / retag / docs — `/api/dedup`, `/api/retag`, `/api/docs`
- Telegram process — `/api/telegram/*`

---

## 5. Типовые сценарии агента

### 5.1 Статус и каталог

```http
GET /api/health
GET /api/status
GET /api/topics
GET /api/models
```

### 5.2 Новая тема и сбор

```http
POST /api/topics/plan
Content-Type: application/json

{"query": "описание темы", "save": true, "engine": "llm", "model": "deepseek/deepseek-v4-flash"}
```

```http
POST /api/collect
Content-Type: application/json

{"topics": ["topic_key"], "sources": ["pubmed", "arxiv", "openalex"], "max_per_query": 10}
```

Далее: `GET /api/collect/stream` (SSE, длинный timeout).

### 5.3 RAG-вопрос

```http
POST /api/query
{"query": "…", "topics": ["topic_key"], "n_results": 16, "fmt": "detailed", "save": true}
```

```http
GET /api/query/stream
GET /api/query/result
```

### 5.4 Загрузка PDF (агент с файлом)

```http
POST /api/ingest/pdf?topic=my_topic&title=My+Book&ocr=false
Content-Type: application/pdf

<raw bytes>
```

### 5.5 Сессионный чат

```http
POST /api/session
{"client": "my-agent"}

POST /api/chat
{"message": "Сколько чанков по теме yoga?", "session_id": "<uuid>", "topics": ["yoga"]}
```

---

## 6. Ограничения и безопасность

| Тема | Детали |
|------|--------|
| **Аутентификация** | В API v6 нет. Агент = любой клиент в сети хоста. Для продакшена: nginx + TLS + API key **вне** текущего кода. |
| **Таймауты** | Collect/YouTube/Graph — часы; SSE `timeout` в коде 600–7200 с; клиент должен держать long-lived connection. |
| **Пути к файлам** | `file_path` в PubMed/Web CSV — путь **на машине сервера**. Удалённый агент: SFTP, общий volume, или только upload PDF. |
| **Идемпотентность** | Повторный `POST /api/collect` при `already_running` → `409` / `{reason: "already_running"}`. |
| **Ошибки** | Тело часто `{ok: false, reason, error}`; PDF/UI иногда `errors[]` — проверять и `error`, и `ok`. |

---

## 7. Эталонный клиент в репозитории

`bot/v6_client.py` — класс `V6Client`:

- `base_url` из `V5_1_SERVER_URL` (default `http://localhost:8006`)
- реализовано: `fetch_status`, `fetch_topics`, `chat_once`, `stream_chat`, draft CRUD
- остальное — по OpenAPI / [API_REFERENCE_RU.md](API_REFERENCE_RU.md)

Принцип: бот **не импортирует** `services.*` — только HTTP, как внешний агент.

```python
from bot.v6_client import V6Client

client = V6Client(base_url="http://192.168.1.10:8006")
status = client.fetch_status()
reply = client.chat_once("Статус базы по темам", session_id=None)
```

---

## 8. Автономный деплой (standalone)

Репозиторий `health_rag_v6` на GitHub — **без** Chroma в git. На сервере:

1. Клон + `pip install -r requirements.txt`
2. `.env`: `RAG_DATA_DIR=/abs/path/to/data` (каталог с `chroma_db/`, `custom_topics.json`)
3. Ollama + модели эмбеддингов
4. `bash start_v6.sh`
5. Агенты → `http://<host>:8006/api/…`

Данные и бинарники (Chroma ~GB) — **компонент среды**, не часть git-репозитория.

---

## 9. Краткая сводка

| Вопрос | Ответ |
|--------|--------|
| Куда стучаться? | **`http://host:8006`** только |
| Полный список действий? | [API_REFERENCE_RU.md](API_REFERENCE_RU.md) |
| Нужен ли `api/server.py`? | **Нет** (HTTP); да (внутренний код collect) |
| Что обязательно снаружи процесса? | **RAG_DATA_DIR + Chroma**, для RAG — **Ollama**, для collect — **интернет**, ключи — по функциям |
| Как держать долгие задачи? | **SSE** + `status` / `result` |
| Как «все tools» одним вызовом? | **`POST /api/chat`** (не детерминировано) или явная цепочка REST |

---

*При расхождении документации с кодом приоритет: `server_v6.py`, `routers/`, `openapi.json`.*
