# health_rag_v6/bot/bot_v5_1.py
# Telegram bot (port of v5.1 agent_bot.py) — wiring only, all logic lives in formatters/v6_client.

"""
bot.bot_v5_1
============

Telegram front-end for the v5.1 modular server. Wiring only — all
testable logic lives in :mod:`bot.formatters` (string rendering) and
:mod:`bot.v6_client` (HTTP/SSE). The Telegram dependency is loaded
lazily so the rest of the codebase (tests, CLI, parity script) doesn't
need ``python-telegram-bot`` installed.

Run with::

    cd health_rag_v6
    python -m bot.bot_v5_1

Required env:

- ``TELEGRAM_BOT_TOKEN`` — bot token from @BotFather. Must differ from
  the production v5 bot to avoid double polling.
- ``V5_1_SERVER_URL`` (optional) — defaults to ``http://localhost:8006``.

Buttons
-------
- 📊 Статус — ``GET /api/status``
- 📚 Темы — ``GET /api/topics``
- 🗑️ Очистить — clears the agent_state of the current session
  (planner history) via ``POST /api/session/{id}/clear``.

Chat messages are streamed through ``POST /api/chat/stream`` and
rendered via :func:`bot.formatters.format_sse_event`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from pathlib import Path
from typing import Any

import bootstrap  # noqa: F401 — shared path

from bot.formatters import (
    format_sse_event,
    format_start_message,
    format_topics_message,
    split_message,
)
from bot.v6_client import V6Client

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# env helpers
# ──────────────────────────────────────────────────────────────────────────────


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
    except ImportError:
        return


def _bot_token() -> str:
    return (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()


def _agent_name() -> str:
    return os.getenv("AGENT_NAME", "Health RAG v5.1")


def _server_url() -> str:
    return os.getenv("V5_1_SERVER_URL", "http://localhost:8006").rstrip("/")


def _port() -> str:
    return os.getenv("V5_1_PORT", "8006")


def _obsidian_vault() -> str:
    return (os.getenv("OBSIDIAN_VAULT") or "").strip()


# ──────────────────────────────────────────────────────────────────────────────
# Lazy Telegram imports (loaded only by main())
# ──────────────────────────────────────────────────────────────────────────────


def _import_telegram() -> tuple[Any, Any, Any, Any, Any, Any, Any, Any]:
    """Import python-telegram-bot lazily; return a tuple of the names we use."""
    from telegram import KeyboardButton, ReplyKeyboardMarkup, Update  # type: ignore[import-not-found]
    from telegram.constants import ChatAction  # type: ignore[import-not-found]
    from telegram.ext import (  # type: ignore[import-not-found]
        Application,
        CommandHandler,
        ContextTypes,
        MessageHandler,
        filters,
    )

    return (
        KeyboardButton,
        ReplyKeyboardMarkup,
        Update,
        ChatAction,
        Application,
        CommandHandler,
        ContextTypes,
        MessageHandler,
        filters,  # noqa: ANN201 — tuple length mismatch is intentional below
    )  # type: ignore[return-value]


# ──────────────────────────────────────────────────────────────────────────────
# Bot handlers (only constructed inside main(); kept here for testability)
# ──────────────────────────────────────────────────────────────────────────────


def build_keyboard(KeyboardButton, ReplyKeyboardMarkup):
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("📊 Статус"), KeyboardButton("📚 Темы")],
            [KeyboardButton("🗑️ Очистить историю")],
        ],
        resize_keyboard=True,
    )


def main() -> int:  # pragma: no cover — wiring only
    """Boot the Telegram bot. Returns the exit code."""
    _load_dotenv()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s"
    )

    token = _bot_token()
    if not token:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN не задан. Получите токен у @BotFather, "
            "положите в health_rag_v6/.env и запустите снова."
        )

    (
        KeyboardButton,
        ReplyKeyboardMarkup,
        Update,
        ChatAction,
        Application,
        CommandHandler,
        ContextTypes,
        MessageHandler,
    ) = _import_telegram()[:-1]
    filters = _import_telegram()[-1]

    client = V6Client(base_url=_server_url())
    keyboard = build_keyboard(KeyboardButton, ReplyKeyboardMarkup)
    agent_name = _agent_name()
    obsidian_vault = _obsidian_vault()

    async def _send_safe(update: Any, text: str, reply_markup=None) -> None:
        for part in split_message(text):
            try:
                await update.message.reply_text(
                    part, parse_mode="Markdown", reply_markup=reply_markup
                )
            except Exception:
                await update.message.reply_text(part, reply_markup=reply_markup)

    async def cmd_start(update, context):
        try:
            status = client.fetch_status()
            username = (context.bot.username or "") if context.bot else ""
            await _send_safe(
                update,
                format_start_message(
                    status,
                    bot_username=username,
                    agent_name=agent_name,
                    port=_port(),
                    obsidian_vault=obsidian_vault,
                ),
                reply_markup=keyboard,
            )
        except Exception as exc:
            await update.message.reply_text(
                f"❌ Не удалось получить статус: {exc}",
                reply_markup=keyboard,
            )

    async def cmd_help(update, context):
        await _send_safe(
            update,
            f"*{agent_name}*\n\n"
            "Примеры:\n"
            "• собери статьи по магнию при вестибулярной мигрени\n"
            "• сделай RAG-запрос про митохондрии\n"
            "• подготовь черновик протокола и опубликуй\n",
            reply_markup=keyboard,
        )

    async def _keep_typing(update, stop: asyncio.Event):
        while not stop.is_set():
            try:
                await update.message.chat.send_action(ChatAction.TYPING)
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop.wait(), timeout=4.0)
            except asyncio.TimeoutError:
                continue

    async def handle_message(update, context):
        text = (update.message.text or "").strip()
        if not text:
            return
        if text == "📊 Статус":
            try:
                status = client.fetch_status()
                await _send_safe(update, format_start_message(status, agent_name=agent_name))
            except Exception as exc:
                await update.message.reply_text(f"❌ {exc}", reply_markup=keyboard)
            return
        if text == "📚 Темы":
            try:
                status = client.fetch_status()
                await _send_safe(update, format_topics_message(status))
            except Exception as exc:
                await update.message.reply_text(f"❌ {exc}", reply_markup=keyboard)
            return
        if text == "🗑️ Очистить историю":
            await update.message.reply_text(
                "Очистка истории через бота временно отключена в v5.1.",
                reply_markup=keyboard,
            )
            return

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        stop_typing = asyncio.Event()

        def producer():
            try:
                for event in client.stream_chat(text):
                    loop.call_soon_threadsafe(queue.put_nowait, event)
            except Exception as exc:
                loop.call_soon_threadsafe(
                    queue.put_nowait, {"type": "error", "error": str(exc)}
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        threading.Thread(target=producer, daemon=True).start()
        typing_task = asyncio.create_task(_keep_typing(update, stop_typing))
        await update.message.reply_text("📩 Запрос принят, начинаю планировать…")
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                msg, kind = format_sse_event(event)
                if kind == "ignore" or not msg:
                    continue
                if kind == "answer":
                    await _send_safe(update, msg, reply_markup=keyboard)
                    break
                if kind == "error":
                    await update.message.reply_text(msg, reply_markup=keyboard)
                    break
                try:
                    await update.message.reply_text(msg, parse_mode="Markdown")
                except Exception:
                    await update.message.reply_text(msg)
        finally:
            stop_typing.set()
            typing_task.cancel()

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("HealthRAG-v5.1 bot polling against %s", _server_url())
    app.run_polling(drop_pending_updates=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
