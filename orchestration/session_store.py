# health_rag_v6/orchestration/session_store.py
# In-memory session store with thread-safe access.

import threading
import uuid
from datetime import datetime, timezone

from orchestration.state import AgentState, SessionRecord

_store: dict[str, SessionRecord] = {}
_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class SessionStore:
    """CRUD for v6 chat sessions."""

    def create(self, client: str = "http") -> SessionRecord:
        session_id = str(uuid.uuid4())
        now = _now_iso()
        record = SessionRecord(
            session_id=session_id,
            created_at=now,
            updated_at=now,
            messages=[],
            agent_state=AgentState(),
        )
        with _lock:
            _store[session_id] = record
        return record

    def get(self, session_id: str) -> SessionRecord | None:
        with _lock:
            return _store.get(session_id)

    def get_or_create(self, session_id: str | None, client: str = "http") -> SessionRecord:
        if session_id:
            existing = self.get(session_id)
            if existing:
                return existing
        return self.create(client=client)

    def clear(self, session_id: str) -> bool:
        with _lock:
            if session_id not in _store:
                return False
            record = _store[session_id]
            record.messages = []
            record.agent_state = AgentState()
            record.updated_at = _now_iso()
            return True

    def delete(self, session_id: str) -> bool:
        with _lock:
            return _store.pop(session_id, None) is not None

    def touch(self, record: SessionRecord) -> None:
        record.updated_at = _now_iso()
        with _lock:
            _store[record.session_id] = record

    def list_ids(self) -> list[str]:
        with _lock:
            return list(_store.keys())


session_store = SessionStore()
