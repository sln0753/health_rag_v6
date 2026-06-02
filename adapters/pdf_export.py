# health_rag_v6/adapters/pdf_export.py
# Verbatim port of v5.1 Markdown→PDF renderer (DejaVu/Arial Unicode + table support).

"""
adapters.pdf_export
===================

The Markdown → PDF pipeline used by ``services.publish_service.export_pdf``.
Logic ported byte-for-byte from v5.1 ``agent_tools._write_pdf`` and its
helpers; the public surface is reorganised but the rendered output is
identical for any input Markdown.

Why "verbatim"
--------------
PDF export is a regression-sensitive cosmetic feature. Re-implementing
it from scratch would invalidate previously generated artefacts and
break user expectations. We keep the rendering identical and unit-test
only the structural parsing (markdown → blocks) — the font / page-layout
parts of FPDF are exercised by a single tolerant smoke test that
generates a small PDF and asserts the file header (``%PDF-``) is
written.

Font resolution
---------------
We look for a TTF that ships kyrillic glyphs in this order:

1. ``health_rag_v6/fonts/DejaVuSans.ttf``
2. ``health_knowledge_system/fonts/DejaVuSans.ttf`` (legacy v5.1 location)
3. ``/System/Library/Fonts/Supplemental/Arial Unicode.ttf`` (macOS)
4. ``/Library/Fonts/Arial Unicode.ttf``
5. ``/System/Library/Fonts/Supplemental/Arial.ttf``

If none is found, :func:`write_pdf` raises :class:`PdfFontNotFound` —
the calling service surfaces this as ``pdf_font_missing`` so users get
a clear remediation step.
"""

from __future__ import annotations

import re
from pathlib import Path

import bootstrap  # noqa: F401 — shared path


class PdfFontNotFound(RuntimeError):
    """Raised when no Unicode TTF font is available on the host."""


_V6_DIR = Path(__file__).resolve().parent.parent
_SHARED_ROOT = _V6_DIR.parent
_FONT_CANDIDATES: tuple[Path, ...] = (
    _V6_DIR / "fonts" / "DejaVuSans.ttf",
    _SHARED_ROOT / "fonts" / "DejaVuSans.ttf",
    _SHARED_ROOT / "health_rag_v5_1" / "fonts" / "DejaVuSans.ttf",
    Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    Path("/Library/Fonts/Arial Unicode.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
)


# ──────────────────────────────────────────────────────────────────────────────
# Markdown parsing (pure functions — easy to unit-test)
# ──────────────────────────────────────────────────────────────────────────────


def find_unicode_font() -> Path | None:
    """Return the first font path that exists, or ``None``."""
    for candidate in _FONT_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def sanitize_pdf_text(text: str) -> str:
    """Strip simple Markdown emphasis / links for PDF output."""
    s = (text or "").strip()
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"\*(.+?)\*", r"\1", s)
    s = re.sub(r"\[(.+?)\]\(.+?\)", r"\1", s)
    return s


def parse_md_table_lines(lines: list[str]) -> list[list[str]]:
    """Convert a sequence of ``|cell|cell|`` lines into row lists."""
    rows: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        if re.match(r"^\|[\s\-:|]+\|$", stripped):
            continue
        cells = [sanitize_pdf_text(c) for c in stripped.strip("|").split("|")]
        rows.append(cells)
    return rows


def parse_markdown_blocks(text: str) -> list[tuple[str, object]]:
    """Tokenise Markdown into ``(kind, payload)`` blocks (h1/h2/h3/p/li/oli/hr/table)."""
    blocks: list[tuple[str, object]] = []
    lines = (text or "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("|") and "|" in stripped[1:]:
            tbl_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i])
                i += 1
            rows = parse_md_table_lines(tbl_lines)
            if rows:
                blocks.append(("table", rows))
            continue

        if stripped in ("---", "***", "___"):
            blocks.append(("hr", None))
            i += 1
            continue
        if line.startswith("# "):
            blocks.append(("h1", sanitize_pdf_text(line[2:])))
            i += 1
            continue
        if line.startswith("## "):
            blocks.append(("h2", sanitize_pdf_text(line[3:])))
            i += 1
            continue
        if line.startswith("### "):
            blocks.append(("h3", sanitize_pdf_text(line[4:])))
            i += 1
            continue
        if stripped.startswith("- ") or stripped.startswith("* "):
            blocks.append(("li", sanitize_pdf_text(stripped[2:])))
            i += 1
            continue
        if re.match(r"^\d+\.\s", stripped):
            blocks.append(("oli", sanitize_pdf_text(re.sub(r"^\d+\.\s", "", stripped))))
            i += 1
            continue
        if stripped:
            blocks.append(("p", sanitize_pdf_text(stripped)))
        i += 1
    return blocks


def table_col_widths(rows: list[list[str]], total_w: float) -> tuple[float, ...]:
    """Approximate column proportions — citations get narrow columns, prose wider."""
    ncols = max((len(r) for r in rows), default=0)
    if ncols == 0:
        return ()
    weights: list[float] = []
    for c in range(ncols):
        lens = [len(row[c]) if c < len(row) else 0 for row in rows]
        avg_len = sum(lens) / len(rows) if rows else 0
        max_len = max(lens, default=0)
        sample = " ".join(row[c] if c < len(row) else "" for row in rows[1:3])
        if re.match(r"^(\[\d+\]\s*)+$", sample.strip()):
            weights.append(10)
        elif avg_len < 18 and max_len < 28:
            weights.append(12)
        else:
            weights.append(max(18, min(max_len, 55)))
    total = sum(weights) or 1
    return tuple(total_w * w / total for w in weights)


# ──────────────────────────────────────────────────────────────────────────────
# Actual PDF writer (FPDF wiring)
# ──────────────────────────────────────────────────────────────────────────────


def write_pdf(text: str, out_path: Path, *, title: str = "") -> Path:
    """Render Markdown ``text`` into a PDF at ``out_path``.

    Returns the resolved path on success.
    Raises :class:`PdfFontNotFound` if no Unicode TTF is available or
    if the ``fpdf`` package is missing on the host.
    """
    font_path = find_unicode_font()
    if font_path is None:
        raise PdfFontNotFound(
            "No Unicode TTF font found. Install DejaVu Sans or Arial Unicode and retry."
        )
    try:
        from fpdf import FPDF
        from fpdf.fonts import FontFace
    except ImportError as exc:
        raise PdfFontNotFound(
            "fpdf is not installed. Run `python3 -m pip install fpdf2` to enable PDF export."
        ) from exc

    pdf = FPDF()
    pdf.set_margins(12, 12, 12)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.add_font("Uni", "", str(font_path))
    pdf.add_font("Uni", "B", str(font_path))

    head_style = FontFace(family="Uni", emphasis="B", fill_color=(230, 230, 230))
    portrait = {"value": True}

    def content_width() -> float:
        return pdf.epw

    def write_para(data: str, size: int, h: float, bold: bool = False) -> None:
        pdf.set_font("Uni", "B" if bold else "", size)
        pdf.multi_cell(content_width(), h, data)

    def render_table(rows: list[list[str]]) -> None:
        ncols = max(len(r) for r in rows)
        rows = [r + [""] * (ncols - len(r)) for r in rows]
        wide = ncols >= 4
        if wide and portrait["value"]:
            pdf.add_page(orientation="L")
            portrait["value"] = False
        elif not wide and not portrait["value"]:
            pdf.add_page(orientation="P")
            portrait["value"] = True
        table_w = content_width()
        widths = table_col_widths(rows, table_w)
        font_size = 7 if wide else 8
        line_h = 4.5 if font_size <= 7 else 5.0
        pdf.set_font("Uni", "", font_size)
        with pdf.table(
            width=table_w,
            col_widths=widths,
            line_height=line_h,
            first_row_as_headings=True,
            headings_style=head_style,
        ) as table:
            for row in rows:
                tr = table.row()
                for cell in row:
                    tr.cell(cell)
        pdf.ln(4)

    if title:
        write_para(sanitize_pdf_text(title)[:200], 14, 8, bold=True)
        pdf.ln(2)

    for kind, data in parse_markdown_blocks(text):
        if kind == "h1":
            write_para(str(data), 14, 8, bold=True)
            pdf.ln(2)
        elif kind == "h2":
            write_para(str(data), 12, 7, bold=True)
            pdf.ln(2)
        elif kind == "h3":
            write_para(str(data), 11, 6, bold=True)
            pdf.ln(1)
        elif kind == "p":
            write_para(str(data), 10, 5)
        elif kind == "li":
            write_para("• " + str(data), 10, 5)
        elif kind == "oli":
            write_para(str(data), 10, 5)
        elif kind == "hr":
            pdf.ln(3)
        elif kind == "table":
            render_table(data)  # type: ignore[arg-type]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_path))
    return out_path


__all__ = [
    "PdfFontNotFound",
    "find_unicode_font",
    "parse_markdown_blocks",
    "parse_md_table_lines",
    "sanitize_pdf_text",
    "table_col_widths",
    "write_pdf",
]
