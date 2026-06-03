# Health RAG v6 (модульный релиз 5.1.0)

Самодостаточное FastAPI-приложение для RAG, сбора данных и дашборда.  
**Порт:** `:8006` · **Версия API:** `5.1.0` · **Данные:** `../data/chroma_db`

**Документация:** [`docs/SYSTEM_GUIDE_RU.md`](docs/SYSTEM_GUIDE_RU.md) · [`docs/AGENT_INTEGRATION_RU.md`](docs/AGENT_INTEGRATION_RU.md) · [`docs/API_REFERENCE_RU.md`](docs/API_REFERENCE_RU.md) · [`docs/DASHBOARD_API_MAP_RU.md`](docs/DASHBOARD_API_MAP_RU.md)  
Обзор: [`docs/README.md`](docs/README.md)

## Быстрый старт

```bash
cd health_rag_v6
cp .env.example .env    # RAG_DATA_DIR=../data → custom_topics.json там же
bash start_v6.sh
open http://localhost:8006/
```

## Основные возможности

| Вкладка / API | Назначение |
|---------------|------------|
| Сбор данных | Мульти-источниковый collect + SSE + стоп |
| **Web CSV** | CSV `title,url` → скрапинг → Chroma |
| **PubMed CSV** | Экспорт PubMed → абстракты / PMC |
| Запрос | RAG + GraphRAG + итеративный режим |
| Темы | Perplexity / LLM план источников |

Документация импорта: [`docs/INGEST_CSV.md`](docs/INGEST_CSV.md)

## Тесты

```bash
python3 -m pytest tests/ -q
```

## Коммит / релиз

Чеклист файлов и сообщение: [`docs/COMMIT_PREP.md`](docs/COMMIT_PREP.md)

## Соседние версии

| Директория | Порт | Статус |
|------------|------|--------|
| `health_rag_v5/` | 8005 | production monolith |
| **`health_rag_v6/`** | **8006** | **текущий модульный UI** |
| `api/server.py` (:8000) | 8000 | legacy, без Web CSV |

Планирование: `V6_ROADMAP.md`, `V6_BACKLOG.md`.
