# health_rag_v6/app_core/config.py
# Single source for environment-driven settings used across the modular v5.1 app.

"""
app_core.config
===============

Centralised, typed access to environment variables. The goal is to avoid
scattered ``os.getenv`` calls across services and adapters: every env-driven
parameter is defined once here and reached through the ``get_settings()``
factory.

The package is named ``app_core`` (not ``core``) to avoid namespace collision
with ``health_knowledge_system/core`` shared by the legacy stack.

Public API
----------
- ``Settings`` — frozen dataclass with normalised values.
- ``get_settings()`` — process-wide singleton built from current environment.
- ``reload_settings()`` — re-read env (useful for tests that ``monkeypatch.setenv``).

Invariants
----------
- ``application_port`` is the only port v5.1 needs (single-port architecture).
- Paths are resolved to absolute ``pathlib.Path`` when the value is non-empty.
- Reading ``.env`` is the responsibility of ``server_v6`` / ``bootstrap`` —
  this module reads only ``os.environ``.

Adding a new setting
--------------------
1. Add a typed field to ``Settings``.
2. Read it via ``os.getenv`` in ``_build_settings()`` with a sensible default.
3. Cover it in ``tests/test_app_core_config.py``.

Example
-------
    from app_core.config import get_settings
    s = get_settings()
    print(s.application_port, s.application_version)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from version import APPLICATION_VERSION
except ImportError:
    from health_rag_v6.version import APPLICATION_VERSION


def _expand(path: str | None) -> Path | None:
    if not path:
        return None
    return Path(path).expanduser()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_str(name: str, default: str = "") -> str:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip() or default


@dataclass(frozen=True)
class Settings:
    """Frozen view of all environment-driven settings for the modular app."""

    application_version: str
    application_name: str
    application_port: int

    deepseek_api_key: str
    deepseek_base_url: str
    deepseek_model: str

    ollama_url: str
    embed_model: str

    rag_data_dir: Path | None
    chroma_dir: Path | None
    custom_topics_file: Path | None
    output_dir: Path | None

    obsidian_vault_path: Path | None
    obsidian_category: str

    telegram_bot_token: str

    # Retrieval-related knobs (used by PR-B retrieval_service).
    retrieval_min_chunks: int
    retrieval_max_distance: float
    retrieval_default_model: str
    retrieval_n_results: int
    retrieval_max_tokens: int
    retrieval_temperature: float

    # Raw, uppercase env snapshot (read-only) for diagnostics endpoints.
    raw: dict[str, str] = field(default_factory=dict)


def _build_settings() -> Settings:
    from app_core.data_paths import chroma_dir as resolve_chroma_dir
    from app_core.data_paths import custom_topics_path as resolve_custom_topics_path
    from app_core.data_paths import rag_data_dir as resolve_rag_data_dir

    base_dir = Path(__file__).resolve().parent.parent
    rag_data_dir = resolve_rag_data_dir()
    chroma_dir = resolve_chroma_dir()
    custom_topics_env = _expand(_env_str("CUSTOM_TOPICS_FILE"))
    custom_topics_file = custom_topics_env or resolve_custom_topics_path()
    output_dir = _expand(_env_str("OUTPUT_DIR", str(base_dir / "results")))
    obsidian_vault = _expand(_env_str("OBSIDIAN_VAULT_PATH"))

    try:
        max_dist = float(_env_str("RETRIEVAL_MAX_DISTANCE", "0.85"))
    except ValueError:
        max_dist = 0.85

    try:
        ret_temp = float(_env_str("RETRIEVAL_TEMPERATURE", "0.2"))
    except ValueError:
        ret_temp = 0.2

    return Settings(
        application_version=APPLICATION_VERSION,
        application_name=_env_str("AGENT_NAME", "HealthRAG"),
        application_port=_env_int("V6_PORT", 8006),
        deepseek_api_key=_env_str("DEEPSEEK_API_KEY"),
        deepseek_base_url=_env_str(
            "DEEPSEEK_BASE_URL",
            "https://api.deepseek.com/v1",
        ),
        deepseek_model=_env_str("DEEPSEEK_MODEL", "deepseek-chat"),
        ollama_url=_env_str("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        embed_model=_env_str("EMBED_MODEL", "bge-m3:latest"),
        rag_data_dir=rag_data_dir,
        chroma_dir=chroma_dir,
        custom_topics_file=custom_topics_file,
        output_dir=output_dir,
        obsidian_vault_path=obsidian_vault,
        obsidian_category=_env_str("OBSIDIAN_CATEGORY", "Health"),
        telegram_bot_token=_env_str("TELEGRAM_BOT_TOKEN"),
        retrieval_min_chunks=_env_int("RETRIEVAL_MIN_CHUNKS", 3),
        retrieval_max_distance=max_dist,
        retrieval_default_model=_env_str("RETRIEVAL_DEFAULT_MODEL", "qwen3.5:9b"),
        retrieval_n_results=_env_int("RETRIEVAL_N_RESULTS", 16),
        retrieval_max_tokens=_env_int("RETRIEVAL_MAX_TOKENS", 4096),
        retrieval_temperature=ret_temp,
        raw={k: v for k, v in os.environ.items() if k.isupper()},
    )


_CACHED: Settings | None = None


def get_settings() -> Settings:
    """Return the process-wide cached Settings instance."""
    global _CACHED
    if _CACHED is None:
        _CACHED = _build_settings()
    return _CACHED


def reload_settings() -> Settings:
    """Discard the cache and rebuild from current ``os.environ`` (test helper)."""
    global _CACHED
    _CACHED = _build_settings()
    return _CACHED
