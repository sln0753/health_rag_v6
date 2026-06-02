# health_rag_v6/services/chat_service.py
# POST /api/chat handler: session bookkeeping + vector RAG via retrieval_service.

"""
services.chat_service
=====================

Handles the synchronous ``POST /api/chat`` endpoint:

1. Validate the message.
2. Resolve (or create) the session record.
3. Append the user turn to ``record.messages``.
4. Run ``services.retrieval_service.answer`` (vector RAG, sufficiency-gated).
5. Persist the assistant turn and return a stable JSON envelope.

Return codes
------------
- ``200`` — assistant answer present (``sufficient = True``).
- ``200`` (``code = "retrieval_insufficient"``) — refusal text returned;
  the planner / UI can decide whether to expand the query. Note: PR-B keeps
  this 200 (rather than 422) so the existing UI keeps flowing; the structured
  ``sufficient: false`` + ``reason`` are the gate signal.
- ``400`` — empty message.
- ``404`` — unknown session id.
- ``500`` — unexpected retrieval failure (e.g. Chroma down).

The streaming variant (``POST /api/chat/stream``) lands in PR-C.
"""

from __future__ import annotations

import logging
from typing import Callable

from orchestration.session_store import session_store
from services.retrieval_service import AnswerResult, answer as default_answer

logger = logging.getLogger(__name__)

AnswerFn = Callable[..., AnswerResult]


def handle_chat(
    message: str,
    session_id: str | None,
    *,
    topics: list[str] | None = None,
    answer_fn: AnswerFn | None = None,
) -> tuple[int, dict]:
    """Return ``(http_status, json_body)``; no FastAPI ``detail`` wrapper."""
    text = (message or "").strip()
    if not text:
        return 400, {
            "error": "message_required",
            "code": "message_required",
            "message": "Поле message обязательно и не может быть пустым.",
        }

    session_created = False
    sid = (session_id or "").strip() if session_id is not None else ""

    if not sid:
        record = session_store.create(client="http")
        session_created = True
    else:
        record = session_store.get(sid)
        if not record:
            return 404, {
                "error": "session_not_found",
                "code": "session_not_found",
                "message": "Сессия не найдена.",
                "session_id": session_id,
            }

    record.messages.append({"role": "user", "content": text})
    session_store.touch(record)

    run_answer = answer_fn or default_answer
    try:
        result = run_answer(text, topics=topics or None) if not answer_fn else run_answer(text)
    except Exception as exc:
        logger.exception("retrieval failed for session %s", record.session_id)
        return 500, {
            "error": "retrieval_failed",
            "code": "retrieval_failed",
            "message": str(exc),
            "session_id": record.session_id,
            "session_created": session_created,
            "updated_at": record.updated_at,
            "messages_count": len(record.messages),
        }

    assistant_text = result.text
    assistant_message = {
        "role": "assistant",
        "content": assistant_text,
        "sufficient": result.sufficient,
        "reason": result.reason,
        "citations": [c.to_dict() for c in result.citations],
        "model": result.model,
    }
    record.messages.append(assistant_message)
    session_store.touch(record)

    body = {
        "session_id": record.session_id,
        "session_created": session_created,
        "updated_at": record.updated_at,
        "messages_count": len(record.messages),
        "text": assistant_text,
        "sufficient": result.sufficient,
        "reason": result.reason,
        "citations": [c.to_dict() for c in result.citations],
        "provenance": result.provenance.to_dict(),
        "trace": result.trace.to_dict(),
        "elapsed_ms": result.elapsed_ms,
        "model": result.model,
    }
    if not result.sufficient:
        body["code"] = "retrieval_insufficient"

    return 200, body
