# health_rag_v6/orchestrator/tool_registry.py
# Internal tool registry for v6 services (status, topics, RAG, collect, ingest, autonomous).

from collections.abc import Callable
from typing import Any

from models.tool_result import ToolResult

ToolHandler = Callable[[dict[str, Any]], ToolResult]

_REGISTRY: dict[str, dict[str, Any]] = {}


def _handle_get_status(_args: dict[str, Any]) -> ToolResult:
    from services.status_service import _get_status_impl

    data = _get_status_impl()
    text = "Chroma OK" if data.get("server_ok") else data.get("error", "status error")
    return ToolResult(ok=True, text=text, data=data)


def _handle_list_topics(_args: dict[str, Any]) -> ToolResult:
    from services.topics_service import list_topics

    data = list_topics()
    text = f"{data['count']} topics"
    if data.get("warning"):
        text = f"{text} ({data['warning']})"
    return ToolResult(ok=True, text=text, data=data)


def _coerce_topics(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return [cleaned] if cleaned else None
    if isinstance(value, (list, tuple)):
        cleaned_list = [str(v).strip() for v in value if str(v).strip()]
        return cleaned_list or None
    return None


def _coerce_positive_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _handle_query_rag(args: dict[str, Any]) -> ToolResult:
    from services.retrieval_service import answer

    question = str(args.get("question") or args.get("query") or "").strip()
    if not question:
        return ToolResult.failure(
            "query_rag requires non-empty 'question'",
            error_code="invalid_args",
            tool="query_rag",
        )

    topics = _coerce_topics(args.get("topics") or args.get("topic"))
    n_results = _coerce_positive_int(args.get("n_results"))
    model = args.get("model")
    if isinstance(model, str):
        model = model.strip() or None
    else:
        model = None

    result = answer(
        question,
        topics=topics,
        n_results=n_results,
        model=model,
    )
    payload = result.to_dict()
    if not result.sufficient:
        return ToolResult(
            ok=False,
            text=result.text,
            data=payload,
            error_code=f"retrieval_{result.reason or 'insufficient'}",
        )
    return ToolResult(ok=True, text=result.text, data=payload)


def _handle_collect_articles(args: dict[str, Any]) -> ToolResult:
    from services.collect_service import collect_articles

    topics = _coerce_topics(args.get("topics") or args.get("topic"))
    if not topics:
        return ToolResult.failure(
            "collect_articles requires non-empty 'topics'",
            error_code="invalid_args",
            tool="collect_articles",
        )
    pubmed = _coerce_topics(args.get("pubmed_queries")) or []
    core = _coerce_topics(args.get("core_queries")) or []
    max_per_query = _coerce_positive_int(args.get("max_per_query")) or 10
    sources = _coerce_topics(args.get("sources"))

    result = collect_articles(
        topics=topics,
        pubmed_queries=pubmed,
        core_queries=core,
        max_per_query=max_per_query,
        sources=sources,
    )
    return ToolResult(
        ok=bool(result.get("ok")),
        text=str(result.get("summary") or ""),
        data=result,
        error_code="" if result.get("ok") else (
            "collect_failed" if result.get("mode") == "error" else "collect_partial"
        ),
    )


def _handle_collect_youtube(args: dict[str, Any]) -> ToolResult:
    from services.youtube_service import collect_youtube

    topics = _coerce_topics(args.get("topics"))
    urls = _coerce_topics(args.get("youtube_urls"))
    topic = args.get("topic") or ""
    if not (topics or urls):
        return ToolResult.failure(
            "collect_youtube needs 'topics' or 'youtube_urls'",
            error_code="invalid_args",
            tool="collect_youtube",
        )
    max_videos = _coerce_positive_int(args.get("max_videos")) or 5
    lang = (args.get("lang") or "en").strip() or "en"

    result = collect_youtube(
        topics=topics,
        youtube_urls=urls,
        topic=str(topic).strip(),
        max_videos=max_videos,
        lang=lang,
    )
    return ToolResult(
        ok=bool(result.get("ok")),
        text=str(result.get("summary") or ""),
        data=result,
        error_code="" if result.get("ok") else "youtube_failed",
    )


def _handle_ingest_pdf(args: dict[str, Any]) -> ToolResult:
    from services.ingestion_service import ingest_pdf

    file_path = (args.get("file_path") or "").strip()
    if not file_path:
        return ToolResult.failure(
            "ingest_pdf requires 'file_path'",
            error_code="invalid_args",
            tool="ingest_pdf",
        )
    result = ingest_pdf(
        file_path=file_path,
        topic=str(args.get("topic") or "").strip(),
        title=str(args.get("title") or "").strip(),
        ocr=bool(args.get("ocr", True)),
    )
    return ToolResult(
        ok=bool(result.get("ok")),
        text=str(result.get("summary") or ""),
        data=result,
        error_code="" if result.get("ok") else "ingest_failed",
    )


def _handle_ingest_transcriptions(args: dict[str, Any]) -> ToolResult:
    from services.ingestion_service import ingest_transcriptions

    folder = (args.get("folder") or "").strip()
    if not folder:
        return ToolResult.failure(
            "ingest_transcriptions requires 'folder'",
            error_code="invalid_args",
            tool="ingest_transcriptions",
        )
    result = ingest_transcriptions(
        folder=folder,
        topic=str(args.get("topic") or "").strip(),
        lang=str(args.get("lang") or "en").strip() or "en",
    )
    return ToolResult(
        ok=bool(result.get("ok")),
        text=str(result.get("summary") or ""),
        data=result,
        error_code="" if result.get("ok") else "ingest_failed",
    )


def _coerce_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        cleaned = value.strip()
        return [cleaned] if cleaned else []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _coerce_dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    out: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, dict):
            out.append(item)
    return out


def _publish_to_tool_result(
    result: dict[str, Any],
    *,
    success_text: str,
    error_prefix: str = "publish",
) -> ToolResult:
    ok = bool(result.get("ok"))
    text = success_text if ok else str(result.get("error") or result.get("reason") or "")
    return ToolResult(
        ok=ok,
        text=text,
        data=result,
        error_code="" if ok else f"{error_prefix}_{result.get('reason') or 'failed'}",
    )


def _handle_save_draft(args: dict[str, Any]) -> ToolResult:
    from services.publish_service import save_draft

    text = str(args.get("text") or "").strip()
    if not text:
        return ToolResult.failure(
            "save_draft requires non-empty 'text'",
            error_code="invalid_args",
            tool="save_draft",
        )
    result = save_draft(
        text=text,
        title=str(args.get("title") or "").strip(),
        topic=str(args.get("topic") or "").strip(),
        query=str(args.get("query") or "").strip(),
        tags=_coerce_str_list(args.get("tags")),
        citations=_coerce_dict_list(args.get("citations")),
        provenance=args.get("provenance") if isinstance(args.get("provenance"), dict) else None,
        draft_id=(args.get("draft_id") or args.get("id") or "").strip() or None,
    )
    draft_id = (result.get("draft") or {}).get("id") or "(none)"
    return _publish_to_tool_result(
        result,
        success_text=f"Draft saved: {draft_id}",
        error_prefix="save_draft",
    )


def _handle_mark_reviewed(args: dict[str, Any]) -> ToolResult:
    from services.publish_service import mark_reviewed

    draft_id = (args.get("draft_id") or args.get("id") or "").strip()
    if not draft_id:
        return ToolResult.failure(
            "mark_reviewed requires 'draft_id'",
            error_code="invalid_args",
            tool="mark_reviewed",
        )
    result = mark_reviewed(
        draft_id=draft_id,
        reviewer=str(args.get("reviewer") or "").strip(),
    )
    return _publish_to_tool_result(
        result,
        success_text=f"Draft {draft_id} marked as reviewed",
        error_prefix="mark_reviewed",
    )


def _handle_publish_note(args: dict[str, Any]) -> ToolResult:
    from services.publish_service import publish_note

    draft_id = (args.get("draft_id") or args.get("id") or "").strip()
    if not draft_id:
        return ToolResult.failure(
            "publish_note requires 'draft_id'",
            error_code="invalid_args",
            tool="publish_note",
        )
    obsidian = bool(args.get("obsidian", True))
    result = publish_note(draft_id=draft_id, obsidian=obsidian)
    draft = result.get("draft") or {}
    canonical = draft.get("canonical_path", "")
    return _publish_to_tool_result(
        result,
        success_text=f"Published: {canonical}",
        error_prefix="publish_note",
    )


def _handle_export_pdf(args: dict[str, Any]) -> ToolResult:
    from services.publish_service import export_pdf

    draft_id = (args.get("draft_id") or args.get("id") or "").strip()
    if not draft_id:
        return ToolResult.failure(
            "export_pdf requires 'draft_id'",
            error_code="invalid_args",
            tool="export_pdf",
        )
    result = export_pdf(draft_id=draft_id)
    draft = result.get("draft") or {}
    pdf_path = draft.get("pdf_path", "")
    return _publish_to_tool_result(
        result,
        success_text=f"PDF exported: {pdf_path}",
        error_prefix="export_pdf",
    )


def _handle_improve_text(args: dict[str, Any]) -> ToolResult:
    from services.editor_service import improve_text

    text = str(args.get("text") or args.get("content") or "").strip()
    instructions = str(args.get("instructions") or "").strip()
    if not text:
        return ToolResult.failure(
            "improve_text requires non-empty 'text'",
            error_code="invalid_args",
            tool="improve_text",
        )
    if not instructions:
        return ToolResult.failure(
            "improve_text requires non-empty 'instructions'",
            error_code="invalid_args",
            tool="improve_text",
        )

    model = args.get("model")
    if isinstance(model, str):
        model = model.strip() or None
    else:
        model = None

    citation_guard = bool(args.get("citation_guard", True))
    allow_added = bool(args.get("allow_added_citations", False))

    result = improve_text(
        text,
        instructions,
        model=model,
        citation_guard=citation_guard,
        allow_added_citations=allow_added,
    )
    payload = result.to_dict()
    if not result.accepted:
        return ToolResult(
            ok=False,
            text=result.text,
            data=payload,
            error_code=f"edit_{result.reason}" if result.reason != "ok" else "edit_rejected",
        )
    return ToolResult(ok=True, text=result.text, data=payload)


def _handle_collect_topic_autonomous(args: dict[str, Any]) -> ToolResult:
    from services.autonomous_collect import collect_topic_autonomous

    topic = (args.get("topic") or "").strip()
    if not topic:
        return ToolResult.failure(
            "collect_topic_autonomous requires 'topic'",
            error_code="invalid_args",
            tool="collect_topic_autonomous",
        )
    sources = _coerce_topics(args.get("sources"))
    max_per_query = _coerce_positive_int(args.get("max_per_query")) or 10
    max_videos = _coerce_positive_int(args.get("max_videos")) or 5

    result = collect_topic_autonomous(
        topic=topic,
        query=args.get("query"),
        sources=sources,
        include_youtube=bool(args.get("include_youtube", True)),
        max_per_query=max_per_query,
        max_videos=max_videos,
        replan=bool(args.get("replan", False)),
    )
    return ToolResult(
        ok=bool(result.get("ok")),
        text=str(result.get("summary") or ""),
        data=result,
        error_code="" if result.get("ok") else "autonomous_partial",
    )


def _register_defaults() -> None:
    if _REGISTRY:
        return
    register(
        "get_status",
        _handle_get_status,
        description="Chroma stats + topic chunk counts",
        parameters={"type": "object", "properties": {}, "required": []},
    )
    register(
        "list_topics",
        _handle_list_topics,
        description="Topic keys from custom_topics.json catalog",
        parameters={"type": "object", "properties": {}, "required": []},
    )
    register(
        "query_rag",
        _handle_query_rag,
        description="Answer a question via vector RAG over the shared knowledge base (with provenance and sufficiency gate)",
        parameters={
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "User question (Russian or English).",
                },
                "topics": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of topic keys to restrict retrieval.",
                },
                "n_results": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Number of chunks to retrieve.",
                },
                "model": {
                    "type": "string",
                    "description": "Override answer LLM (e.g. qwen3.5:9b, deepseek-chat).",
                },
            },
            "required": ["question"],
        },
    )
    register(
        "collect_articles",
        _handle_collect_articles,
        description="Batch collect articles for given topics (PubMed/CORE/Wikipedia/…)",
        parameters={
            "type": "object",
            "properties": {
                "topics": {"type": "array", "items": {"type": "string"}},
                "pubmed_queries": {"type": "array", "items": {"type": "string"}},
                "core_queries": {"type": "array", "items": {"type": "string"}},
                "max_per_query": {"type": "integer", "minimum": 1},
                "sources": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["topics"],
        },
    )
    register(
        "collect_youtube",
        _handle_collect_youtube,
        description="Collect YouTube videos (yt-dlp search or direct URLs) → Whisper → ChromaDB",
        parameters={
            "type": "object",
            "properties": {
                "topics": {"type": "array", "items": {"type": "string"}},
                "youtube_urls": {"type": "array", "items": {"type": "string"}},
                "topic": {"type": "string"},
                "max_videos": {"type": "integer", "minimum": 1},
                "lang": {"type": "string"},
            },
            "required": [],
        },
    )
    register(
        "ingest_pdf",
        _handle_ingest_pdf,
        description="Ingest a PDF from disk into ChromaDB (local pdf_collector or legacy API)",
        parameters={
            "type": "object",
            "properties": {
                "file_path": {"type": "string"},
                "topic": {"type": "string"},
                "title": {"type": "string"},
                "ocr": {"type": "boolean"},
            },
            "required": ["file_path"],
        },
    )
    register(
        "ingest_transcriptions",
        _handle_ingest_transcriptions,
        description="Ingest a folder of .txt/.json transcripts into ChromaDB",
        parameters={
            "type": "object",
            "properties": {
                "folder": {"type": "string"},
                "topic": {"type": "string"},
                "lang": {"type": "string"},
            },
            "required": ["folder"],
        },
    )
    register(
        "collect_topic_autonomous",
        _handle_collect_topic_autonomous,
        description="Main collect entry point: LLM plan → custom_topics merge → collect_articles + optional YouTube",
        parameters={
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "query": {"type": "string"},
                "include_youtube": {"type": "boolean"},
                "max_per_query": {"type": "integer", "minimum": 1},
                "max_videos": {"type": "integer", "minimum": 1},
                "replan": {"type": "boolean"},
                "sources": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["topic"],
        },
    )
    register(
        "improve_text",
        _handle_improve_text,
        description="Edit a draft (typically a RAG answer) with citation-guard and sufficiency-aware refusal",
        parameters={
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Draft text to edit (usually a RAG answer).",
                },
                "instructions": {
                    "type": "string",
                    "description": "Plain-language editing instructions.",
                },
                "model": {
                    "type": "string",
                    "description": "Optional LLM override (e.g. deepseek-chat).",
                },
                "citation_guard": {
                    "type": "boolean",
                    "description": "Enforce [N] preservation (default true).",
                },
                "allow_added_citations": {
                    "type": "boolean",
                    "description": "Permit new [N] references (default false).",
                },
            },
            "required": ["text", "instructions"],
        },
    )
    register(
        "save_draft",
        _handle_save_draft,
        description="Persist a draft (state=draft) with provenance metadata for later review/publish",
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "title": {"type": "string"},
                "topic": {"type": "string"},
                "query": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "citations": {"type": "array", "items": {"type": "object"}},
                "provenance": {"type": "object"},
                "draft_id": {"type": "string"},
            },
            "required": ["text"],
        },
    )
    register(
        "mark_reviewed",
        _handle_mark_reviewed,
        description="Transition a draft from `draft` to `reviewed` (freezes content for publish)",
        parameters={
            "type": "object",
            "properties": {
                "draft_id": {"type": "string"},
                "reviewer": {"type": "string"},
            },
            "required": ["draft_id"],
        },
    )
    register(
        "publish_note",
        _handle_publish_note,
        description="Publish a reviewed draft to canonical Markdown (+ optional Obsidian vault copy)",
        parameters={
            "type": "object",
            "properties": {
                "draft_id": {"type": "string"},
                "obsidian": {"type": "boolean"},
            },
            "required": ["draft_id"],
        },
    )
    register(
        "export_pdf",
        _handle_export_pdf,
        description="Render a draft to PDF (Markdown → Unicode TTF + tables); no state transition",
        parameters={
            "type": "object",
            "properties": {
                "draft_id": {"type": "string"},
            },
            "required": ["draft_id"],
        },
    )


def register(
    name: str,
    handler: ToolHandler,
    *,
    description: str = "",
    parameters: dict[str, Any] | None = None,
) -> None:
    _REGISTRY[name] = {
        "handler": handler,
        "description": description,
        "parameters": parameters or {"type": "object", "properties": {}, "required": []},
    }


def list_tool_names() -> list[str]:
    _register_defaults()
    return sorted(_REGISTRY.keys())


def list_tools() -> list[dict[str, Any]]:
    _register_defaults()
    return [
        {
            "name": name,
            "description": meta["description"],
            "parameters": meta["parameters"],
        }
        for name, meta in sorted(_REGISTRY.items())
    ]


def execute(name: str, args: dict[str, Any] | None = None) -> ToolResult:
    _register_defaults()
    if name not in _REGISTRY:
        return ToolResult.failure(
            f"Unknown tool: {name}",
            error_code="unknown_tool",
            tool=name,
        )
    payload = args if args is not None else {}
    if not isinstance(payload, dict):
        return ToolResult.failure(
            "Tool args must be a JSON object",
            error_code="invalid_args",
            tool=name,
        )
    try:
        return _REGISTRY[name]["handler"](payload)
    except Exception as e:
        return ToolResult.failure(
            str(e),
            error_code="tool_error",
            tool=name,
        )
