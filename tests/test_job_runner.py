# health_rag_v6/tests/test_job_runner.py
# Unit tests for services.job_runner (synchronous + threaded paths).

from __future__ import annotations

import time

import pytest

from services.job_runner import JobRunner, JobSlot, get_runner, reset_runner


@pytest.fixture(autouse=True)
def _reset_runner():
    reset_runner()
    yield
    reset_runner()


def test_slot_default_is_idle():
    runner = JobRunner()
    slot = runner.slot("collect")
    assert slot.status == "idle"
    assert not slot.is_running()


def test_request_stop_sets_flag_and_status():
    runner = JobRunner()
    slot = runner.slot("collect")
    slot.status = "running"
    slot.request_stop()
    assert slot.should_stop() is True
    assert slot.status == "stopping"


def test_request_stop_when_idle_only_sets_flag():
    slot = JobSlot(name="x")
    slot.request_stop()
    assert slot.should_stop() is True
    assert slot.status == "idle"


def test_run_inline_executes_target_and_sets_done():
    runner = JobRunner()

    def target(slot: JobSlot) -> str:
        return "ok"

    slot = runner.run_inline("collect", target)
    assert slot.status == "done"
    assert slot.last_result == "ok"
    assert slot.last_error is None


def test_run_inline_captures_exception_as_error_status():
    runner = JobRunner()

    def boom(slot: JobSlot) -> str:
        raise RuntimeError("boom")

    slot = runner.run_inline("collect", boom)
    assert slot.status == "error"
    assert slot.last_error == "boom"


def test_run_inline_double_submit_raises():
    runner = JobRunner()
    slot = runner.slot("collect")
    slot.status = "running"
    with pytest.raises(RuntimeError) as exc:
        runner.run_inline("collect", lambda s: None)
    assert "job_already_running" in str(exc.value)


def test_submit_runs_in_thread_and_completes():
    runner = JobRunner()
    results: list[str] = []

    def target(slot: JobSlot) -> str:
        results.append("ran")
        return "done"

    runner.submit("collect", target)
    # Wait for the daemon thread to finish.
    for _ in range(50):
        slot = runner.slot("collect")
        if slot.status in {"done", "error"}:
            break
        time.sleep(0.02)
    slot = runner.slot("collect")
    assert results == ["ran"]
    assert slot.status == "done"
    assert slot.last_result == "done"


def test_get_runner_returns_singleton():
    a = get_runner()
    b = get_runner()
    assert a is b
    reset_runner()
    c = get_runner()
    assert c is not a


def test_to_dict_serializes_basic_fields():
    slot = JobSlot(name="x")
    slot.status = "running"
    payload = slot.to_dict()
    assert payload["name"] == "x"
    assert payload["status"] == "running"
    assert payload["running"] is True
