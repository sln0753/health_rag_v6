# health_rag_v6/adapters/draft_store.py
# Filesystem-backed Draft store (one JSON file per draft + index).

"""
adapters.draft_store
====================

Minimal persistence layer for the publish FSM. Each draft lives at::

    <DRAFT_STORE_DIR>/<draft_id>.json

The store is intentionally file-system based so:

- The data survives process restarts without an extra DB.
- Drafts can be inspected with ``cat`` or grep'd by tests.
- Test isolation is trivial: point ``DRAFT_STORE_DIR`` at ``tmp_path``.

Resolution order for the storage root:

1. Explicit ``DRAFT_STORE_DIR`` env variable.
2. ``RAG_DATA_DIR / drafts`` (default: ``health_knowledge_system/data/drafts``).

The store is a thin facade — locking, concurrency, multi-user features
are out of scope for v5.1.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterable

import bootstrap  # noqa: F401 — shared path

from models.draft import Draft


def _default_root() -> Path:
    explicit = os.getenv("DRAFT_STORE_DIR", "").strip()
    if explicit:
        return Path(explicit)
    base = os.getenv("RAG_DATA_DIR", "").strip()
    if base:
        return Path(base) / "drafts"
    return Path(__file__).resolve().parent.parent.parent / "data" / "drafts"


class DraftStore:
    """Tiny JSON-on-disk store for :class:`models.draft.Draft`."""

    def __init__(self, root: Path | str | None = None):
        self._root = Path(root) if root is not None else _default_root()

    @property
    def root(self) -> Path:
        return self._root

    def _path_for(self, draft_id: str) -> Path:
        return self._root / f"{draft_id}.json"

    def save(self, draft: Draft) -> Path:
        """Write the draft as JSON. Returns the file path."""
        self._root.mkdir(parents=True, exist_ok=True)
        path = self._path_for(draft.id)
        payload = draft.to_dict()
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def load(self, draft_id: str) -> Draft | None:
        path = self._path_for(draft_id)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        return Draft.from_dict(data)

    def exists(self, draft_id: str) -> bool:
        return self._path_for(draft_id).exists()

    def list(self, *, state: str | None = None) -> Iterable[Draft]:
        if not self._root.exists():
            return []
        items: list[Draft] = []
        for path in sorted(self._root.glob("*.json")):
            try:
                draft = Draft.from_dict(json.loads(path.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError):
                continue
            if state and draft.state != state:
                continue
            items.append(draft)
        return items

    def delete(self, draft_id: str) -> bool:
        path = self._path_for(draft_id)
        if not path.exists():
            return False
        path.unlink()
        return True


_default_store: DraftStore | None = None


def get_default_store() -> DraftStore:
    """Return the process-wide default store (lazy init)."""
    global _default_store
    if _default_store is None:
        _default_store = DraftStore()
    return _default_store


def reset_default_store() -> None:
    """Test helper: drop the cached default store so env changes take effect."""
    global _default_store
    _default_store = None


__all__ = ["DraftStore", "get_default_store", "reset_default_store"]
