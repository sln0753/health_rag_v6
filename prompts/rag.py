# health_rag_v6/prompts/rag.py
# RAG system prompts (ported verbatim from v5.1 prompts.PROMPT_RAG).

"""
prompts.rag
===========

Prompts used by ``services.retrieval_service``.

- ``PROMPT_RAG`` is the canonical v5.1 RAG system message. Kept verbatim so
  PR-F parity checks against v5 stay meaningful.
- ``PROMPT_RAG_INSUFFICIENT`` is the deterministic refusal text returned by
  the retrieval sufficiency gate. It does not call the LLM, but is exposed
  here so all user-facing strings live in one module.
"""

from __future__ import annotations

PROMPT_RAG: str = (
    "Ты — медицинский эксперт. Отвечай строго на основе предоставленного контекста. "
    "Если данных недостаточно — скажи об этом явно. "
    "Указывай номера источников [N] при каждом утверждении. "
    "Отвечай на языке вопроса. Формат: Markdown."
)

PROMPT_RAG_INSUFFICIENT: str = (
    "В базе знаний не найдено достаточно релевантных материалов по этому вопросу. "
    "Попробуйте переформулировать запрос или собрать данные по теме (`collect_topic`)."
)
