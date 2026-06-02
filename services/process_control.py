# health_rag_v6/services/process_control.py
# Telegram bot start/stop from the dashboard.

"""
services.process_control
========================

Subprocess management for the modular v6 Telegram bot. Mirrors the
legacy ``api/server.py:/api/telegram/*`` endpoints but spawns
``health_rag_v6/bot/bot_v5_1.py`` (PR-F) instead of the v5.1 flat bot.

The user explicitly requested to reuse the v5.1 ``TELEGRAM_BOT_TOKEN``
— that is the operator's responsibility (set in
``health_rag_v6/.env``). This service does not validate the token; it
only starts the bot process.

Public surface
--------------
- :func:`start_bot` — spawn the bot subprocess if not already running.
- :func:`stop_bot` — send SIGTERM to the running bot process.
- :func:`bot_status` — running/stopped + PID for the dashboard UI.
- :func:`send_file` — send a markdown file via the Telegram Bot API
  without spawning the bot. Mirrors ``/api/telegram/send_file``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import bootstrap  # noqa: F401


_LOCK = threading.RLock()
_PROCESS: subprocess.Popen | None = None


def _bot_script() -> Path:
    base = Path(__file__).resolve().parent.parent
    return base / "bot" / "bot_v5_1.py"


def _process_running(proc: subprocess.Popen | None) -> bool:
    return bool(proc and proc.poll() is None)


def bot_status() -> dict[str, Any]:
    with _LOCK:
        running = _process_running(_PROCESS)
        pid = _PROCESS.pid if running else None
    return {
        "status": "running" if running else "stopped",
        "pid": pid,
    }


def start_bot(*, python: str | None = None) -> dict[str, Any]:
    """Spawn the modular bot. Returns ``{ok, status, pid|error}``."""
    global _PROCESS
    with _LOCK:
        if _process_running(_PROCESS):
            return {
                "ok": False,
                "reason": "already_running",
                "pid": _PROCESS.pid if _PROCESS else None,
            }
        script = _bot_script()
        if not script.exists():
            return {"ok": False, "reason": "bot_script_missing", "path": str(script)}
        interpreter = python or sys.executable
        try:
            _PROCESS = subprocess.Popen(
                [interpreter, str(script)],
                cwd=str(script.parent.parent),
            )
        except Exception as exc:
            _PROCESS = None
            return {"ok": False, "reason": "spawn_failed", "error": str(exc)}
        return {"ok": True, "status": "started", "pid": _PROCESS.pid}


def stop_bot() -> dict[str, Any]:
    global _PROCESS
    with _LOCK:
        if not _process_running(_PROCESS):
            _PROCESS = None
            return {"ok": False, "reason": "not_running"}
        try:
            _PROCESS.terminate()
        except Exception as exc:
            return {"ok": False, "reason": "terminate_failed", "error": str(exc)}
        _PROCESS = None
        return {"ok": True, "status": "stopped"}


def send_file(*, path: str, caption: str | None = None) -> dict[str, Any]:
    """Send a Markdown/PDF file to the configured Telegram chat."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token:
        return {"ok": False, "reason": "telegram_token_missing"}
    if not chat_id:
        return {"ok": False, "reason": "telegram_chat_missing"}
    target = Path(path).expanduser()
    if not target.exists() or not target.is_file():
        return {"ok": False, "reason": "file_not_found", "path": str(target)}

    try:
        import httpx
    except ImportError:
        return {"ok": False, "reason": "httpx_missing"}

    url = f"https://api.telegram.org/bot{token}/sendDocument"
    caption_value = caption or target.name
    try:
        with httpx.Client(timeout=30.0) as client:
            with open(target, "rb") as fh:
                resp = client.post(
                    url,
                    data={"chat_id": chat_id, "caption": caption_value},
                    files={"document": (target.name, fh, "application/octet-stream")},
                )
        try:
            data = resp.json()
        except Exception:
            data = {"ok": False, "raw": resp.text}
        if data.get("ok"):
            return {"ok": True, "status": "sent", "file": target.name}
        return {
            "ok": False,
            "reason": "telegram_error",
            "error": data.get("description") or str(data),
        }
    except Exception as exc:
        return {"ok": False, "reason": "request_failed", "error": str(exc)}


def reset_for_tests() -> None:
    """Drop the cached subprocess handle; tests use this between cases."""
    global _PROCESS
    with _LOCK:
        if _process_running(_PROCESS):
            try:
                _PROCESS.terminate()
            except Exception:
                pass
        _PROCESS = None


__all__ = [
    "bot_status",
    "reset_for_tests",
    "send_file",
    "start_bot",
    "stop_bot",
]
