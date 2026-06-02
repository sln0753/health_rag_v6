# Health RAG v6

Самодостаточная база знаний с RAG: сбор статей, ChromaDB, дашборд, Telegram-бот.

- **Порт:** `8006`
- **Данные:** `./data/` (Chroma + `custom_topics.json`) — см. [`data/README.md`](data/README.md)

## Быстрый старт

```bash
git clone https://github.com/sln0753/health_rag_v6.git
cd health_rag_v6
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
# скопируйте chroma_db и custom_topics.json в data/ (см. data/README.md)
bash start_v6.sh
open http://localhost:8006/
```

Нужны **Ollama** (`bge-m3`, `qwen3.5:9b` или аналог) на `localhost:11434`.

## Документация

- [`docs/README.md`](docs/README.md) — обзор модулей
- [`docs/INGEST_CSV.md`](docs/INGEST_CSV.md) — импорт Web/PubMed CSV

## Тесты

```bash
.venv/bin/python -m pytest tests/ -q
```
