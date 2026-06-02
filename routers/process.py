# health_rag_v6/routers/process.py
# Dashboard "Telegram" tab — start/stop the modular v6 bot subprocess.

"""
routers.process
===============

Endpoints for the dashboard "Telegram" tab. Wraps
:mod:`services.process_control` which spawns
``health_rag_v6/bot/bot_v5_1.py`` and uses the user's pre-existing
``TELEGRAM_BOT_TOKEN`` from ``.env`` (per user instructions for the
sequential cutover from v5.1 to v6 bot).
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from services import process_control


router = APIRouter(tags=["process"])


class SendFileRequest(BaseModel):
    path: str
    caption: Optional[str] = None


@router.post("/api/telegram/start")
def telegram_start():
    result = process_control.start_bot()
    if result.get("ok"):
        return result
    if result.get("reason") == "already_running":
        return JSONResponse(status_code=409, content=result)
    if result.get("reason") == "bot_script_missing":
        return JSONResponse(status_code=404, content=result)
    return JSONResponse(status_code=500, content=result)


@router.post("/api/telegram/stop")
def telegram_stop():
    result = process_control.stop_bot()
    if result.get("ok"):
        return result
    if result.get("reason") == "not_running":
        return JSONResponse(status_code=404, content=result)
    return JSONResponse(status_code=500, content=result)


@router.get("/api/telegram/status")
def telegram_status() -> dict[str, Any]:
    return process_control.bot_status()


@router.post("/api/telegram/send_file")
def telegram_send_file(req: SendFileRequest):
    result = process_control.send_file(path=req.path, caption=req.caption)
    if result.get("ok"):
        return result
    reason = result.get("reason") or ""
    code = 400
    if reason == "file_not_found":
        code = 404
    elif reason in {"telegram_token_missing", "telegram_chat_missing", "httpx_missing"}:
        code = 400
    elif reason in {"telegram_error", "request_failed"}:
        code = 502
    return JSONResponse(status_code=code, content=result)
