# health_rag_v6/services/dashboard_jobs.py
# Background runners for the dashboard tabs (collect / youtube / transcribe / pdf).

"""
services.dashboard_jobs
=======================

Background-friendly wrappers around the existing PR-C/PR-E services
(:mod:`services.collect_service`, :mod:`services.youtube_service`,
:mod:`services.ingestion_service`). Each wrapper:

1. Acquires a :class:`JobSlot` via :func:`services.job_runner.get_runner`.
2. Publishes progress events on the matching :class:`EventBus` channel
   (``collect`` / ``youtube`` / ``transcribe`` / ``pdf``).
3. Honours the stop flag between iterations.
4. Delegates the actual work to the underlying service.

The legacy ``api/server.py`` did all of this inline; we keep the same
SSE contract (``{msg, level, done, error, ts}``) so the existing
dashboard JS code works against ``:8006`` without changes.
"""

from __future__ import annotations

from typing import Any

import bootstrap  # noqa: F401

from adapters import status_adapter
from adapters.event_bus import get_bus, make_event
from services.job_runner import JobSlot, get_runner


# ──────────────────────────────────────────────────────────────────────────────
# Collect
# ──────────────────────────────────────────────────────────────────────────────


def start_collect(
    *,
    topics: list[str] | None = None,
    sources: list[str] | None = None,
    pubmed_queries: list[str] | None = None,
    wiki_titles: list[str] | None = None,
    core_queries: list[str] | None = None,
    main_query: str | None = None,
    lang: str = "ru",
    core_limit: int = 100,
    max_per_query: int = 5,
    toc_model: str | None = None,
    triple_model: str | None = None,
) -> dict[str, Any]:
    """Background batch collect."""
    bus = get_bus("collect")
    runner = get_runner()
    slot_check = runner.slot("collect")
    if slot_check.is_running():
        return {"ok": False, "reason": "already_running"}
    bus.clear()

    def _target(slot: JobSlot) -> dict[str, Any]:
        from services.collect_service import collect_articles

        topic_list = topics or []
        selected = sources or []
        bus.publish(
            make_event(
                f"📌 Запуск сбора: темы={len(topic_list) or 'все'}, "
                f"источники={', '.join(selected) or 'по умолчанию'}",
                level="info",
            )
        )
        if main_query and main_query.strip():
            bus.publish(
                make_event(
                    f"🔎 Запрос: «{main_query.strip()[:80]}{'…' if len(main_query.strip()) > 80 else ''}»",
                    level="info",
                )
            )
        def _emit(msg: str, **kwargs: Any) -> None:
            bus.publish(make_event(msg, level=kwargs.pop("level", "info"), **kwargs))

        if slot.should_stop():
            bus.publish(make_event("⛔ Остановлено перед стартом.", done=True))
            return {"stopped": True}

        try:
            outcome = collect_articles(
                topics=topic_list or None,
                sources=sources,
                pubmed_queries=pubmed_queries,
                wiki_titles=wiki_titles,
                core_queries=core_queries,
                main_query=main_query,
                lang=lang,
                core_limit=core_limit,
                max_per_query=max_per_query,
                toc_model=toc_model,
                triple_model=triple_model,
                progress_fn=_emit,
                should_stop=slot.should_stop,
            )
        except Exception as exc:
            bus.publish(
                make_event(
                    f"❌ Ошибка сбора: {exc}",
                    level="error",
                    done=True,
                    error=True,
                )
            )
            raise

        added = None
        if isinstance(outcome, dict):
            added = outcome.get("added_chunks", outcome.get("added"))
        bus.publish(
            make_event(
                f"✅ Сбор завершён. Добавлено чанков: {added if added is not None else '?'}",
                level="info",
                done=True,
            )
        )
        status_adapter.invalidate_stats_cache()
        return outcome if isinstance(outcome, dict) else {"result": outcome}

    runner.submit("collect", _target)
    return {"ok": True, "status": "started"}


def stop_collect() -> dict[str, Any]:
    return _stop_slot("collect")


def collect_status() -> dict[str, Any]:
    return get_runner().status("collect")


# ──────────────────────────────────────────────────────────────────────────────
# YouTube
# ──────────────────────────────────────────────────────────────────────────────


def start_youtube(
    *,
    topics: list[str] | None = None,
    youtube_urls: list[str] | None = None,
    topic: str | None = None,
    max_videos: int = 5,
    lang: str = "ru",
) -> dict[str, Any]:
    """Background YouTube ingest."""
    bus = get_bus("youtube")
    runner = get_runner()
    slot_check = runner.slot("youtube")
    if slot_check.is_running():
        return {"ok": False, "reason": "already_running"}
    bus.clear()

    def _target(slot: JobSlot) -> dict[str, Any]:
        from services.youtube_service import collect_youtube

        def _emit(msg: str, **kwargs: Any) -> None:
            bus.publish(make_event(msg, level=kwargs.pop("level", "info"), **kwargs))

        if youtube_urls and not topic:
            start_msg = f"🎬 YouTube: 1 видео по URL (тема из названия)"
        elif youtube_urls:
            start_msg = f"🎬 YouTube: 1 видео по URL → {topic}"
        else:
            start_msg = f"🎬 YouTube запуск: max_videos={max_videos}, topics={topics or 'все'}"
        bus.publish(
            make_event(
                start_msg,
                level="info",
            )
        )
        if slot.should_stop():
            bus.publish(make_event("⛔ Остановлено перед стартом.", done=True))
            return {"stopped": True}

        try:
            outcome = collect_youtube(
                topics=topics,
                youtube_urls=youtube_urls,
                topic=topic,
                max_videos=max_videos,
                lang=lang,
                progress_fn=lambda m: _emit(m),
                should_stop=slot.should_stop,
            )
        except Exception as exc:
            bus.publish(
                make_event(
                    f"❌ YouTube ошибка: {exc}",
                    level="error",
                    done=True,
                    error=True,
                )
            )
            raise

        if isinstance(outcome, dict) and outcome.get("stopped"):
            bus.publish(make_event("⛔ YouTube остановлен.", done=True))
            status_adapter.invalidate_stats_cache()
            return outcome

        added = None
        if isinstance(outcome, dict):
            added = (
                outcome.get("added_chunks")
                or outcome.get("added")
                or outcome.get("videos_ingested")
            )
        bus.publish(
            make_event(
                f"✅ YouTube завершён. Добавлено чанков: {added if added is not None else '?'}",
                level="info",
                done=True,
            )
        )
        status_adapter.invalidate_stats_cache()
        return outcome if isinstance(outcome, dict) else {"result": outcome}

    runner.submit("youtube", _target)
    return {"ok": True, "status": "started"}


def stop_youtube() -> dict[str, Any]:
    return _stop_slot("youtube")


def youtube_status() -> dict[str, Any]:
    return get_runner().status("youtube")


# ──────────────────────────────────────────────────────────────────────────────
# Transcribe
# ──────────────────────────────────────────────────────────────────────────────


def start_transcribe(
    *,
    folder: str | None = None,
    topic: str | None = None,
) -> dict[str, Any]:
    """Background folder transcription ingest."""
    from services.ingestion_service import default_transcriptions_dir

    target_folder = (folder or "").strip() or str(default_transcriptions_dir())
    bus = get_bus("transcribe")
    runner = get_runner()
    slot_check = runner.slot("transcribe")
    if slot_check.is_running():
        return {"ok": False, "reason": "already_running"}
    bus.clear()

    def _target(slot: JobSlot) -> dict[str, Any]:
        from services.ingestion_service import ingest_transcriptions

        bus.publish(make_event(f"📂 Транскрипции: {target_folder}", level="info"))
        if slot.should_stop():
            bus.publish(make_event("⛔ Остановлено перед стартом.", done=True))
            return {"stopped": True}

        try:
            outcome = ingest_transcriptions(folder=target_folder, topic=topic)
        except Exception as exc:
            bus.publish(
                make_event(
                    f"❌ Ошибка транскрипций: {exc}",
                    level="error",
                    done=True,
                    error=True,
                )
            )
            raise

        added = outcome.get("added") if isinstance(outcome, dict) else None
        bus.publish(
            make_event(
                f"✅ Транскрипции загружены. Чанки: {added if added is not None else '?'}",
                level="info",
                done=True,
            )
        )
        status_adapter.invalidate_stats_cache()
        return outcome if isinstance(outcome, dict) else {"result": outcome}

    runner.submit("transcribe", _target)
    return {"ok": True, "status": "started"}


def stop_transcribe() -> dict[str, Any]:
    return _stop_slot("transcribe")


def transcribe_status() -> dict[str, Any]:
    return get_runner().status("transcribe")


# ──────────────────────────────────────────────────────────────────────────────
# PubMed CSV
# ──────────────────────────────────────────────────────────────────────────────


def start_pubmed_csv(
    *,
    file_path: str,
    topic: str | None = None,
    fetch_pmc_fulltext: bool = True,
) -> dict[str, Any]:
    """Background PubMed CSV import."""
    bus = get_bus("pubmed_csv")
    runner = get_runner()
    if runner.slot("pubmed_csv").is_running():
        return {"ok": False, "reason": "already_running"}
    bus.clear()

    def _target(slot: JobSlot) -> dict[str, Any]:
        from services.pubmed_csv_service import ingest_pubmed_csv

        def _emit(msg: str, **kwargs: Any) -> None:
            bus.publish(make_event(msg, level=kwargs.pop("level", "info"), **kwargs))

        _emit(f"📑 PubMed CSV: {file_path}", level="info")
        if slot.should_stop():
            bus.publish(make_event("⛔ Остановлено перед стартом.", done=True))
            return {"stopped": True}

        try:
            outcome = ingest_pubmed_csv(
                file_path=file_path,
                topic=topic or "",
                fetch_pmc_fulltext=fetch_pmc_fulltext,
                progress_fn=_emit,
                should_stop=slot.should_stop,
            )
        except Exception as exc:
            bus.publish(
                make_event(
                    f"❌ PubMed CSV ошибка: {exc}",
                    level="error",
                    done=True,
                    error=True,
                )
            )
            raise

        added = outcome.get("added_chunks") if isinstance(outcome, dict) else None
        bus.publish(
            make_event(
                outcome.get("summary", f"Готово. Чанки: {added}"),
                level="info",
                done=True,
            )
        )
        status_adapter.invalidate_stats_cache()
        return outcome if isinstance(outcome, dict) else {"result": outcome}

    runner.submit("pubmed_csv", _target)
    return {"ok": True, "status": "started"}


def stop_pubmed_csv() -> dict[str, Any]:
    return _stop_slot("pubmed_csv")


def pubmed_csv_status() -> dict[str, Any]:
    return get_runner().status("pubmed_csv")


# ──────────────────────────────────────────────────────────────────────────────
# Web URL CSV
# ──────────────────────────────────────────────────────────────────────────────


def start_web_csv(
    *,
    file_path: str,
    topic: str | None = None,
    extract_toc: bool = True,
) -> dict[str, Any]:
    """Background Web URL CSV import."""
    bus = get_bus("web_csv")
    runner = get_runner()
    if runner.slot("web_csv").is_running():
        return {"ok": False, "reason": "already_running"}
    bus.clear()

    def _target(slot: JobSlot) -> dict[str, Any]:
        from services.web_csv_service import ingest_web_csv

        def _emit(msg: str, **kwargs: Any) -> None:
            bus.publish(make_event(msg, level=kwargs.pop("level", "info"), **kwargs))

        _emit(f"🌐 Web CSV: {file_path}", level="info")
        if slot.should_stop():
            bus.publish(make_event("⛔ Остановлено перед стартом.", done=True))
            return {"stopped": True}

        try:
            outcome = ingest_web_csv(
                file_path=file_path,
                topic=topic or "",
                extract_toc=extract_toc,
                progress_fn=_emit,
                should_stop=slot.should_stop,
            )
        except Exception as exc:
            bus.publish(
                make_event(
                    f"❌ Web CSV ошибка: {exc}",
                    level="error",
                    done=True,
                    error=True,
                )
            )
            raise

        bus.publish(
            make_event(
                outcome.get("summary", "Web CSV завершён") if isinstance(outcome, dict) else "Готово",
                level="info",
                done=True,
            )
        )
        status_adapter.invalidate_stats_cache()
        return outcome if isinstance(outcome, dict) else {"result": outcome}

    runner.submit("web_csv", _target)
    return {"ok": True, "status": "started"}


def stop_web_csv() -> dict[str, Any]:
    return _stop_slot("web_csv")


def web_csv_status() -> dict[str, Any]:
    return get_runner().status("web_csv")


# ──────────────────────────────────────────────────────────────────────────────
# PDF (synchronous — dashboard expects an immediate JSON answer)
# ──────────────────────────────────────────────────────────────────────────────


def ingest_pdf_sync(*, file_path: str, topic: str | None = None) -> dict[str, Any]:
    from services.ingestion_service import ingest_pdf

    try:
        return ingest_pdf(file_path=file_path, topic=topic)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def ingest_pdf_images_sync(
    *,
    file_path: str,
    topic: str | None = None,
    title: str | None = None,
    ocr_lang: str = "rus+eng",
) -> dict[str, Any]:
    """Image-PDF ingest delegated to the shared image collector."""
    try:
        from collectors.pdf_image_collector import (  # type: ignore[import-not-found]
            PdfImageCollector,
        )
    except ImportError:
        return {
            "ok": False,
            "error": "pdf_image_collector_missing",
            "hint": "Установите zarbazan/poppler/tesseract в окружении",
        }
    try:
        collector = PdfImageCollector(ocr_lang=ocr_lang)
    except TypeError:
        collector = PdfImageCollector()
    try:
        from agents.ingestion_agent import IngestionAgent  # type: ignore[import-not-found]

        docs = collector.collect_from_pdf(file_path, title=title or "")
        agent = IngestionAgent()
        added = agent.ingest_documents(docs, topic=topic)
    except Exception as exc:
        return {"ok": False, "error": str(exc), "file_path": file_path}
    return {
        "ok": True,
        "file_path": file_path,
        "topic": topic,
        "title": title,
        "added": added if isinstance(added, int) else len(docs),
    }


# ──────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ──────────────────────────────────────────────────────────────────────────────


def _stop_slot(name: str) -> dict[str, Any]:
    runner = get_runner()
    slot = runner.slot(name)
    if not slot.is_running():
        return {"ok": True, "status": "not_running"}
    slot.request_stop()
    get_bus(name).publish(make_event("⛔ Остановка запрошена…", level="warn"))
    return {"ok": True, "status": "stopping"}


__all__ = [
    "collect_status",
    "ingest_pdf_images_sync",
    "ingest_pdf_sync",
    "pubmed_csv_status",
    "start_collect",
    "start_pubmed_csv",
    "start_web_csv",
    "start_transcribe",
    "start_youtube",
    "stop_collect",
    "stop_pubmed_csv",
    "stop_web_csv",
    "stop_transcribe",
    "web_csv_status",
    "stop_youtube",
    "transcribe_status",
    "youtube_status",
]
