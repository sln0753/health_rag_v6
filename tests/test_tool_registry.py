# health_rag_v6/tests/test_tool_registry.py
# Tool registry dispatch and discovery tests.

from unittest.mock import patch

from models.provenance import Citation, Provenance
from models.retrieval_trace import RetrievalTrace
from orchestrator.tool_registry import execute, list_tool_names, list_tools
from services.retrieval_service import AnswerResult


def _stub_answer_result(*, sufficient: bool = True, reason: str = "") -> AnswerResult:
    citations = (
        [Citation(num=1, source="pubmed", title="Demo")] if sufficient else []
    )
    trace = RetrievalTrace(
        query="q",
        mode="vector",
        n_requested=5,
        n_returned=1 if sufficient else 0,
        topics=[],
        top_score=0.9 if sufficient else 0.0,
        top_distance=0.1 if sufficient else 1.0,
        sufficient=sufficient,
        reason=reason,
        elapsed_ms=1,
        min_chunks=3,
        max_distance=0.85,
    )
    return AnswerResult(
        text="answer text" if sufficient else "refusal",
        sufficient=sufficient,
        reason=reason,
        citations=citations,
        provenance=Provenance.build(citations=citations, model="qwen3.5:9b", mode="vector"),
        trace=trace,
        elapsed_ms=1,
        model="qwen3.5:9b",
    )


def test_list_tools_includes_pr2_and_query_rag():
    names = list_tool_names()
    assert "get_status" in names
    assert "list_topics" in names
    assert "query_rag" in names
    tools = list_tools()
    assert len(tools) >= 3
    by_name = {t["name"]: t for t in tools}
    assert "description" in by_name["get_status"]
    assert by_name["list_topics"]["parameters"]["type"] == "object"
    qr_params = by_name["query_rag"]["parameters"]
    assert qr_params["type"] == "object"
    assert "question" in qr_params["properties"]
    assert "topics" in qr_params["properties"]
    assert qr_params["required"] == ["question"]


def test_list_tools_includes_pr_c_collect_family():
    names = list_tool_names()
    for tool in (
        "collect_articles",
        "collect_youtube",
        "collect_topic_autonomous",
        "ingest_pdf",
        "ingest_transcriptions",
    ):
        assert tool in names

    by_name = {t["name"]: t for t in list_tools()}
    assert by_name["collect_articles"]["parameters"]["required"] == ["topics"]
    assert by_name["collect_topic_autonomous"]["parameters"]["required"] == ["topic"]
    assert by_name["ingest_pdf"]["parameters"]["required"] == ["file_path"]
    assert by_name["ingest_transcriptions"]["parameters"]["required"] == ["folder"]


def test_execute_collect_articles_requires_topics():
    result = execute("collect_articles", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_collect_articles_delegates_to_service():
    with patch(
        "services.collect_service.collect_articles",
        return_value={
            "ok": True,
            "mode": "local",
            "summary": "Locally collected 5 chunks",
            "messages": [],
            "topics": ["mito"],
            "sources": ["pubmed"],
            "errors": [],
        },
    ) as patched:
        result = execute("collect_articles", {"topics": ["mito"], "max_per_query": 3})
    assert result.ok is True
    assert "Locally" in result.text
    assert result.data["mode"] == "local"
    _, kwargs = patched.call_args
    assert kwargs["topics"] == ["mito"]
    assert kwargs["max_per_query"] == 3


def test_execute_collect_youtube_requires_topics_or_urls():
    result = execute("collect_youtube", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_collect_youtube_delegates_to_service():
    with patch(
        "services.youtube_service.collect_youtube",
        return_value={
            "ok": True,
            "mode": "local",
            "topic": "mito",
            "summary": "YouTube ok",
            "errors": [],
        },
    ) as patched:
        result = execute(
            "collect_youtube",
            {"topics": ["mito"], "max_videos": 2, "lang": "ru"},
        )
    assert result.ok is True
    assert result.text == "YouTube ok"
    _, kwargs = patched.call_args
    assert kwargs["topics"] == ["mito"]
    assert kwargs["max_videos"] == 2
    assert kwargs["lang"] == "ru"


def test_execute_ingest_pdf_requires_path():
    result = execute("ingest_pdf", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_ingest_pdf_delegates_to_service():
    with patch(
        "services.ingestion_service.ingest_pdf",
        return_value={
            "ok": True,
            "mode": "local",
            "summary": "PDF загружен",
            "errors": [],
        },
    ) as patched:
        result = execute(
            "ingest_pdf",
            {"file_path": "/tmp/x.pdf", "topic": "mito", "title": "T", "ocr": False},
        )
    assert result.ok is True
    _, kwargs = patched.call_args
    assert kwargs["file_path"] == "/tmp/x.pdf"
    assert kwargs["topic"] == "mito"
    assert kwargs["title"] == "T"
    assert kwargs["ocr"] is False


def test_execute_ingest_transcriptions_requires_folder():
    result = execute("ingest_transcriptions", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_collect_topic_autonomous_requires_topic():
    result = execute("collect_topic_autonomous", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_list_tools_includes_improve_text():
    names = list_tool_names()
    assert "improve_text" in names
    by_name = {t["name"]: t for t in list_tools()}
    schema = by_name["improve_text"]["parameters"]
    assert schema["required"] == ["text", "instructions"]
    assert "citation_guard" in schema["properties"]


def test_execute_improve_text_requires_text_and_instructions():
    result = execute("improve_text", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"

    result = execute("improve_text", {"text": "x"})
    assert result.ok is False
    assert result.error_code == "invalid_args"

    result = execute("improve_text", {"text": "x", "instructions": " "})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_improve_text_accepted_path():
    from models.edit_result import CitationDiff, EditResult

    diff = CitationDiff(before=(1,), after=(1,), removed=(), added=(), preserved=(1,))
    stub = EditResult(
        text="Edited [1].",
        accepted=True,
        reason="ok",
        citation_diff=diff,
        warnings=[],
        prompt_mode="strict_citations",
        model="qwen3.5:9b",
        original_text="Original [1].",
    )
    with patch("services.editor_service.improve_text", return_value=stub) as patched:
        result = execute(
            "improve_text",
            {"text": "Original [1].", "instructions": "сократи", "model": "qwen3.5:9b"},
        )
    assert result.ok is True
    assert result.text == "Edited [1]."
    assert result.data["accepted"] is True
    assert result.data["citation_diff"]["preserved"] == [1]
    args, kwargs = patched.call_args
    assert args[0] == "Original [1]."
    assert args[1] == "сократи"
    assert kwargs["model"] == "qwen3.5:9b"
    assert kwargs["citation_guard"] is True


def test_execute_improve_text_rejected_returns_error_code():
    from models.edit_result import CitationDiff, EditResult

    diff = CitationDiff(before=(1, 2), after=(1,), removed=(2,), added=(), preserved=(1,))
    stub = EditResult(
        text="Original [1] и [2].",
        accepted=False,
        reason="citations_dropped",
        citation_diff=diff,
        warnings=["removed=[2]"],
        prompt_mode="strict_citations",
        model="qwen3.5:9b",
        original_text="Original [1] и [2].",
    )
    with patch("services.editor_service.improve_text", return_value=stub):
        result = execute(
            "improve_text",
            {"text": "Original [1] и [2].", "instructions": "rewrite"},
        )
    assert result.ok is False
    assert result.error_code == "edit_citations_dropped"
    assert result.data["accepted"] is False
    assert result.data["citation_diff"]["removed"] == [2]


def test_execute_collect_topic_autonomous_delegates_to_service():
    with patch(
        "services.autonomous_collect.collect_topic_autonomous",
        return_value={
            "ok": True,
            "topic": "mito",
            "plan_log": [],
            "collect": {"ok": True, "mode": "local"},
            "youtube": None,
            "errors": [],
            "summary": "Done",
        },
    ) as patched:
        result = execute(
            "collect_topic_autonomous",
            {"topic": "mito", "max_per_query": 5, "include_youtube": False},
        )
    assert result.ok is True
    _, kwargs = patched.call_args
    assert kwargs["topic"] == "mito"
    assert kwargs["include_youtube"] is False
    assert kwargs["max_per_query"] == 5


# ──────────────────────────────────────────────────────────────────────────────
# PR-E: save_draft / mark_reviewed / publish_note / export_pdf
# ──────────────────────────────────────────────────────────────────────────────


def test_list_tools_includes_publish_family():
    names = list_tool_names()
    for tool in ("save_draft", "mark_reviewed", "publish_note", "export_pdf"):
        assert tool in names
    by_name = {t["name"]: t for t in list_tools()}
    assert by_name["save_draft"]["parameters"]["required"] == ["text"]
    assert by_name["mark_reviewed"]["parameters"]["required"] == ["draft_id"]
    assert by_name["publish_note"]["parameters"]["required"] == ["draft_id"]
    assert by_name["export_pdf"]["parameters"]["required"] == ["draft_id"]


def test_execute_save_draft_invalid_args():
    result = execute("save_draft", {"text": "  "})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_save_draft_happy_path():
    stub_result = {
        "ok": True,
        "reason": "ok",
        "draft": {
            "id": "note1",
            "state": "draft",
            "title": "Note 1",
        },
        "warnings": [],
        "error": "",
    }
    with patch(
        "services.publish_service.save_draft", return_value=stub_result
    ) as patched:
        result = execute(
            "save_draft",
            {
                "text": "Body [1].",
                "title": "Note 1",
                "topic": "mito",
                "tags": ["rag"],
                "citations": [{"num": 1}],
                "provenance": {"mode": "vector"},
                "draft_id": "note1",
            },
        )
    assert result.ok is True
    assert "Draft saved" in result.text
    _, kwargs = patched.call_args
    assert kwargs["text"] == "Body [1]."
    assert kwargs["citations"] == [{"num": 1}]
    assert kwargs["provenance"] == {"mode": "vector"}
    assert kwargs["draft_id"] == "note1"


def test_execute_save_draft_rejected_returns_error_code():
    stub = {
        "ok": False,
        "reason": "invalid_state_for_overwrite",
        "draft": {"id": "x", "state": "reviewed"},
        "warnings": [],
        "error": "Draft x is reviewed",
    }
    with patch("services.publish_service.save_draft", return_value=stub):
        result = execute("save_draft", {"text": "x"})
    assert result.ok is False
    assert result.error_code == "save_draft_invalid_state_for_overwrite"


def test_execute_mark_reviewed_invalid_args():
    result = execute("mark_reviewed", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_mark_reviewed_happy_path():
    stub = {
        "ok": True,
        "reason": "ok",
        "draft": {"id": "x", "state": "reviewed"},
        "warnings": [],
        "error": "",
    }
    with patch(
        "services.publish_service.mark_reviewed", return_value=stub
    ) as patched:
        result = execute("mark_reviewed", {"draft_id": "x", "reviewer": "sln"})
    assert result.ok is True
    _, kwargs = patched.call_args
    assert kwargs["draft_id"] == "x"
    assert kwargs["reviewer"] == "sln"


def test_execute_publish_note_happy_path():
    stub = {
        "ok": True,
        "reason": "ok",
        "draft": {
            "id": "x",
            "state": "canonical",
            "canonical_path": "/tmp/results/x.md",
        },
        "warnings": [],
        "error": "",
    }
    with patch(
        "services.publish_service.publish_note", return_value=stub
    ) as patched:
        result = execute(
            "publish_note", {"draft_id": "x", "obsidian": False}
        )
    assert result.ok is True
    assert "/tmp/results/x.md" in result.text
    _, kwargs = patched.call_args
    assert kwargs["obsidian"] is False


def test_execute_publish_note_invalid_transition():
    stub = {
        "ok": False,
        "reason": "invalid_transition",
        "draft": {"id": "x", "state": "draft"},
        "warnings": [],
        "error": "review first",
    }
    with patch("services.publish_service.publish_note", return_value=stub):
        result = execute("publish_note", {"draft_id": "x"})
    assert result.ok is False
    assert result.error_code == "publish_note_invalid_transition"


def test_execute_export_pdf_invalid_args():
    result = execute("export_pdf", {})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_export_pdf_pdf_font_missing():
    stub = {
        "ok": False,
        "reason": "pdf_font_missing",
        "draft": {"id": "x"},
        "warnings": [],
        "error": "no font",
    }
    with patch("services.publish_service.export_pdf", return_value=stub):
        result = execute("export_pdf", {"draft_id": "x"})
    assert result.ok is False
    assert result.error_code == "export_pdf_pdf_font_missing"


def test_execute_unknown_tool():
    result = execute("nonexistent_tool", {})
    assert result.ok is False
    assert result.error_code == "unknown_tool"


def test_execute_get_status_ok():
    mock_status = {
        "server_ok": True,
        "db_chunks": 42,
        "topics": {},
        "topics_names": {},
        "topics_defined": 0,
        "chroma_dir": "/tmp/chroma",
        "mode": "shared_vector_store",
    }
    with patch("services.status_service._get_status_impl", return_value=mock_status):
        result = execute("get_status", {})
    assert result.ok is True
    assert result.data["db_chunks"] == 42


def test_execute_list_topics_ok():
    mock_topics = {
        "topics": [{"key": "a", "name_ru": "A"}],
        "count": 1,
        "catalog_paths": ["/tmp/custom_topics.json"],
    }
    with patch("services.topics_service.list_topics", return_value=mock_topics):
        result = execute("list_topics", {})
    assert result.ok is True
    assert result.data["count"] == 1


def test_execute_query_rag_blank_question_fails_fast():
    result = execute("query_rag", {"question": "   "})
    assert result.ok is False
    assert result.error_code == "invalid_args"


def test_execute_query_rag_sufficient_returns_payload():
    with patch(
        "services.retrieval_service.answer",
        return_value=_stub_answer_result(sufficient=True),
    ) as patched:
        result = execute(
            "query_rag",
            {"question": "что такое VEMP", "topics": ["mitochondria"], "n_results": 7},
        )
    assert result.ok is True
    assert result.text == "answer text"
    assert result.data["sufficient"] is True
    assert result.data["citations"][0]["num"] == 1
    assert result.data["provenance"]["model"] == "qwen3.5:9b"
    args, kwargs = patched.call_args
    assert args[0] == "что такое VEMP"
    assert kwargs["topics"] == ["mitochondria"]
    assert kwargs["n_results"] == 7


def test_execute_query_rag_insufficient_marks_failure():
    with patch(
        "services.retrieval_service.answer",
        return_value=_stub_answer_result(sufficient=False, reason="not_found"),
    ):
        result = execute("query_rag", {"question": "очень редкий вопрос"})
    assert result.ok is False
    assert result.error_code == "retrieval_not_found"
    assert result.data["sufficient"] is False
    assert result.data["reason"] == "not_found"
