# health_rag_v6/services/publish_service.py
# Publish FSM: save_draft → mark_reviewed → publish_note + export_pdf side-channel.

"""
services.publish_service
========================

Three-state publish pipeline (ADR-006):

```
              save_draft                mark_reviewed              publish_note
HTTP/agent ──────────────►  draft  ────────────────►  reviewed  ─────────────►  canonical
                              │
                              └── export_pdf (any state, no transition)
```

Design points
-------------
- **No magic in the orchestrator.** Each transition is a thin pure
  function that returns a structured dict (``ok`` + ``reason`` +
  ``draft.to_dict()``). The tool_registry maps reasons to stable error
  codes (``publish_*``).
- **Atomic disk writes.** Canonical artefacts (Markdown, Obsidian copy,
  PDF) are produced via dedicated adapters
  (:mod:`adapters.draft_store`, :mod:`adapters.pdf_export`).
- **Obsidian is opt-in.** If ``OBSIDIAN_VAULT`` is unset or missing, the
  publish step still writes the canonical Markdown under
  ``RAG_DATA_DIR/results/<id>.md`` and returns ``obsidian_path=""``
  with a warning. We never fail the publish because of a missing vault.
- **PDF font missing → soft fail.** ``export_pdf`` returns
  ``reason="pdf_font_missing"`` instead of raising, so the planner gets
  a clear branch.

Return shape (all five entry points)::

    {
      "ok":      bool,
      "reason":  str,   # "ok" | "draft_not_found" | "invalid_transition" | "pdf_font_missing" | ...
      "draft":   dict,  # latest Draft.to_dict() (may be empty on errors)
      "warnings": list[str],
      "error":   str,
    }
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import bootstrap  # noqa: F401 — shared path

from adapters import pdf_export
from adapters.draft_store import DraftStore, get_default_store
from models.draft import Draft, VALID_STATES


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_filename(name: str, *, fallback: str) -> str:
    cleaned = "".join(c for c in (name or "") if c.isalnum() or c in "-_ ").strip()
    cleaned = cleaned.replace(" ", "_")
    return cleaned or fallback


def _results_dir() -> Path:
    explicit = os.getenv("RESULTS_DIR", "").strip()
    if explicit:
        return Path(explicit)
    base = os.getenv("RAG_DATA_DIR", "").strip()
    if base:
        return Path(base) / "results"
    return Path(__file__).resolve().parent.parent.parent / "data" / "results"


def _obsidian_root() -> Path | None:
    vault = os.getenv("OBSIDIAN_VAULT", "").strip()
    if not vault:
        return None
    return Path(vault).expanduser()


def _obsidian_category() -> str:
    return os.getenv("OBSIDIAN_CATEGORY", "Health/RAG").strip() or "Health/RAG"


# ──────────────────────────────────────────────────────────────────────────────
# save_draft
# ──────────────────────────────────────────────────────────────────────────────


def save_draft(
    *,
    text: str,
    title: str = "",
    topic: str = "",
    query: str = "",
    tags: list[str] | None = None,
    citations: list[dict[str, Any]] | None = None,
    provenance: dict[str, Any] | None = None,
    draft_id: str | None = None,
    store: DraftStore | None = None,
) -> dict[str, Any]:
    """Create or overwrite a draft (state=``draft``)."""
    body = (text or "").strip()
    if not body:
        return _error("empty_text", "Draft text must not be empty.")

    store = store or get_default_store()
    safe_id = (draft_id or "").strip() or _safe_filename(
        title or "", fallback=f"draft_{uuid.uuid4().hex[:8]}"
    )
    if store.exists(safe_id):
        existing = store.load(safe_id)
        if existing is not None and existing.state != "draft":
            return _error(
                "invalid_state_for_overwrite",
                f"Draft {safe_id} is in state {existing.state!r}; create a new id or publish it.",
                draft=existing,
            )

    now = _now_iso()
    draft = Draft(
        id=safe_id,
        title=(title or safe_id).strip(),
        text=body,
        state="draft",
        created_at=now,
        updated_at=now,
        topic=(topic or "").strip(),
        query=(query or "").strip(),
        tags=list(tags or []),
        citations=list(citations or []),
        provenance=dict(provenance or {}),
        history=[],
    )
    draft.append_history("created", details=f"title={draft.title}")
    store.save(draft)

    return _ok(draft)


# ──────────────────────────────────────────────────────────────────────────────
# update_draft (text/title edits while in `draft` state)
# ──────────────────────────────────────────────────────────────────────────────


def update_draft(
    *,
    draft_id: str,
    text: str | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
    citations: list[dict[str, Any]] | None = None,
    provenance: dict[str, Any] | None = None,
    store: DraftStore | None = None,
) -> dict[str, Any]:
    """Patch an existing ``draft`` (forbidden once reviewed)."""
    store = store or get_default_store()
    draft = store.load(draft_id)
    if draft is None:
        return _error("draft_not_found", f"Draft {draft_id} not found.")
    if draft.state != "draft":
        return _error(
            "invalid_transition",
            f"Draft is in state {draft.state!r}; only `draft` is editable.",
            draft=draft,
        )

    changed: list[str] = []
    if text is not None:
        new_text = text.strip()
        if not new_text:
            return _error("empty_text", "Patched text must not be empty.", draft=draft)
        if new_text != draft.text:
            draft.text = new_text
            changed.append("text")
    if title is not None and title.strip() and title != draft.title:
        draft.title = title.strip()
        changed.append("title")
    if tags is not None:
        new_tags = list(tags)
        if new_tags != draft.tags:
            draft.tags = new_tags
            changed.append("tags")
    if citations is not None:
        new_citations = list(citations)
        if new_citations != draft.citations:
            draft.citations = new_citations
            changed.append("citations")
    if provenance is not None:
        new_provenance = dict(provenance)
        if new_provenance != draft.provenance:
            draft.provenance = new_provenance
            changed.append("provenance")

    if changed:
        draft.append_history("edited", details=",".join(changed))
        store.save(draft)
    return _ok(draft)


# ──────────────────────────────────────────────────────────────────────────────
# mark_reviewed
# ──────────────────────────────────────────────────────────────────────────────


def mark_reviewed(
    *,
    draft_id: str,
    reviewer: str = "",
    store: DraftStore | None = None,
) -> dict[str, Any]:
    """Transition ``draft`` → ``reviewed``. Reviewed drafts are immutable."""
    store = store or get_default_store()
    draft = store.load(draft_id)
    if draft is None:
        return _error("draft_not_found", f"Draft {draft_id} not found.")
    if draft.state == "reviewed":
        return _ok(draft, warnings=["already in reviewed state"])
    if draft.state != "draft":
        return _error(
            "invalid_transition",
            f"Cannot review from state {draft.state!r}.",
            draft=draft,
        )

    draft.state = "reviewed"
    draft.append_history("reviewed", details=reviewer or "")
    store.save(draft)
    return _ok(draft)


# ──────────────────────────────────────────────────────────────────────────────
# publish_note (reviewed → canonical, writes md + optional obsidian)
# ──────────────────────────────────────────────────────────────────────────────


def publish_note(
    *,
    draft_id: str,
    obsidian: bool = True,
    store: DraftStore | None = None,
    write_text: Callable[[Path, str], None] | None = None,
) -> dict[str, Any]:
    """Transition ``reviewed`` → ``canonical``.

    Writes a canonical Markdown file (with YAML front-matter built from
    the draft's provenance) to ``RESULTS_DIR``. Optionally mirrors the
    same markdown into the Obsidian vault if ``OBSIDIAN_VAULT`` is set.
    """
    store = store or get_default_store()
    writer = write_text or _write_text_default
    draft = store.load(draft_id)
    if draft is None:
        return _error("draft_not_found", f"Draft {draft_id} not found.")
    if draft.state == "canonical":
        return _ok(draft, warnings=["already canonical"])
    if draft.state != "reviewed":
        return _error(
            "invalid_transition",
            f"Cannot publish from state {draft.state!r}; mark_reviewed first.",
            draft=draft,
        )

    body = draft.to_front_matter() + draft.text.rstrip() + "\n"
    safe_name = _safe_filename(draft.title or draft.id, fallback=draft.id)
    results_path = _results_dir() / f"{safe_name}.md"
    try:
        writer(results_path, body)
    except Exception as exc:
        return _error("write_failed", str(exc), draft=draft)
    draft.canonical_path = str(results_path)

    warnings: list[str] = []
    if obsidian:
        vault = _obsidian_root()
        if vault is None:
            warnings.append("OBSIDIAN_VAULT is not set; skipping vault copy.")
        elif not vault.exists():
            warnings.append(f"OBSIDIAN_VAULT path not found: {vault}")
        else:
            try:
                obs_path = _obsidian_path(vault, draft, safe_name)
                writer(obs_path, body)
                draft.obsidian_path = str(obs_path)
            except Exception as exc:
                warnings.append(f"Obsidian write failed: {exc}")

    draft.state = "canonical"
    draft.append_history(
        "published",
        details=f"canonical={draft.canonical_path}; obsidian={draft.obsidian_path or '-'}",
    )
    store.save(draft)
    return _ok(draft, warnings=warnings)


def _obsidian_path(vault: Path, draft: Draft, safe_name: str) -> Path:
    parts = [p for p in _obsidian_category().split("/") if p]
    if draft.topic:
        parts.append(draft.topic)
    folder = vault.joinpath(*parts)
    folder.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M")
    return folder / f"{timestamp}_{safe_name}.md"


def _write_text_default(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


# ──────────────────────────────────────────────────────────────────────────────
# export_pdf
# ──────────────────────────────────────────────────────────────────────────────


def export_pdf(
    *,
    draft_id: str,
    store: DraftStore | None = None,
    write_pdf_fn: Callable[..., Path] | None = None,
) -> dict[str, Any]:
    """Render the draft to PDF (does not change state)."""
    store = store or get_default_store()
    writer = write_pdf_fn or pdf_export.write_pdf
    draft = store.load(draft_id)
    if draft is None:
        return _error("draft_not_found", f"Draft {draft_id} not found.")

    safe_name = _safe_filename(draft.title or draft.id, fallback=draft.id)
    out_path = _results_dir() / f"{safe_name}.pdf"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        writer(draft.text, out_path, title=draft.query or draft.title)
    except pdf_export.PdfFontNotFound as exc:
        return _error("pdf_font_missing", str(exc), draft=draft)
    except Exception as exc:
        return _error("pdf_failed", str(exc), draft=draft)

    draft.pdf_path = str(out_path)
    draft.append_history("exported", details=f"pdf={out_path}")
    store.save(draft)
    return _ok(draft)


# ──────────────────────────────────────────────────────────────────────────────
# read helpers
# ──────────────────────────────────────────────────────────────────────────────


def get_draft(draft_id: str, *, store: DraftStore | None = None) -> dict[str, Any]:
    store = store or get_default_store()
    draft = store.load(draft_id)
    if draft is None:
        return _error("draft_not_found", f"Draft {draft_id} not found.")
    return _ok(draft)


def list_drafts(
    *,
    state: str | None = None,
    store: DraftStore | None = None,
) -> dict[str, Any]:
    if state is not None and state not in VALID_STATES:
        return _error("invalid_state_filter", f"state={state!r} is not one of {VALID_STATES}")
    store = store or get_default_store()
    drafts = [d.to_dict() for d in store.list(state=state)]
    return {
        "ok": True,
        "reason": "ok",
        "drafts": drafts,
        "count": len(drafts),
        "state_filter": state,
        "warnings": [],
        "error": "",
    }


# ──────────────────────────────────────────────────────────────────────────────
# result helpers
# ──────────────────────────────────────────────────────────────────────────────


def _ok(draft: Draft, *, warnings: list[str] | None = None) -> dict[str, Any]:
    return {
        "ok": True,
        "reason": "ok",
        "draft": draft.to_dict(),
        "warnings": list(warnings or []),
        "error": "",
    }


def _error(
    reason: str,
    message: str,
    *,
    draft: Draft | None = None,
) -> dict[str, Any]:
    return {
        "ok": False,
        "reason": reason,
        "draft": draft.to_dict() if draft is not None else {},
        "warnings": [],
        "error": message,
    }


__all__ = [
    "export_pdf",
    "get_draft",
    "list_drafts",
    "mark_reviewed",
    "publish_note",
    "save_draft",
    "update_draft",
]
