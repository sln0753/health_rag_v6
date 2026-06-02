# health_rag_v6/bootstrap.py
# Import path bootstrap: всё необходимое теперь внутри health_rag_v6/.

"""
bootstrap
=========

Добавляет ``V6_DIR`` (папку health_rag_v6/) в ``sys.path``.

Все пакеты — ``collectors``, ``agents``, ``knowledge_base``, ``core``,
``query_rag``, ``app_core``, ``orchestrator``, ``services`` и т.д. —
теперь живут внутри health_rag_v6/ и доступны напрямую.

Данные (ChromaDB, ``custom_topics.json``) — ``RAG_DATA_DIR`` (по умолчанию ``./data``).
Каталог тем: ``${RAG_DATA_DIR}/custom_topics.json`` — см. ``app_core.data_paths``.

Импортировать **один раз** в самом начале: ``server_v6.py``, ``tests/conftest.py``.
Идемпотентен.
"""

from __future__ import annotations

import sys
from pathlib import Path

V6_DIR = Path(__file__).resolve().parent

if str(V6_DIR) not in sys.path:
    sys.path.insert(0, str(V6_DIR))
