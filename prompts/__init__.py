# health_rag_v6/prompts/__init__.py
# Versioned prompt strings used by services (RAG, editor, planner, …).

from .editor import PROMPT_EDITOR, PROMPT_EDITOR_STRICT_CITATIONS
from .rag import PROMPT_RAG, PROMPT_RAG_INSUFFICIENT
from .system import SYSTEM_PROMPT
from .topic_planner import TOPIC_PLANNER_PROMPT, TOPIC_PLANNER_SYSTEM

__all__ = [
    "PROMPT_EDITOR",
    "PROMPT_EDITOR_STRICT_CITATIONS",
    "PROMPT_RAG",
    "PROMPT_RAG_INSUFFICIENT",
    "SYSTEM_PROMPT",
    "TOPIC_PLANNER_PROMPT",
    "TOPIC_PLANNER_SYSTEM",
]
