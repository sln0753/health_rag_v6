# health_rag_v6/services/job_runner.py
# Background job manager with per-channel stop flags (collect/youtube/transcribe/graph/iterative).

"""
services.job_runner
===================

Tiny coordinator for long-running v6 jobs. Each named slot keeps the
current job thread plus a stop flag that workers consult between
iterations. Re-implements the global ``_collect_stop_flag`` /
``state["collect"]["status"]`` pattern from legacy ``api/server.py`` in
a single object so routers can be unit-tested without touching module
globals.

Public surface
--------------
- :class:`JobSlot` — one slot per dashboard tab (collect, youtube, …).
  Carries ``status`` (``idle | running | stopping | done | error``),
  the stop flag, the last error and the last result.
- :class:`JobRunner` — registry of slots plus :func:`submit` to start
  a target callable in a daemon thread.
- :func:`get_runner` — process-wide runner instance.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class JobSlot:
    """Per-channel job state (one slot per dashboard tab)."""

    name: str
    status: str = "idle"  # idle | running | stopping | done | error
    started_at: float | None = None
    finished_at: float | None = None
    last_error: str | None = None
    last_result: Any | None = None
    _thread: threading.Thread | None = None
    _stop_flag: threading.Event = field(default_factory=threading.Event)

    def should_stop(self) -> bool:
        return self._stop_flag.is_set()

    def request_stop(self) -> None:
        if self.status == "running":
            self.status = "stopping"
        self._stop_flag.set()

    def reset(self) -> None:
        self._stop_flag.clear()
        self.status = "idle"
        self.started_at = None
        self.finished_at = None
        self.last_error = None
        self.last_result = None

    def is_running(self) -> bool:
        return self.status in {"running", "stopping"}

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "running": self.is_running(),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "last_error": self.last_error,
        }


class JobRunner:
    """Holder for all v6 background-job slots."""

    def __init__(self) -> None:
        self._slots: dict[str, JobSlot] = {}

    def slot(self, name: str) -> JobSlot:
        if name not in self._slots:
            self._slots[name] = JobSlot(name=name)
        return self._slots[name]

    def status(self, name: str) -> dict[str, Any]:
        return self.slot(name).to_dict()

    def submit(
        self,
        name: str,
        target: Callable[[JobSlot], Any],
        *,
        on_error: Callable[[str], None] | None = None,
    ) -> JobSlot:
        """Start ``target(slot)`` in a daemon thread; one job per slot."""
        slot = self.slot(name)
        if slot.is_running():
            raise RuntimeError(f"job_already_running:{name}")
        slot.reset()
        slot.status = "running"
        slot.started_at = time.time()

        def _runner() -> None:
            try:
                slot.last_result = target(slot)
            except Exception as exc:
                slot.status = "error"
                slot.last_error = str(exc)
                if on_error is not None:
                    try:
                        on_error(str(exc))
                    except Exception:
                        pass
            finally:
                slot.finished_at = time.time()
                if slot.status == "running":
                    slot.status = "done"
                elif slot.status == "stopping":
                    slot.status = "done"

        thread = threading.Thread(
            target=_runner, name=f"v6-job-{name}", daemon=True
        )
        slot._thread = thread
        thread.start()
        return slot

    def run_inline(
        self,
        name: str,
        target: Callable[[JobSlot], Any],
    ) -> JobSlot:
        """Synchronous variant for tests — runs ``target(slot)`` in this thread."""
        slot = self.slot(name)
        if slot.is_running():
            raise RuntimeError(f"job_already_running:{name}")
        slot.reset()
        slot.status = "running"
        slot.started_at = time.time()
        try:
            slot.last_result = target(slot)
        except Exception as exc:
            slot.status = "error"
            slot.last_error = str(exc)
        finally:
            slot.finished_at = time.time()
            if slot.status in {"running", "stopping"}:
                slot.status = "done"
        return slot


_RUNNER: JobRunner | None = None


def get_runner() -> JobRunner:
    """Return the process-wide :class:`JobRunner` instance."""
    global _RUNNER
    if _RUNNER is None:
        _RUNNER = JobRunner()
    return _RUNNER


def reset_runner() -> None:
    """Test helper: drop the singleton so each test gets a fresh runner."""
    global _RUNNER
    _RUNNER = None


__all__ = ["JobRunner", "JobSlot", "get_runner", "reset_runner"]
