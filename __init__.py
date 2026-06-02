# health_rag_v6/__init__.py
# Package marker; re-exports APPLICATION_VERSION as ``__version__``.

"""
Health RAG modular application (v5.1) shipped from the ``health_rag_v6/``
directory. See ``V5_1_AUDIT_AND_PLAN.md`` for architecture and roadmap.
"""

from .version import APPLICATION_VERSION as __version__  # noqa: F401
from .version import APPLICATION_VERSION, MODULE_PATH_NAME  # noqa: F401

__all__ = ["APPLICATION_VERSION", "MODULE_PATH_NAME", "__version__"]
