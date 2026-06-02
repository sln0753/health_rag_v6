# health_rag_v6/tests/test_session.py
# SessionStore isolation tests.

from orchestration.session_store import SessionStore


def test_two_sessions_are_isolated():
    store = SessionStore()
    a = store.create(client="test")
    b = store.create(client="test")

    a.messages.append({"role": "user", "content": "hello A"})
    store.touch(a)

    assert a.session_id != b.session_id
    assert b.messages == []
    assert store.get(a.session_id).messages[0]["content"] == "hello A"


def test_clear_resets_messages_and_state():
    store = SessionStore()
    rec = store.create()
    rec.messages.append({"role": "user", "content": "x"})
    rec.agent_state.step_count = 3
    store.touch(rec)

    assert store.clear(rec.session_id) is True
    updated = store.get(rec.session_id)
    assert updated.messages == []
    assert updated.agent_state.step_count == 0


def test_unknown_session_clear_returns_false():
    store = SessionStore()
    assert store.clear("nonexistent-id") is False
