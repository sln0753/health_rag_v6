# health_rag_v6/orchestrator/tool_defs.py
# OpenAI-style tool schemas advertised to the planner (DeepSeek tool_calling).

"""
orchestrator.tool_defs
======================

Single source of truth for the OpenAI-style ``tools`` list passed to the
planner LLM. Ported from v5.1 ``agent.TOOL_DEFS`` with these adjustments:

- ``ingest_*`` descriptions no longer require ``:8003`` (single-port
  architecture; the legacy fast-path is opportunistic).
- The ``save_result`` / ``improve_text`` entries are kept as
  forward-declarations so the planner LLM is aware of the roadmap; the
  actual handlers land in PR-D / PR-E. The dispatch layer in
  :mod:`orchestrator.tool_registry` will refuse them with a friendly
  ``not_yet_implemented`` error until then.

``TOOL_DEFS`` is intentionally a *list of dicts* (not a tool-registry
view) so it is identical to what DeepSeek expects in
``payload["tools"]``.
"""

from __future__ import annotations

from typing import Any

TOOL_DEFS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_status",
            "description": "Статус системы: чанки ChromaDB, доступность Ollama, темы.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_topics",
            "description": "Список тем из custom_topics.json + ChromaDB.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "collect_topic_autonomous",
            "description": (
                "ГЛАВНЫЙ инструмент сбора. LLM строит план источников, ищет YouTube, "
                "вызывает collect_articles + collect_youtube. Используй для «собери всё», "
                "«обнови базу», «добавь источники по теме»."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "Ключ темы (из list_topics) или новый ключ.",
                    },
                    "query": {
                        "type": "string",
                        "description": "Описание темы для поиска, если ключ неочевиден.",
                    },
                    "include_youtube": {
                        "type": "boolean",
                        "description": "Автопоиск YouTube + Whisper (по умолчанию true).",
                    },
                    "max_per_query": {
                        "type": "integer",
                        "description": "Лимит статей на запрос (default 10).",
                    },
                    "max_videos": {
                        "type": "integer",
                        "description": "Сколько видео искать (default 5).",
                    },
                    "replan": {
                        "type": "boolean",
                        "description": "Перестроить план источников с нуля.",
                    },
                    "sources": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Ограничить источники (по умолчанию — все).",
                    },
                },
                "required": ["topic"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "collect_articles",
            "description": (
                "Сбор статей из источников v4 (PubMed, CORE, arXiv, web, OpenAlex и т.д.). "
                "Статьи попадают в ChromaDB через IngestionAgent."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "topics": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Ключи тем (из list_topics).",
                    },
                    "pubmed_queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Дополнительные PubMed-запросы (en).",
                    },
                    "core_queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Дополнительные CORE-запросы (en).",
                    },
                    "max_per_query": {
                        "type": "integer",
                        "description": "Максимум статей на запрос (default 10).",
                    },
                    "sources": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Источники: core, pubmed, wikipedia, semantic_scholar, arxiv, web, "
                            "openalex, europe_pmc, biorxiv, doaj, econpapers, nber, habr, github, "
                            "huggingface, paperswithcode, youtube."
                        ),
                    },
                },
                "required": ["topics"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "collect_youtube",
            "description": (
                "YouTube + Whisper → ChromaDB. Без ссылок — автопоиск через yt-dlp ytsearch."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "topics": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Темы с youtube-источниками.",
                    },
                    "youtube_urls": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Прямые URL видео / плейлиста / канала.",
                    },
                    "topic": {
                        "type": "string",
                        "description": "Ключ темы (обязателен при youtube_urls).",
                    },
                    "max_videos": {
                        "type": "integer",
                        "description": "Лимит видео на источник (default 5).",
                    },
                    "lang": {
                        "type": "string",
                        "description": "Язык транскрипции (en/ru).",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ingest_pdf",
            "description": (
                "Загрузить PDF с диска в ChromaDB (локально на :8006, collectors.pdf_collector)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "topic": {"type": "string"},
                    "title": {"type": "string"},
                    "ocr": {"type": "boolean"},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ingest_transcriptions",
            "description": (
                "Загрузить .txt/.json транскрипции из папки. Локальный путь через "
                "collectors.transcription_collector."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "folder": {"type": "string"},
                    "topic": {"type": "string"},
                    "lang": {"type": "string"},
                },
                "required": ["folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_rag",
            "description": (
                "Векторный RAG-ответ к базе знаний с провенансом и sufficiency-gate."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "topics": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "n_results": {"type": "integer"},
                    "model": {"type": "string"},
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "improve_text",
            "description": (
                "Редактура черновика (RAG-ответа) с защитой цитат [N]: запрещает удалять и "
                "выдумывать ссылки. Если на вход подан refusal sufficiency-gate — возвращает "
                "исходный текст без изменений."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "instructions": {"type": "string"},
                    "model": {"type": "string"},
                    "citation_guard": {"type": "boolean"},
                    "allow_added_citations": {"type": "boolean"},
                },
                "required": ["text", "instructions"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_draft",
            "description": (
                "Сохранить черновик (state=draft) с провенансом из query_rag. "
                "Используй вместо устаревшего save_result для нот, у которых будут шаги "
                "редактуры/публикации."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "title": {"type": "string"},
                    "topic": {"type": "string"},
                    "query": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "citations": {"type": "array", "items": {"type": "object"}},
                    "provenance": {"type": "object"},
                    "draft_id": {"type": "string"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mark_reviewed",
            "description": (
                "Перевод черновика из state=draft в state=reviewed. После этого содержимое "
                "замораживается и можно вызывать publish_note."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string"},
                    "reviewer": {"type": "string"},
                },
                "required": ["draft_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "publish_note",
            "description": (
                "Публикация reviewed-черновика: запись canonical .md в results/ "
                "и (если OBSIDIAN_VAULT задан) копии в Obsidian."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string"},
                    "obsidian": {"type": "boolean"},
                },
                "required": ["draft_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "export_pdf",
            "description": (
                "Рендер черновика в PDF (Markdown → Unicode TTF + таблицы). "
                "Не меняет state, можно вызывать в любой стадии."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string"},
                },
                "required": ["draft_id"],
            },
        },
    },
]


def tool_names() -> list[str]:
    """Convenience: ordered list of advertised tool names."""
    return [td["function"]["name"] for td in TOOL_DEFS]
