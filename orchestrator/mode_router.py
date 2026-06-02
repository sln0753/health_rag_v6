# health_rag_v6/orchestrator/mode_router.py
# Cheap keyword/LLM classifier that picks "answer" vs "collect" vs "ingest" vs "tool" mode.

"""
orchestrator.mode_router
========================

Classifies a user utterance into one of four high-level intents so the
chat endpoint can short-circuit work:

- ``answer`` — straight RAG question (default).
- ``collect`` — "собери статьи", "обнови базу", "добавь источники".
- ``ingest`` — "загрузи pdf", "ingest transcriptions".
- ``tool`` — "статус", "темы" (planner can call ``get_status`` /
  ``list_topics`` directly without retrieval).

Strategy
--------
1. Cheap deterministic keyword pass first (works even when the LLM is
   unavailable).
2. Optional LLM fallback when nothing matches confidently — kept behind
   a flag so unit tests do not need an LLM.

The mode is advisory: the planner remains free to call any tool.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

_KEYWORDS = {
    "collect": [
        "собери", "собрать", "собирай", "обнови", "обновить", "обновляй",
        "добавь источник", "добавь статьи", "пополни базу", "найди статьи",
        "пополни", "обнови базу", "автономный сбор",
    ],
    "ingest": [
        "загрузи pdf", "ingest pdf", "загрузи транскрип", "ingest transcrip",
        "добавь pdf", "загрузить pdf", "загрузка pdf",
    ],
    "tool": [
        "статус", "status", "сколько чанков", "темы", "list_topics",
        "какие темы", "какие коллекции",
    ],
}


@dataclass(frozen=True)
class ModeDecision:
    mode: str  # "answer" | "collect" | "ingest" | "tool"
    confidence: str  # "high" | "low"
    matched: str = ""  # which keyword fired, if any
    via: str = "keyword"  # "keyword" | "llm" | "default"

    def to_dict(self) -> dict[str, str]:
        return {
            "mode": self.mode,
            "confidence": self.confidence,
            "matched": self.matched,
            "via": self.via,
        }


def classify_keyword(text: str) -> ModeDecision | None:
    """Pure keyword pass. Returns ``None`` if nothing matched."""
    if not text:
        return None
    lower = text.lower()
    for mode, kws in _KEYWORDS.items():
        for kw in kws:
            if kw in lower:
                return ModeDecision(mode=mode, confidence="high", matched=kw)
    return None


def classify_llm(text: str, *, classify_fn: Callable[[str, list[str]], str]) -> ModeDecision:
    """LLM-backed fallback. ``classify_fn`` must return one of the labels."""
    label = classify_fn(text, ["answer", "collect", "ingest", "tool"]).strip().lower()
    if label not in {"answer", "collect", "ingest", "tool"}:
        label = "answer"
    return ModeDecision(mode=label, confidence="low", via="llm")


def classify(
    text: str,
    *,
    classify_fn: Callable[[str, list[str]], str] | None = None,
) -> ModeDecision:
    """Combined keyword-first / optional LLM fallback classifier."""
    decision = classify_keyword(text)
    if decision is not None:
        return decision
    if classify_fn is not None:
        return classify_llm(text, classify_fn=classify_fn)
    return ModeDecision(mode="answer", confidence="low", via="default")
