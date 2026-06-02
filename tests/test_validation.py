# health_rag_v6/tests/test_validation.py
# Unit tests for services.validation_service (citation regex, diff, sufficiency markers).

from services.validation_service import (
    ValidationResult,
    build_citation_diff,
    detect_sufficiency_refusal,
    extract_citations,
    has_citations,
    validate_citations_preserved,
)


def test_extract_citations_empty():
    assert extract_citations("") == []
    assert extract_citations("   no markers here   ") == []


def test_extract_citations_sorted_unique():
    text = "alpha [3], beta [1] and gamma [3] then [12], [2]"
    assert extract_citations(text) == [1, 2, 3, 12]


def test_extract_citations_ignores_non_numeric():
    text = "[abc] and [12a] should not count, but [7] does"
    assert extract_citations(text) == [7]


def test_has_citations():
    assert has_citations("Important fact [1].")
    assert not has_citations("Plain text without markers.")
    assert not has_citations("")


def test_build_citation_diff_clean():
    diff = build_citation_diff("a [1] b [2]", "edited a [1] then b [2]")
    assert diff.is_clean
    assert diff.removed == ()
    assert diff.added == ()
    assert diff.preserved == (1, 2)


def test_build_citation_diff_removed_and_added():
    diff = build_citation_diff("a [1] b [2]", "rewrite [2] only and a new [9]")
    assert not diff.is_clean
    assert diff.removed == (1,)
    assert diff.added == (9,)
    assert diff.preserved == (2,)


def test_validate_citations_preserved_clean():
    verdict = validate_citations_preserved("[1] [2]", "edited [1] also [2]")
    assert isinstance(verdict, ValidationResult)
    assert verdict.ok
    assert verdict.reason == "ok"


def test_validate_citations_preserved_drop_rejected():
    verdict = validate_citations_preserved("[1] [2]", "rewrite [1] only")
    assert not verdict.ok
    assert verdict.reason == "citations_dropped"
    assert "2" in verdict.details


def test_validate_citations_preserved_added_rejected_by_default():
    verdict = validate_citations_preserved("[1]", "rewrite [1] and new [5]")
    assert not verdict.ok
    assert verdict.reason == "citations_invented"
    assert "5" in verdict.details


def test_validate_citations_preserved_added_allowed():
    verdict = validate_citations_preserved(
        "[1]",
        "rewrite [1] and new [5]",
        allow_added=True,
    )
    assert verdict.ok
    assert verdict.reason == "ok"


def test_detect_sufficiency_refusal_empty():
    verdict = detect_sufficiency_refusal("")
    assert not verdict.ok
    assert verdict.reason == "empty_input"


def test_detect_sufficiency_refusal_marker_russian():
    text = (
        "Недостаточно данных по теме акупунктура BL62. "
        "Сбор обновлён, попробуйте позже."
    )
    verdict = detect_sufficiency_refusal(text)
    assert not verdict.ok
    assert verdict.reason == "retrieval_insufficient"
    assert "Недостаточно данных" in verdict.details


def test_detect_sufficiency_refusal_marker_english():
    verdict = detect_sufficiency_refusal("not enough chunks to answer")
    assert not verdict.ok
    assert verdict.reason == "retrieval_insufficient"


def test_detect_sufficiency_refusal_passthrough_for_normal_text():
    verdict = detect_sufficiency_refusal("Митохондрии — органеллы клетки [1].")
    assert verdict.ok
    assert verdict.reason == "ok"


def test_validation_result_to_dict():
    payload = ValidationResult(ok=True, reason="ok", details="").to_dict()
    assert payload == {"ok": True, "reason": "ok", "details": ""}
