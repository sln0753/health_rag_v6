# health_rag_v6/services/status_service.py
# System status for /api/status and health checks.

import os
import time
from datetime import datetime

import requests

from adapters import status_adapter


def check_ollama(timeout: float = 5.0) -> dict:
    url = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    embed_model = os.getenv("EMBED_MODEL", "bge-m3:latest")
    try:
        r = requests.get(f"{url}/api/tags", timeout=timeout)
        r.raise_for_status()
        return {"reachable": True, "url": url, "embed_model": embed_model}
    except Exception as e:
        return {
            "reachable": False,
            "url": url,
            "embed_model": embed_model,
            "error": str(e),
        }


def get_topics_info() -> dict:
    catalog = status_adapter.load_topics_catalog()
    paths = [str(p) for p in status_adapter.topics_catalog_paths()]
    return {
        "defined": len(catalog),
        "catalog_paths": paths,
        "names": status_adapter.topics_names_from_catalog(),
    }


def _job_status_label(slot_name: str) -> str:
    """Map JobSlot status to the legacy dashboard label (idle | running)."""
    try:
        from services.job_runner import get_runner

        status = get_runner().status(slot_name).get("status", "idle")
    except Exception:
        return "idle"
    if status in {"running", "stopping"}:
        return "running"
    return "idle"


def _telegram_status() -> str:
    try:
        from services import process_control

        return process_control.bot_status().get("status", "stopped")
    except Exception:
        return "stopped"


def _get_status_impl() -> dict:
    from services import topics_admin_service

    topics_admin_service.sync_chroma_topics_to_catalog()
    stats = status_adapter.chroma_full_stats()
    topics_names = status_adapter.topics_names_from_catalog()
    chroma_error = stats.get("error")
    base = {
        "db_chunks": int(stats.get("db_chunks") or 0),
        "topics": dict(stats.get("topics") or {}),
        "topics_docs": dict(stats.get("topics_docs") or {}),
        "topics_fulltext": dict(stats.get("topics_fulltext") or {}),
        "topics_abstracts": dict(stats.get("topics_abstracts") or {}),
        "topics_images": dict(stats.get("topics_images") or {}),
        "topics_names": topics_names,
        "topics_defined": len(status_adapter.load_topics_catalog()),
        "chroma_dir": status_adapter.chroma_dir(),
        "mode": "shared_vector_store",
        "collect": _job_status_label("collect"),
        "query": _job_status_label("query"),
        "youtube": _job_status_label("youtube"),
        "transcribe": _job_status_label("transcribe"),
        "graph": _job_status_label("graph"),
        "iterative": _job_status_label("iterative"),
        "telegram": _telegram_status(),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "ts": time.time(),
    }
    if chroma_error:
        return {**base, "server_ok": False, "error": chroma_error}
    return {**base, "server_ok": True}


def get_status() -> dict:
    from orchestrator.tool_registry import execute

    result = execute("get_status", {})
    if not result.ok:
        return {
            "server_ok": False,
            "error": result.text,
            "error_code": result.error_code,
            "mode": "shared_vector_store",
        }
    return result.data


def build_health_payload(app_name: str, version: str, port: int) -> dict:
    total, _, chroma_error = status_adapter.chroma_chunk_count()
    ollama = check_ollama()
    topics = get_topics_info()
    chroma_ok = chroma_error is None

    return {
        "app": {
            "name": app_name,
            "version": version,
            "status": "ok" if chroma_ok else "degraded",
        },
        "chroma": {
            "reachable": chroma_ok,
            "db_chunks": total,
            "chroma_dir": status_adapter.chroma_dir(),
            **({"error": chroma_error} if chroma_error else {}),
        },
        "ollama": ollama,
        "topics": {
            "defined": topics["defined"],
            "catalog_paths": topics["catalog_paths"],
        },
        "port": port,
    }
