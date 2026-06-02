# health_rag_v6/tests/test_dashboard_jobs_collect.py
# Live progress streaming for dashboard collect jobs.

import services.collect_service as collect_service
from adapters.event_bus import get_bus
from services import dashboard_jobs
from services.job_runner import get_runner, reset_runner


def test_start_collect_streams_progress_live(monkeypatch):
    reset_runner()
    get_bus("collect").clear()

    def fake_collect_articles(**kwargs):
        progress_fn = kwargs.get("progress_fn")
        assert progress_fn is not None
        progress_fn("line one")
        progress_fn("line two")
        return {
            "ok": True,
            "mode": "local",
            "added_chunks": 7,
            "messages": ["line one", "line two"],
        }

    monkeypatch.setattr(collect_service, "collect_articles", fake_collect_articles)

    resp = dashboard_jobs.start_collect(topics=["table_tennis_warmup"], sources=["pubmed"])
    assert resp["ok"] is True

    slot = get_runner().slot("collect")
    if slot._thread is not None:
        slot._thread.join(timeout=5)

    msgs = [e["msg"] for e in get_bus("collect").replay()]
    assert msgs[0].startswith("📌 Запуск сбора")
    assert "line one" in msgs
    assert "line two" in msgs
    assert msgs[-1].startswith("✅ Сбор завершён")
    assert msgs.count("line one") == 1
