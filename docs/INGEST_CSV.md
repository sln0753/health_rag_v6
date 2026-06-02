# CSV-импорт в RAG (v6)

Дашборд: **http://localhost:8006/** (вкладки **PubMed CSV** и **Web CSV**).  
Legacy **:8000** / **:8003** эти эндпоинты не отдают — используйте только v6.

## Web CSV — список URL

Файл с колонками **`title`**, **`url`** (обязательно), опционально `region`, `year`.

Пример: `data/ingest_staging/ai_urban_governance_articles_complete.csv`

| Шаг | Действие |
|-----|----------|
| 1 | **Web CSV** → путь к CSV |
| 2 | Выбрать **тему** в базе (ключ, напр. `ии_в_управлении_городским_хозяйством`) |
| 3 | **Предпросмотр** — число URL |
| 4 | **Загрузить в RAG** — фоновый job + SSE-лог |

### API

```http
POST /api/ingest/web-csv/preview   { "file_path": "/path/to/file.csv" }
POST /api/ingest/web-csv           { "file_path": "...", "topic": "...", "extract_toc": true }
POST /api/ingest/web-csv/stop
GET  /api/ingest/web-csv/status
GET  /api/ingest/web-csv/stream    # SSE
```

### Поведение

- Скрапинг: `collectors.web_collector.WebCollector`
- Индексация: `IngestionAgent` — **триплеты выкл.**, TOC по галочке (по умолчанию **вкл.**, `qwen3.5:4b`)
- Дубликаты: `doc_id` уже в Chroma → **⏩ skip**
- Стоп: `JobSlot` `web_csv`, проверки между URL

### CLI (без дашборда)

```bash
cd health_rag_v6
python3 scripts/ingest_urban_governance_csv.py \
  --csv ../data/ingest_staging/ai_urban_governance_articles_complete.csv \
  --topic ии_в_управлении_городским_хозяйством
```

Флаги: `--no-toc`, `--dry-run`.

Код: `services/web_csv_service.py`, `collectors/web_csv_collector.py`.

---

## PubMed CSV — экспорт PubMed

Колонки PubMed: **PMID**, Title, Authors, PMCID, DOI, …

| API | Назначение |
|-----|------------|
| `POST /api/ingest/pubmed-csv/preview` | Разбор файла |
| `POST /api/ingest/pubmed-csv` | Фоновый импорт |
| `GET /api/ingest/pubmed-csv/stream` | SSE |

Код: `services/pubmed_csv_service.py`, `collectors/pubmed_csv_collector.py`.

---

## TOC для уже загруженных документов

Если страницы попали в базу **без** TOC:

```bash
cd health_knowledge_system   # корень shared stack
python3 backfill_toc.py
```

---

## Связанные модули

| Слой | Файл |
|------|------|
| HTTP | `routers/ingest.py` |
| Jobs | `services/dashboard_jobs.py` (`start_web_csv`, `start_pubmed_csv`) |
| Collect (темы) | `services/collect_engine.py` → `api.server.run_collect_job` |

См. также [`MODULE_OVERVIEW.md`](MODULE_OVERVIEW.md), [`COMMIT_PREP.md`](COMMIT_PREP.md).
