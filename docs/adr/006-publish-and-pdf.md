# ADR-006: Publish FSM (draft → reviewed → canonical) and PDF export

- **Status:** Accepted
- **Date:** 2026-05-28
- **PR:** PR-E (publish + PDF)
- **Related:** ADR-003 (retrieval_service), ADR-005 (citation guard)

## Context

v5.1 inherited a single ``save_result`` function that wrote markdown +
optional Obsidian + optional PDF in one shot. That mixed three concerns:

1. *Authoring* — capturing draft text + metadata (topic, query, citations).
2. *Validation* — making sure the content was reviewed before publishing.
3. *Distribution* — pushing the artefact into ``results/``, the Obsidian
   vault, and a PDF rendition.

The collapsing also meant Obsidian was a hidden side-effect: a user who
just wanted a draft on disk would silently get a vault copy.

PR-E separates these concerns and gives the orchestrator (and HTTP UI)
explicit transitions to drive.

## Decision

### 1. Three-state FSM

```
                save_draft                 mark_reviewed              publish_note
caller ──────────────────────►  draft  ─────────────────►  reviewed ─────────────►  canonical
                                  ▲                                                    │
                                  └────── update_draft (text/tags edits) ──────────────┘ no, edits forbidden
```

- ``draft`` is editable via ``update_draft``.
- ``reviewed`` is frozen; only ``publish_note`` (or ``export_pdf``) is
  allowed.
- ``canonical`` is terminal — the canonical Markdown file (and optional
  Obsidian copy) are emitted at this transition. The on-disk JSON
  record stays so we have a permanent audit log.

### 2. Independent PDF side-channel

``export_pdf`` works in any state and does **not** change the FSM. PDF
rendering shares the v5.1 Markdown parser verbatim (ported to
``adapters/pdf_export.py``) so output is identical to the legacy
``save_result(fmt="pdf")``. Missing Unicode font → soft error
``pdf_font_missing`` instead of an exception.

### 3. Obsidian is opt-in

``publish_note`` honours ``OBSIDIAN_VAULT`` / ``OBSIDIAN_CATEGORY`` from
env. When vault is unset or missing, we still publish the canonical
Markdown locally and return a warning. We never block publish on
Obsidian — vaults can disappear (mobile drives, syncthing) without
breaking the v5.1 pipeline.

### 4. YAML front-matter from provenance

Canonical Markdown files carry a YAML block built from the draft's
``provenance`` and ``citations`` (typed by ``models.provenance``). This
gives downstream consumers (RAG re-indexing, Obsidian plugins, parity
tests) a stable schema:

```yaml
---
id: …
title: "…"
state: canonical
created_at: …
updated_at: …
topic: …
query: "…"
tags: [rag, agent-v5.1]
citations:
  - num: 1
    source: pubmed
    title: "…"
    url: "…"
provenance:
  mode: vector
  model: qwen3.5:9b
  topics: "…"
---
```

### 5. Filesystem store

Drafts persist as JSON files (``adapters.draft_store.DraftStore``) under
``DRAFT_STORE_DIR`` (default ``RAG_DATA_DIR/drafts``). No database
dependency, trivial test isolation (point at ``tmp_path``), and a human
can ``cat`` the file to debug. Concurrency / multi-user scenarios are
out of scope for v5.1.

## Consequences

- ``save_result`` from v5.1 is replaced by ``save_draft`` + the new
  endpoints. The legacy ``save_result`` tool is left out of
  ``tool_defs.TOOL_DEFS`` and ``tool_registry``; the parity script
  (PR-F) marks this as an intentional behaviour change.
- The orchestrator gets four new tools (``save_draft``,
  ``mark_reviewed``, ``publish_note``, ``export_pdf``) and the agent
  prompt makes the new chain explicit (``query_rag → improve_text →
  save_draft → mark_reviewed → publish_note``).
- HTTP UIs (dashboard, Telegram, browser) can drive the FSM via
  ``POST /api/draft``, ``POST /api/draft/{id}/review``,
  ``/publish``, ``/export`` without touching the planner LLM.
- PDF rendering depends on FPDF + a TTF font on disk; we surface the
  missing-font case with a stable ``pdf_font_missing`` reason instead
  of an exception, so the planner can recover (e.g. fall back to
  Markdown export).

## Alternatives considered

- **Database-backed FSM.** Rejected — adds operational overhead for a
  single-user local system. JSON-on-disk is fine for v5.1.
- **Skip the ``reviewed`` state.** Rejected — without an explicit
  review checkpoint, the citation guard from ADR-005 has no place to
  enforce its decision before publishing to Obsidian.
- **Server-side HTML export.** Out of scope for v5.1; PDF parity with
  v5.1 is what users explicitly asked for.

## Test coverage

- `tests/test_publish.py` — FSM transitions, state validation, draft
  store load/save, Obsidian opt-in behaviour with injected writers.
- `tests/test_pdf_export.py` — Markdown block parser, table column
  widths, sanitiser, optional smoke test for the actual PDF writer
  (skipped when no Unicode font is on the host).
- `tests/test_publish_endpoints.py` — FastAPI TestClient covering all
  five draft endpoints + status code mapping.
- `tests/test_tool_registry.py` — dispatch of the four new tools and
  error code mapping (``save_draft_*`` / ``mark_reviewed_*`` /
  ``publish_note_*`` / ``export_pdf_*``).
