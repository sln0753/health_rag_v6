# health_rag_v6/routers/ingest.py
# Dashboard "PDF" and transcribe surfaces — HTTP wrappers.

"""
routers.ingest
==============

Endpoints used by the dashboard's "PDF" tab and the transcribe form:

- ``POST /api/ingest/pdf`` — synchronous PDF ingest (uses
  :func:`services.ingestion_service.ingest_pdf` through
  :mod:`services.dashboard_jobs`).
- ``POST /api/ingest/pdf/images`` — image-PDF ingest via the shared
  ``collectors.pdf_image_collector`` if available.
- ``POST /api/transcribe`` — background transcription folder ingest.
- ``GET /api/transcribe/stream`` — SSE stream of the transcription run.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from adapters.event_bus import get_bus, sse_generator
from services import dashboard_jobs


router = APIRouter(tags=["ingest"])


class PdfIngestRequest(BaseModel):
    file_path: str
    topic: Optional[str] = None
    title: Optional[str] = None
    ocr: bool = False


class PdfImagesIngestRequest(BaseModel):
    file_path: str
    topic: Optional[str] = None
    title: Optional[str] = None
    ocr_lang: str = "rus+eng"


class TranscribeRequest(BaseModel):
    folder: Optional[str] = None
    topic: Optional[str] = None
    lang: Optional[str] = "en"


class PubMedCsvRequest(BaseModel):
    file_path: str
    topic: Optional[str] = None
    fetch_pmc_fulltext: bool = True


class PubMedCsvPreviewRequest(BaseModel):
    file_path: str


class WebCsvRequest(BaseModel):
    file_path: str
    topic: Optional[str] = None
    extract_toc: bool = True


class WebCsvPreviewRequest(BaseModel):
    file_path: str


@router.get("/api/transcribe/config")
def transcribe_config_route() -> dict[str, Any]:
    from services.ingestion_service import default_transcriptions_dir

    folder = default_transcriptions_dir()
    return {
        "folder": str(folder),
        "exists": folder.exists(),
        "hint": "Та же папка, куда YoutubeCollector пишет .txt после Whisper (data/yt_cache).",
    }


@router.post("/api/ingest/pdf")
async def ingest_pdf_route(
    request: Request,
    title: str = "",
    topic: str = "",
    source: str = "",
    url: str = "",
    ocr: str = "false",
    filename: str = "",
    extract_triples: str = "false",
) -> dict[str, Any]:
    """Принимает raw-bytes тело (PDF или DOCX) с query-параметрами.
    Сохраняет во временный файл, затем вызывает ingestion_service.
    """
    body = await request.body()
    if not body:
        return {"ok": False, "error": "Пустое тело запроса — файл не получен"}

    # Определяем расширение из filename или Content-Type
    ct = request.headers.get("content-type", "application/pdf")
    ext = ".pdf"
    if filename:
        suf = Path(filename).suffix.lower()
        if suf in (".docx", ".doc", ".pdf"):
            ext = suf
    elif "word" in ct or "docx" in ct:
        ext = ".docx"

    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(body)
        tmp_path = tmp.name

    try:
        from services import ingestion_service
        result = ingestion_service.ingest_pdf(
            file_path=tmp_path,
            topic=topic or "",
            title=title or (Path(filename).stem if filename else ""),
            ocr=(ocr.lower() == "true"),
        )
    finally:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except Exception:
            pass
    return result


@router.post("/api/ingest/pdf/images")
async def ingest_pdf_images_route(
    request: Request,
    title: str = "",
    topic: str = "",
    filename: str = "",
    ocr_lang: str = "rus+eng",
) -> dict[str, Any]:
    """Принимает raw-bytes тело (PDF) для обработки страниц как изображений."""
    body = await request.body()
    if not body:
        return {"ok": False, "error": "Пустое тело запроса — файл не получен"}

    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp.write(body)
        tmp_path = tmp.name

    try:
        result = dashboard_jobs.ingest_pdf_images_sync(
            file_path=tmp_path,
            topic=topic or None,
            title=title or (Path(filename).stem if filename else None),
            ocr_lang=ocr_lang,
        )
    finally:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except Exception:
            pass
    return result


@router.post("/api/transcribe")
def transcribe_route(req: TranscribeRequest) -> dict[str, Any]:
    return dashboard_jobs.start_transcribe(folder=req.folder, topic=req.topic)


@router.post("/api/transcribe/stop")
def transcribe_stop_route() -> dict[str, Any]:
    return dashboard_jobs.stop_transcribe()


@router.get("/api/transcribe/status")
def transcribe_status_route() -> dict[str, Any]:
    return dashboard_jobs.transcribe_status()


@router.get("/api/transcribe/stream")
async def transcribe_stream():
    bus = get_bus("transcribe")
    return StreamingResponse(
        sse_generator(bus, timeout=7200, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/ingest/pubmed-csv/preview")
def pubmed_csv_preview_route(req: PubMedCsvPreviewRequest) -> dict[str, Any]:
    from services.pubmed_csv_service import preview_pubmed_csv

    return preview_pubmed_csv(req.file_path)


@router.post("/api/ingest/pubmed-csv")
def pubmed_csv_route(req: PubMedCsvRequest) -> dict[str, Any]:
    return dashboard_jobs.start_pubmed_csv(
        file_path=req.file_path,
        topic=req.topic,
        fetch_pmc_fulltext=req.fetch_pmc_fulltext,
    )


@router.post("/api/ingest/pubmed-csv/stop")
def pubmed_csv_stop_route() -> dict[str, Any]:
    return dashboard_jobs.stop_pubmed_csv()


@router.get("/api/ingest/pubmed-csv/status")
def pubmed_csv_status_route() -> dict[str, Any]:
    return dashboard_jobs.pubmed_csv_status()


@router.get("/api/ingest/pubmed-csv/stream")
async def pubmed_csv_stream():
    bus = get_bus("pubmed_csv")
    return StreamingResponse(
        sse_generator(bus, timeout=7200, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/ingest/web-csv/preview")
def web_csv_preview_route(req: WebCsvPreviewRequest) -> dict[str, Any]:
    from services.web_csv_service import preview_web_csv

    return preview_web_csv(req.file_path)


@router.post("/api/ingest/web-csv")
def web_csv_route(req: WebCsvRequest) -> dict[str, Any]:
    return dashboard_jobs.start_web_csv(
        file_path=req.file_path,
        topic=req.topic,
        extract_toc=req.extract_toc,
    )


@router.post("/api/ingest/web-csv/stop")
def web_csv_stop_route() -> dict[str, Any]:
    return dashboard_jobs.stop_web_csv()


@router.get("/api/ingest/web-csv/status")
def web_csv_status_route() -> dict[str, Any]:
    return dashboard_jobs.web_csv_status()


@router.get("/api/ingest/web-csv/stream")
async def web_csv_stream():
    bus = get_bus("web_csv")
    return StreamingResponse(
        sse_generator(bus, timeout=7200, stop_on_done=False),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
