# health_rag_v6/tests/test_process_control.py
# Unit tests for services.process_control (subprocess lifecycle + send_file).

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from services import process_control


@pytest.fixture(autouse=True)
def _reset_state():
    process_control.reset_for_tests()
    yield
    process_control.reset_for_tests()


def test_bot_status_initial_is_stopped():
    status = process_control.bot_status()
    assert status["status"] == "stopped"
    assert status["pid"] is None


def test_start_bot_returns_error_when_script_missing(monkeypatch, tmp_path):
    fake_path = tmp_path / "no_bot.py"
    monkeypatch.setattr(process_control, "_bot_script", lambda: fake_path)
    result = process_control.start_bot()
    assert result["ok"] is False
    assert result["reason"] == "bot_script_missing"


def test_start_bot_invokes_popen(monkeypatch, tmp_path):
    fake_path = tmp_path / "bot.py"
    fake_path.write_text("# noop")
    monkeypatch.setattr(process_control, "_bot_script", lambda: fake_path)

    captured: dict = {}

    class FakePopen:
        def __init__(self, cmd, cwd):
            captured["cmd"] = cmd
            captured["cwd"] = cwd
            self.pid = 4242
            self._alive = True

        def poll(self):
            return None if self._alive else 0

        def terminate(self):
            self._alive = False

    monkeypatch.setattr(process_control.subprocess, "Popen", FakePopen)

    result = process_control.start_bot()
    assert result["ok"] is True
    assert result["pid"] == 4242
    assert captured["cmd"][1] == str(fake_path)


def test_start_bot_returns_409_when_already_running(monkeypatch, tmp_path):
    fake_path = tmp_path / "bot.py"
    fake_path.write_text("# noop")
    monkeypatch.setattr(process_control, "_bot_script", lambda: fake_path)

    class FakePopen:
        def __init__(self, cmd, cwd):
            self.pid = 1
            self._alive = True

        def poll(self):
            return None if self._alive else 0

        def terminate(self):
            self._alive = False

    monkeypatch.setattr(process_control.subprocess, "Popen", FakePopen)
    process_control.start_bot()
    second = process_control.start_bot()
    assert second["ok"] is False
    assert second["reason"] == "already_running"


def test_stop_bot_when_not_running():
    res = process_control.stop_bot()
    assert res["ok"] is False
    assert res["reason"] == "not_running"


def test_send_file_requires_token(monkeypatch, tmp_path):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    res = process_control.send_file(path=str(tmp_path / "x.md"))
    assert res["ok"] is False
    assert res["reason"] == "telegram_token_missing"


def test_send_file_requires_chat(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    res = process_control.send_file(path=str(tmp_path / "x.md"))
    assert res["ok"] is False
    assert res["reason"] == "telegram_chat_missing"


def test_send_file_returns_not_found(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    res = process_control.send_file(path=str(tmp_path / "ghost.md"))
    assert res["ok"] is False
    assert res["reason"] == "file_not_found"
