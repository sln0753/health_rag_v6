# health_rag_v6/app_core/data_paths.py
# Canonical paths for RAG data (ChromaDB, custom_topics.json) — always under RAG_DATA_DIR.

"""
app_core.data_paths
===================

Single place for ``RAG_DATA_DIR`` and ``data/custom_topics.json``.
Default layout (see ``start_v6.sh``): ``./data`` at the repository root.
"""

from __future__ import annotations

import os
from pathlib import Path


def v6_base_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def default_rag_data_dir() -> Path:
    return v6_base_dir() / "data"


def rag_data_dir() -> Path:
    raw = os.getenv("RAG_DATA_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    return default_rag_data_dir()


def custom_topics_path() -> Path:
    for name in ("CUSTOM_TOPICS_FILE", "TOPICS_FILE"):
        raw = os.getenv(name, "").strip()
        if raw:
            return Path(raw).expanduser()
    return rag_data_dir() / "custom_topics.json"


def chroma_dir() -> Path:
    return rag_data_dir() / "chroma_db"
