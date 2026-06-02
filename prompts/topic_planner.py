# health_rag_v6/prompts/topic_planner.py
# Prompt used by services.autonomous_collect to ask the LLM for a source plan.

"""
prompts.topic_planner
=====================

Prompt strings driving the autonomous source-planning loop in
``services.autonomous_collect``. The shape of the requested JSON mirrors
``health_knowledge_system/data/custom_topics.json``::

    {
      "key": "...",
      "name_ru": "...",
      "emoji": "🧬",
      "sources": [
        {"type": "pubmed", "query": "...", "limit": 10},
        {"type": "core", "query": "...", "limit": 20},
        {"type": "wikipedia", "query": "...", "lang": "en", "limit": 5},
        {"type": "arxiv", "query": "...", "limit": 10},
        {"type": "openalex", "query": "...", "limit": 10},
        {"type": "semantic_scholar", "query": "...", "limit": 10},
        {"type": "europe_pmc", "query": "...", "limit": 10},
        {"type": "biorxiv", "query": "...", "limit": 10},
        {"type": "web", "query": "...", "limit": 5}
      ]
    }

Keep this prompt deterministic-friendly (low temperature, JSON only). The
parser in ``services.autonomous_collect`` tolerates surrounding markdown
fences but rejects responses without a valid JSON object.
"""

from __future__ import annotations

TOPIC_PLANNER_SYSTEM: str = (
    "Ты — научный библиотекарь. Получаешь описание темы по здоровью / биологии. "
    "Возвращаешь JSON с планом источников для сбора материалов в базу знаний. "
    "Не выдумывай URL и DOI — только типы коллекторов и поисковые запросы. "
    "Отвечай ТОЛЬКО валидным JSON без пояснений."
)

TOPIC_PLANNER_PROMPT: str = """Тема: «{query}»
Ключ темы: «{topic_key}»

Составь план сбора материалов: 8–14 источников разных типов из списка:
pubmed, core, openalex, semantic_scholar, arxiv, europe_pmc, biorxiv,
doaj, econpapers, nber, wikipedia, web, habr, github, huggingface,
paperswithcode.

Формат ответа (валидный JSON):
{{
  "key": "{topic_key}",
  "name_ru": "<Название темы на русском>",
  "emoji": "<один эмодзи>",
  "sources": [
    {{"type": "pubmed", "query": "...", "limit": 10}},
    {{"type": "core",   "query": "...", "limit": 20}},
    {{"type": "wikipedia", "query": "...", "lang": "en", "limit": 5}},
    {{"type": "wikipedia", "query": "...", "lang": "ru", "limit": 5}},
    {{"type": "arxiv",  "query": "...", "limit": 10}}
  ]
}}

Требования:
- query на английском для научных коллекторов (pubmed, arxiv, openalex,
  semantic_scholar, europe_pmc, biorxiv); русский — только для wikipedia (ru) и habr.
- Не повторяй один и тот же query для разных источников без необходимости.
- limit между 5 и 25.
"""

APPEND_SOURCES_SYSTEM: str = TOPIC_PLANNER_SYSTEM

APPEND_SOURCES_PROMPT: str = """Тема: «{topic_name}»
Уточнение: «{query}»

Добавь 20–30 новых источников для сбора материалов по этой теме.
Сфокусируйся на уточнении, если оно задано; иначе заполни пробелы в теме.

Доступные типы (только они): pubmed, core, openalex, semantic_scholar, arxiv,
europe_pmc, biorxiv, doaj, wikipedia, web, habr, github, huggingface, paperswithcode.
Не используй youtube — YouTube добавляется отдельно.

Формат ответа — ТОЛЬКО валидный JSON:
{{"sources": [
  {{"type": "pubmed", "query": "...", "limit": 10}},
  {{"type": "core", "query": "...", "limit": 20}},
  {{"type": "wikipedia", "query": "...", "lang": "en", "limit": 5}}
]}}

Требования:
- query на английском для научных коллекторов; русский — для wikipedia (ru) и habr.
- limit между 5 и 25; core до 100.
- Не выдумывай URL — для web только известные авторитетные сайты.
"""
