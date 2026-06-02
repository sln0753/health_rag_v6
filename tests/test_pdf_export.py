# health_rag_v6/tests/test_pdf_export.py
# Tests for the markdown parser inside adapters.pdf_export + smoke for write_pdf.

import importlib.util

import pytest

from adapters import pdf_export

_FPDF_AVAILABLE = importlib.util.find_spec("fpdf") is not None
_FONT_AVAILABLE = pdf_export.find_unicode_font() is not None


def test_sanitize_strips_markdown_emphasis_and_links():
    assert pdf_export.sanitize_pdf_text("**жирный** text") == "жирный text"
    assert pdf_export.sanitize_pdf_text("*наклон*") == "наклон"
    assert pdf_export.sanitize_pdf_text("[Wiki](https://x.com)") == "Wiki"
    assert pdf_export.sanitize_pdf_text("") == ""


def test_parse_md_table_lines_skips_separator():
    rows = pdf_export.parse_md_table_lines([
        "| A | B |",
        "|---|---|",
        "| 1 | 2 |",
    ])
    assert rows == [["A", "B"], ["1", "2"]]


def test_parse_markdown_blocks_basic():
    text = """# H1
## H2
### H3

paragraph one

- li a
- li b

1. ordered one

---

| col1 | col2 |
|------|------|
| a    | b    |
"""
    blocks = pdf_export.parse_markdown_blocks(text)
    kinds = [b[0] for b in blocks]
    assert kinds[:3] == ["h1", "h2", "h3"]
    assert "p" in kinds
    assert kinds.count("li") == 2
    assert "oli" in kinds
    assert "hr" in kinds
    table_block = next(b for b in blocks if b[0] == "table")
    assert table_block[1] == [["col1", "col2"], ["a", "b"]]


def test_table_col_widths_balances_columns():
    rows = [["A", "B", "C"], ["short", "medium long entry", "C"]]
    widths = pdf_export.table_col_widths(rows, total_w=180.0)
    assert len(widths) == 3
    assert abs(sum(widths) - 180.0) < 0.01
    assert all(w > 0 for w in widths)


def test_table_col_widths_empty_input():
    assert pdf_export.table_col_widths([[]], total_w=100.0) == ()


def test_find_unicode_font_returns_path_or_none():
    result = pdf_export.find_unicode_font()
    assert result is None or result.exists()


@pytest.mark.skipif(
    not (_FPDF_AVAILABLE and _FONT_AVAILABLE),
    reason="Requires fpdf + a Unicode TTF font on the host",
)
def test_write_pdf_smoke(tmp_path):
    out = tmp_path / "out.pdf"
    pdf_export.write_pdf("# Заголовок\n\nТекст с [1] ссылкой.", out, title="Demo")
    assert out.exists()
    assert out.read_bytes().startswith(b"%PDF-")


def test_write_pdf_raises_when_no_font(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_export, "find_unicode_font", lambda: None)
    with pytest.raises(pdf_export.PdfFontNotFound):
        pdf_export.write_pdf("# Hi", tmp_path / "x.pdf", title="t")
