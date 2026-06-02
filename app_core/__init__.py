# health_rag_v6/app_core/__init__.py
# Application-side core package: configuration and low-level helpers for v5.1.
#
# Named ``app_core`` rather than ``core`` to avoid namespace collision with the
# shared ``health_knowledge_system/core`` package (which the shared knowledge
# stack imports unconditionally via ``from core.config import CHROMA_DIR``).

from .config import Settings, get_settings, reload_settings  # noqa: F401

__all__ = ["Settings", "get_settings", "reload_settings"]
