# health_rag_v6/bot/formatters.py
# Pure-string formatters for the Telegram bot (no telegram dependency).

"""
bot.formatters
==============

Pure functions that turn ``/api/status`` payloads + SSE events into the
Markdown strings the Telegram bot sends. Split out of ``bot_v5_1.py`` so
unit tests can exercise the rendering without importing
``python-telegram-bot`` (which is optional and not installed in CI).

Public surface
--------------
- :func:`format_start_message` — `/start` payload from ``GET /api/status``.
- :func:`format_topics_message` — `/topics` keyboard button.
- :func:`format_sse_event` — convert one planner SSE event into a
  short user-facing string and a ``kind`` tag (``status`` / ``tool`` /
  ``answer`` / ``error`` / ``ignore``).
- :func:`split_message` — Telegram message size guard (max 4000 chars).
"""

from __future__ import annotations

from typing import Any

_TYPING_HINTS: dict[str, str] = {
    "collect_articles": "сбор статей (источники v4)…",
    "collect_youtube": "YouTube + Whisper…",
    "collect_topic_autonomous": "автономный план + сбор…",
    "ingest_pdf": "PDF…",
    "ingest_transcriptions": "транскрипции…",
    "query_rag": "RAG-ответ…",
    "improve_text": "редактура с защитой цитат…",
    "save_draft": "сохранение черновика…",
    "mark_reviewed": "отметка reviewed…",
    "publish_note": "публикация canonical…",
    "export_pdf": "PDF…",
}


def split_message(text: str, *, max_len: int = 4000) -> list[str]:
    """Split a long markdown message into Telegram-friendly chunks."""
    text = text or ""
    if len(text) <= max_len:
        return [text]
    parts: list[str] = []
    rest = text
    while rest:
        if len(rest) <= max_len:
            parts.append(rest)
            break
        cut = rest.rfind("\n", 0, max_len)
        if cut == -1:
            cut = max_len
        parts.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    return parts


def format_start_message(
    status_payload: dict[str, Any],
    *,
    bot_username: str = "",
    agent_name: str = "Health RAG v5.1",
    port: int | str = 8006,
    obsidian_vault: str = "",
) -> str:
    """Render the `/start` greeting from a `GET /api/status` payload."""
    v6 = status_payload.get("v6") or {}
    inner_status = status_payload.get("status") or {}
    application_version = status_payload.get("application_version") or "?"

    db_chunks = (
        inner_status.get("db_chunks")
        or inner_status.get("total_chunks")
        or 0
    )
    topics_names = inner_status.get("topics_names") or {}
    topics_count = inner_status.get("topics_defined") or len(topics_names)

    bot_label = f"@{bot_username}" if bot_username else "v5.1 bot"
    lines = [
        f"*{agent_name}* (v{application_version})",
        f"🤖 Telegram: `{bot_label}` · HTTP `:{v6.get('port', port)}`",
        "_Single-port modular release (ADR-002)_",
        "",
        "📊 *Система:*",
        f"• Чанков в базе: {db_chunks:,}".replace(",", " "),
        f"• Тем в системе: {topics_count}",
    ]
    tools = v6.get("tools") or []
    if tools:
        lines.append(f"• Инструментов агента: {len(tools)}")

    if obsidian_vault:
        lines.extend(["", f"📁 Obsidian: `{obsidian_vault}`"])

    if isinstance(topics_names, dict) and topics_names:
        lines.extend(["", "📚 *Темы в базе:*"])
        for key, name in sorted(topics_names.items()):
            if key == "(без темы)":
                continue
            lines.append(f"• `{key}`: {name}")

    lines.extend([
        "",
        "Пиши запрос — RAG / сбор / редактура. "
        "Длинные операции стримятся через `/api/chat/stream`.",
    ])
    return "\n".join(lines)


def format_topics_message(status_payload: dict[str, Any]) -> str:
    """Build a topic list message with chunk counts."""
    inner = status_payload.get("status") or {}
    topics_names = inner.get("topics_names") or {}
    topics_stats = inner.get("topics") or {}
    if not topics_names:
        return "Темы не найдены."
    lines = ["📚 *Темы в базе:*"]
    for key, name in sorted(topics_names.items()):
        cnt = topics_stats.get(key, 0) if isinstance(topics_stats, dict) else 0
        suffix = f" — {cnt:,} чанков".replace(",", " ") if cnt else ""
        lines.append(f"• `{key}`: {name}{suffix}")
    return "\n".join(lines)


def format_sse_event(event: dict[str, Any]) -> tuple[str, str]:
    """Map one planner SSE event to ``(text, kind)``.

    ``kind`` is one of ``"status" | "tool" | "answer" | "error" | "ignore"``.
    Use ``ignore`` when nothing should be shown.
    """
    etype = event.get("type")
    if etype == "mode":
        mode = event.get("mode", "answer")
        if mode == "answer":
            return ("", "ignore")
        return (f"🎯 режим: *{mode}*", "status")

    if etype == "step":
        names = event.get("tool_calls") or []
        if not names:
            return ("", "ignore")
        joined = ", ".join(names)
        return (f"🔧 шаг {event.get('index', 0)}: вызываю `{joined}`", "tool")

    if etype == "tool":
        name = event.get("name", "?")
        ok = event.get("ok")
        hint = _TYPING_HINTS.get(name, "выполняется…")
        if ok is True:
            preview = (event.get("text_preview") or "").splitlines()[0][:120]
            text = f"✅ *{name}* — {hint}"
            if preview:
                text += f"\n`{preview}`"
            return (text, "tool")
        code = event.get("error_code") or "error"
        return (f"⚠️ *{name}* — {code}", "tool")

    if etype == "final":
        answer = event.get("answer") or "Пустой ответ."
        return (answer, "answer")

    if etype == "error":
        return (f"❌ {event.get('error') or 'ошибка планировщика'}", "error")

    if etype == "start":
        return ("📩 Запрос принят, начинаю планировать…", "status")

    return ("", "ignore")


__all__ = [
    "format_sse_event",
    "format_start_message",
    "format_topics_message",
    "split_message",
]
