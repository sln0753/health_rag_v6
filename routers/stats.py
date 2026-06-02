# health_rag_v6/routers/stats.py
# Dashboard auxiliary endpoints: /api/models, /api/save, /api/download.

"""
routers.stats
=============

Auxiliary endpoints used by several dashboard tabs:

- ``GET  /api/models`` — list Ollama models reachable via
  ``OLLAMA_URL`` (the legacy server queried Ollama's
  ``/api/tags``; we re-implement that).
- ``POST /api/save`` — save a content blob into the v6 results
  directory (legacy parity; v6 also has the richer ``/api/draft`` flow).
- ``GET  /api/download?path=…`` — stream a file from the v6 results
  directory back to the browser.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import requests
from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401


router = APIRouter(tags=["stats"])


def _results_dir() -> Path:
    out = os.getenv("OUTPUT_DIR") or os.getenv("RESULTS_DIR")
    if out:
        return Path(out).expanduser()
    return Path(__file__).resolve().parent.parent / "results"


def _allowed_download_roots() -> list[Path]:
    """Directories the browser may download from."""
    roots: list[Path] = []
    for candidate in (
        _results_dir(),
        Path(os.getenv("RAG_DATA_DIR", str(Path(__file__).resolve().parent.parent.parent / "data"))),
        Path(os.getenv("QUERY_SAVE_DIR") or os.getenv("RAG_SAVE_DIR") or ""),
        Path.home() / "Downloads",
        Path.home() / "Загрузки",
    ):
        raw = str(candidate).strip()
        if not raw:
            continue
        try:
            roots.append(candidate.expanduser().resolve())
        except OSError:
            continue
    return roots


def _resolve_download_path(raw: str) -> Path | None:
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = _results_dir() / raw
    try:
        resolved = p.resolve()
    except OSError:
        return None
    if not resolved.exists() or not resolved.is_file():
        return None
    for root in _allowed_download_roots():
        if resolved == root or root in resolved.parents:
            return resolved
    return None


def _cloud_models() -> list[str]:
    """Return the static list of cloud LLMs the legacy server exposed."""
    raw = os.getenv("V6_CLOUD_MODELS", "deepseek/deepseek-v4-flash,deepseek/deepseek-v4-pro")
    return [item.strip() for item in raw.split(",") if item.strip()]


@router.get("/api/models")
def list_models() -> dict[str, Any]:
    """Legacy-compatible model list — dashboard expects ``{local, cloud}``."""
    url = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    local: list[str] = []
    reachable = False
    error: str | None = None
    try:
        resp = requests.get(f"{url}/api/tags", timeout=5)
        resp.raise_for_status()
        payload = resp.json()
        reachable = True
    except Exception as exc:
        error = str(exc)
        payload = {"models": []}
    raw = payload.get("models") or []
    for entry in raw:
        if isinstance(entry, dict):
            n = entry.get("name") or entry.get("model")
            if n:
                local.append(n)
        elif isinstance(entry, str):
            local.append(entry)
    return {
        "local": local,
        "cloud": _cloud_models(),
        # Mirror v6-native fields for callers that already use them.
        "models": local,
        "ollama_reachable": reachable,
        "url": url,
        **({"error": error} if error else {}),
    }


class SaveRequest(BaseModel):
    content: str
    filename: Optional[str] = None
    topic: Optional[str] = None


@router.post("/api/save")
def save_blob(req: SaveRequest) -> dict[str, Any]:
    content = (req.content or "").strip()
    if not content:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "reason": "empty_content"},
        )
    from datetime import datetime

    out_dir = _results_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = req.filename or f"answer_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    safe_name = "".join(c for c in fname if c.isalnum() or c in {"_", "-", ".", " "}).strip()
    if not safe_name.endswith(".md"):
        safe_name = safe_name + ".md"
    target = out_dir / safe_name
    target.write_text(content, encoding="utf-8")
    return {
        "ok": True,
        "path": str(target),
        "filename": safe_name,
        "topic": req.topic,
        "bytes": len(content.encode("utf-8")),
    }


@router.get("/api/download")
def download_file(path: str):
    resolved = _resolve_download_path(path)
    if resolved is None:
        return JSONResponse(
            status_code=404,
            content={"ok": False, "reason": "not_found_or_outside_results"},
        )
    return FileResponse(str(resolved), filename=resolved.name)
