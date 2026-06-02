# health_rag_v6/services/export_service.py
# Save RAG query answers to disk (+ optional Obsidian vault copy).

"""
services.export_service
=======================

Legacy parity for the dashboard "Сохранить" checkbox on the Query tab:
writes the answer text to ``~/Downloads/rag_*.txt`` (override via
``QUERY_SAVE_DIR``). An optional Obsidian markdown copy is written only
when ``obsidian=True`` or ``QUERY_SAVE_OBSIDIAN=1``.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any


def _local_save_dir() -> Path:
    """Where RAG answers are saved on disk (default: user Downloads)."""
    override = (os.getenv("QUERY_SAVE_DIR") or os.getenv("RAG_SAVE_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    home = Path.home()
    for name in ("Downloads", "Загрузки"):
        candidate = home / name
        if candidate.is_dir():
            return candidate
    return home / "Downloads"


def _obsidian_vault() -> Path | None:
    raw = (os.getenv("OBSIDIAN_VAULT") or os.getenv("OBSIDIAN_VAULT_PATH") or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path if path.exists() else None


def _obsidian_category() -> str:
    return (os.getenv("OBSIDIAN_CATEGORY") or "Health/RAG").strip() or "Health/RAG"


def _obsidian_enabled(explicit: bool | None) -> bool:
    if explicit is not None:
        return explicit
    return (os.getenv("QUERY_SAVE_OBSIDIAN") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def save_query_result(
    text: str,
    *,
    query: str,
    topic: str = "",
    fmt: str = "detailed",
    hippo: bool = False,
    obsidian: bool | None = None,
) -> dict[str, Any]:
    """Persist a RAG answer locally and optionally into Obsidian.

    Returns ``{saved_path, saved_name, obsidian_path, ok, errors}``.
    """
    content = (text or "").strip()
    if not content:
        return {
            "ok": False,
            "saved_path": None,
            "saved_name": None,
            "obsidian_path": None,
            "errors": ["empty_text"],
        }

    errors: list[str] = []
    safe_name = re.sub(r"[^\w\-]", "_", query[:40]).strip("_") or "rag_answer"
    mode_suffix = "_hippo" if hippo else ""
    fmt_suffix = f"_{fmt}" if fmt != "detailed" else ""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"rag_{safe_name}{mode_suffix}{fmt_suffix}_{ts}.txt"

    out_dir = _local_save_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / filename
    try:
        out_path.write_text(content, encoding="utf-8")
    except OSError as exc:
        return {
            "ok": False,
            "saved_path": None,
            "saved_name": None,
            "obsidian_path": None,
            "errors": [str(exc)],
        }

    obsidian_path: str | None = None
    vault = _obsidian_vault()
    if vault and _obsidian_enabled(obsidian):
        try:
            parts = [p for p in _obsidian_category().split("/") if p]
            if topic:
                parts.append(topic)
            folder = vault.joinpath(*parts)
            folder.mkdir(parents=True, exist_ok=True)
            obs_name = f"{datetime.now().strftime('%Y-%m-%d_%H%M')}_{safe_name}.md"
            obs_file = folder / obs_name
            frontmatter = (
                f"---\n"
                f"date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                f"topic: {topic or 'general'}\n"
                f"category: {_obsidian_category()}\n"
                f"tags: [rag, health, health-rag-v6]\n"
                f"---\n\n"
            )
            body = frontmatter
            if query:
                body += f"## Запрос\n{query}\n\n## Ответ\n"
            body += content
            obs_file.write_text(body, encoding="utf-8")
            obsidian_path = str(obs_file.relative_to(vault))
        except OSError as exc:
            errors.append(f"obsidian: {exc}")
    elif os.getenv("OBSIDIAN_VAULT") or os.getenv("OBSIDIAN_VAULT_PATH"):
        errors.append("obsidian_vault_not_found")

    return {
        "ok": True,
        "saved_path": str(out_path),
        "saved_name": filename,
        "obsidian_path": obsidian_path,
        "errors": errors,
    }


__all__ = ["save_query_result", "local_save_dir"]


def local_save_dir() -> Path:
    """Public accessor for tests and download allowlist."""
    return _local_save_dir()
