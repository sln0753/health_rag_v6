# health_rag_v6/tests/conftest.py
# Pytest bootstrap for v6 tests.

import sys
from pathlib import Path

V6_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V6_DIR))

import bootstrap  # noqa: E402, F401
