# health_rag_v6/services/ingestion_service.py
# Load PDFs and pre-transcribed text files into ChromaDB via the shared IngestionAgent.

"""
services.ingestion_service
==========================

Two entry points ported from v5.1:

- :func:`ingest_pdf` — single PDF on disk via ``collectors.pdf_collector``.
- :func:`ingest_transcriptions` — folder of ``.txt`` / ``.json`` files via
  ``collectors.transcription_collector``. All in-process on :8006.

Both functions return structured dicts (``ok``, ``mode``, ``summary``,
``messages``, ``errors``) so the planner can branch on the outcome.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

import bootstrap  # noqa: F401 — shared path

from adapters.sse_reader import read_sse_stream


HttpPost = Callable[..., Any]


def _rag_server_url() -> str:
    return os.getenv("RAG_SERVER_URL", "").rstrip("/")


def _data_dir() -> Path:
    from app_core.data_paths import rag_data_dir

    return rag_data_dir()


def default_transcriptions_dir() -> Path:
    """Folder for Whisper ``.txt`` / ``.json`` outputs (same as YoutubeCollector cache)."""
    env = (os.getenv("YT_TRANSCRIPTIONS_DIR") or os.getenv("TRANSCRIPTIONS_DIR") or "").strip()
    if env:
        return Path(env).expanduser()
    return _data_dir() / "yt_cache"


def _convert_docx_to_pdf(path: Path) -> Path:
    """Конвертирует .docx в .pdf через LibreOffice (headless).
    Возвращает путь к созданному PDF-файлу.
    """
    import subprocess, tempfile
    out_dir = path.parent
    result = subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", str(path), "--outdir", str(out_dir)],
        capture_output=True, text=True, timeout=60,
    )
    pdf_path = out_dir / (path.stem + ".pdf")
    if result.returncode != 0 or not pdf_path.exists():
        raise RuntimeError(
            f"LibreOffice не смог конвертировать {path.name}: {result.stderr or result.stdout}"
        )
    return pdf_path


def ingest_pdf(
    *,
    file_path: str,
    topic: str = "",
    title: str = "",
    ocr: bool = True,
    pdf_collector_factory: Callable[..., Any] | None = None,
    ingestion_agent: Any | None = None,
    http_post: HttpPost | None = None,
) -> dict[str, Any]:
    """Ingest a single PDF (or .docx/.doc — автоконвертация через LibreOffice) into ChromaDB."""
    _ = http_post  # legacy :8003 hook — unused on v6
    path = Path(file_path).expanduser()
    if not path.exists():
        return _error(f"Файл не найден: {path}")

    # Автоконвертация .docx / .doc → PDF
    if path.suffix.lower() in (".docx", ".doc"):
        try:
            path = _convert_docx_to_pdf(path)
        except Exception as exc:
            return _error(f"Конвертация .docx → PDF не удалась: {exc}")

    if path.suffix.lower() != ".pdf":
        return _error(f"Ожидается PDF или .docx: {path}")

    return _ingest_pdf_local(
        path,
        topic=topic,
        title=title,
        ocr=ocr,
        pdf_collector_factory=pdf_collector_factory,
        ingestion_agent=ingestion_agent,
    )


def ingest_transcriptions(
    *,
    folder: str = "",
    topic: str = "",
    lang: str = "en",
    transcription_collector_factory: Callable[..., Any] | None = None,
    ingestion_agent: Any | None = None,
    http_post: HttpPost | None = None,
    stream_reader: Callable[..., list[str]] | None = None,
) -> dict[str, Any]:
    """Ingest a folder of pre-transcribed ``.txt`` / ``.json`` files."""
    _ = (http_post, stream_reader)  # legacy :8003 hooks — unused on v6
    resolved = (folder or "").strip() or str(default_transcriptions_dir())
    path = Path(resolved).expanduser()
    if not path.exists() or not path.is_dir():
        return _error(f"Папка не найдена: {path}")

    if transcription_collector_factory is None:
        from collectors.transcription_collector import TranscriptionCollector

        collector = TranscriptionCollector(topic=topic or "general", lang=lang)
    else:
        collector = transcription_collector_factory(topic=topic or "general", lang=lang)

    if ingestion_agent is None:
        from agents.ingestion_agent import IngestionAgent

        ingestion_agent = IngestionAgent(extract_triples=False)

    messages: list[str] = [f"Транскрипции из {path} → тема «{topic or 'general'}»"]
    total_chunks = 0
    errors: list[str] = []

    try:
        items = list(collector.collect_folder(str(path)))
    except Exception as exc:
        return _error(f"Ошибка чтения транскрипций: {exc}")

    for tr in items:
        try:
            result = ingestion_agent.ingest_raw(
                text=getattr(tr, "text", ""),
                title=getattr(tr, "title", ""),
                source="transcription",
                topic=topic or "general",
                url=getattr(tr, "url", ""),
                extra={"lang": getattr(tr, "lang", lang)},
            )
        except Exception as exc:
            errors.append(f"{getattr(tr, 'title', '')}: {exc}")
            continue
        chunks_added = getattr(result, "chunks_added", 0)
        if not getattr(result, "skipped", False):
            total_chunks += chunks_added
            messages.append(f"  + {getattr(tr, 'title', '')[:60]} (+{chunks_added} чанков)")
        else:
            messages.append(f"  ⏩ {getattr(tr, 'title', '')[:60]} (дубликат)")

    return {
        "ok": total_chunks > 0 or not items,
        "mode": "local",
        "summary": f"Загружено транскрипций: добавлено {total_chunks} чанков из {len(items)} файлов",
        "messages": messages,
        "errors": errors,
    }


# ──────────────────────────────────────────────────────────────────────────────
# helpers
# ──────────────────────────────────────────────────────────────────────────────


def _server_ok() -> bool:
    ok, _ = ping_rag_server()
    return ok


def _error(message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "mode": "error",
        "summary": message,
        "messages": [],
        "errors": [message],
    }


def _ingest_pdf_via_api(
    path: Path,
    *,
    url: str,
    topic: str,
    title: str,
    ocr: bool,
    http_post: HttpPost | None,
) -> dict[str, Any]:
    """POST raw PDF bytes to legacy ``/api/ingest/pdf`` endpoint."""
    if http_post is None:
        import requests

        http_post = requests.post  # type: ignore[assignment]

    params = {
        "title": title,
        "topic": topic,
        "source": "pdf",
        "ocr": "true" if ocr else "false",
        "filename": path.name,
        "extract_triples": "false",
    }
    try:
        r = http_post(
            f"{url}/api/ingest/pdf",
            params=params,
            data=path.read_bytes(),
            headers={"Content-Type": "application/pdf"},
            timeout=600,
        )
    except Exception as exc:
        return _error(f"Ошибка ingest PDF: {exc}")
    if not getattr(r, "ok", False):
        try:
            detail = r.json()
        except Exception:
            detail = getattr(r, "text", "")[:500]
        return _error(f"Ошибка ingest PDF ({r.status_code}): {detail}")
    try:
        data = r.json()
    except Exception:
        data = {}
    chunks = data.get("chunks_added", data.get("chunks", 0))
    doc_title = data.get("title", title or path.stem)
    return {
        "ok": True,
        "mode": "api",
        "summary": f"PDF загружен: «{doc_title}», чанков: {chunks}",
        "messages": [doc_title],
        "errors": [],
    }


def _ingest_pdf_local(
    path: Path,
    *,
    topic: str,
    title: str,
    ocr: bool,
    pdf_collector_factory: Callable[..., Any] | None,
    ingestion_agent: Any | None,
) -> dict[str, Any]:
    """Local PDF ingest via ``collectors.pdf_collector.PDFCollector``."""
    if pdf_collector_factory is None:
        from collectors.pdf_collector import PdfCollector as PDFCollector

        collector = PDFCollector(ocr=ocr)
    else:
        collector = pdf_collector_factory(ocr=ocr)

    if ingestion_agent is None:
        from agents.ingestion_agent import IngestionAgent

        ingestion_agent = IngestionAgent(extract_triples=False)

    try:
        article = collector.collect(str(path), topic=topic or "general")
    except Exception as exc:
        return _error(f"Ошибка PDF-коллектора: {exc}")
    if article is None:
        return _error("PDF не дал распознанного контента.")
    doc_title = title or getattr(article, "title", "") or path.stem
    text = getattr(article, "text", "") or ""
    try:
        result = ingestion_agent.ingest_raw(
            text=text,
            title=doc_title,
            source="pdf",
            topic=topic or "general",
            url=str(path),
            extra={"path": str(path), "ocr": ocr},
        )
    except Exception as exc:
        return _error(f"Ошибка ingestion_agent: {exc}")

    chunks_added = getattr(result, "chunks_added", 0)
    skipped = getattr(result, "skipped", False)
    doc_id = getattr(result, "doc_id", "")
    return {
        "ok": True,
        "mode": "local",
        "skipped": skipped,
        "title": doc_title,
        "chunks_added": chunks_added,
        "doc_id": doc_id,
        "n_pages": getattr(article, "n_pages", 0),
        "n_tables": getattr(article, "n_tables", 0),
        "n_ocr_pages": getattr(article, "n_ocr_pages", 0),
        "text_len": len(text),
        "summary": f"PDF загружен: «{doc_title}», чанков: {chunks_added}",
        "messages": [doc_title],
        "errors": [],
    }


def _ingest_transcriptions_via_api(
    path: Path,
    *,
    url: str,
    topic: str,
    lang: str,
    http_post: HttpPost | None,
    stream_reader: Callable[..., list[str]] | None,
) -> dict[str, Any]:
    if http_post is None:
        import requests

        http_post = requests.post  # type: ignore[assignment]
    if stream_reader is None:
        stream_reader = read_sse_stream

    try:
        r = http_post(
            f"{url}/api/transcribe",
            json={"folder": str(path), "topic": topic, "lang": lang},
            timeout=30,
        )
    except Exception as exc:
        return _error(f"Ошибка запуска transcribe: {exc}")
    if not getattr(r, "ok", False):
        try:
            detail = r.json()
        except Exception:
            detail = getattr(r, "text", "")[:500]
        return _error(f"Ошибка transcribe ({r.status_code}): {detail}")

    msgs = stream_reader(f"{url}/api/transcribe/stream", timeout=600)
    return {
        "ok": True,
        "mode": "api",
        "summary": msgs[-1] if msgs else "Загрузка транскрипций завершена без сообщений.",
        "messages": msgs,
        "errors": [],
    }


__all__ = ["ingest_pdf", "ingest_transcriptions"]


_ = json  # keep json available for tests that monkeypatch the module
