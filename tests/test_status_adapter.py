# health_rag_v6/tests/test_status_adapter.py
# Unit tests for document kind classification in status_adapter.

from adapters.status_adapter import (
    _infer_doc_content_kind,
    _merge_doc_kind,
)


def test_infer_doc_content_kind_from_index_scope():
    assert _infer_doc_content_kind({"index_scope": "oa_fulltext"}) == "full"
    assert _infer_doc_content_kind({"index_scope": "wiki_full"}) == "full"
    assert _infer_doc_content_kind({"index_scope": "abstract_only"}) == "abstract"


def test_infer_doc_content_kind_from_has_fulltext():
    assert _infer_doc_content_kind({"has_fulltext": "true"}) == "full"
    assert _infer_doc_content_kind({"oa_fulltext": "1"}) == "full"


def test_infer_doc_content_kind_from_source_heuristics():
    assert _infer_doc_content_kind({"source": "wikipedia"}) == "full"
    assert _infer_doc_content_kind({"source": "youtube"}) == "full"
    assert _infer_doc_content_kind({"source": "pubmed"}) == "abstract"
    assert _infer_doc_content_kind({"source": "arxiv"}) == "abstract"


def test_merge_doc_kind_prefers_full():
    assert _merge_doc_kind("abstract", "full") == "full"
    assert _merge_doc_kind("full", "abstract") == "full"
    assert _merge_doc_kind(None, "abstract") == "abstract"
