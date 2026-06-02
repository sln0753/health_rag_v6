# health_rag_v6/models/draft.py
# Draft DTO + state enum for the publish FSM (PR-E).

"""
models.draft
============

Data model for the three-state publish pipeline:

```
        save_draft               mark_reviewed              publish_note
       ────────────►  draft  ────────────────►  reviewed  ───────────►  canonical
```

A draft can be edited (via `services.editor_service`) while in the
``draft`` state. ``mark_reviewed`` freezes the content; ``publish_note``
emits the canonical artefact (Obsidian + on-disk markdown).

YAML front-matter
-----------------
:meth:`Draft.to_front_matter` builds the YAML block embedded into the
canonical markdown file. The block carries provenance data straight from
:class:`models.provenance.Provenance` so downstream readers (Obsidian,
RAG indexer, etc.) can audit which sources backed which draft.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


VALID_STATES: tuple[str, ...] = ("draft", "reviewed", "canonical")
TERMINAL_STATE: str = "canonical"


@dataclass(frozen=True)
class DraftHistoryEntry:
    """One state transition entry in :attr:`Draft.history`."""

    at: str  # ISO-8601 UTC
    action: str  # "created" | "edited" | "reviewed" | "published" | "exported"
    details: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class Draft:
    """One drafted note tracked by the publish FSM."""

    id: str
    title: str
    text: str
    state: str
    created_at: str
    updated_at: str
    topic: str = ""
    query: str = ""
    tags: list[str] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    history: list[DraftHistoryEntry] = field(default_factory=list)
    canonical_path: str = ""
    pdf_path: str = ""
    obsidian_path: str = ""

    # ──────────────────────────────────────────────────────────────────
    # state transitions
    # ──────────────────────────────────────────────────────────────────

    def append_history(self, action: str, details: str = "") -> None:
        self.history.append(
            DraftHistoryEntry(
                at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                action=action,
                details=details,
            )
        )
        self.updated_at = self.history[-1].at

    def is_in_state(self, state: str) -> bool:
        return self.state == state

    # ──────────────────────────────────────────────────────────────────
    # serialisation
    # ──────────────────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["history"] = [h if isinstance(h, dict) else h.to_dict() for h in self.history]
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Draft":
        history = [
            DraftHistoryEntry(**h) if isinstance(h, dict) else h
            for h in (raw.get("history") or [])
        ]
        return cls(
            id=str(raw.get("id") or ""),
            title=str(raw.get("title") or ""),
            text=str(raw.get("text") or ""),
            state=str(raw.get("state") or "draft"),
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
            topic=str(raw.get("topic") or ""),
            query=str(raw.get("query") or ""),
            tags=list(raw.get("tags") or []),
            citations=list(raw.get("citations") or []),
            provenance=dict(raw.get("provenance") or {}),
            history=history,
            canonical_path=str(raw.get("canonical_path") or ""),
            pdf_path=str(raw.get("pdf_path") or ""),
            obsidian_path=str(raw.get("obsidian_path") or ""),
        )

    # ──────────────────────────────────────────────────────────────────
    # front matter
    # ──────────────────────────────────────────────────────────────────

    def to_front_matter(self) -> str:
        """Return a YAML front-matter block for the canonical markdown file."""
        lines: list[str] = ["---"]
        lines.append(f"id: {self.id}")
        lines.append(f"title: {_yaml_quote(self.title)}")
        lines.append(f"state: {self.state}")
        lines.append(f"created_at: {self.created_at}")
        lines.append(f"updated_at: {self.updated_at}")
        if self.topic:
            lines.append(f"topic: {self.topic}")
        if self.query:
            lines.append(f"query: {_yaml_quote(self.query)}")
        if self.tags:
            tags_inline = ", ".join(_yaml_quote(t) for t in self.tags)
            lines.append(f"tags: [{tags_inline}]")
        if self.citations:
            lines.append("citations:")
            for c in self.citations:
                num = c.get("num")
                src = c.get("source") or ""
                title = c.get("title") or ""
                url = c.get("url") or ""
                lines.append(
                    f"  - num: {num}\n"
                    f"    source: {_yaml_quote(src)}\n"
                    f"    title: {_yaml_quote(title)}\n"
                    f"    url: {_yaml_quote(url)}"
                )
        if self.provenance:
            lines.append("provenance:")
            for k, v in sorted(self.provenance.items()):
                if isinstance(v, (str, int, float, bool)):
                    lines.append(f"  {k}: {_yaml_quote(v) if isinstance(v, str) else v}")
                else:
                    lines.append(f"  {k}: {_yaml_quote(repr(v))}")
        lines.append("---")
        return "\n".join(lines) + "\n"


def _yaml_quote(value: Any) -> str:
    """Always-safe quoting for embedded YAML scalars (no parser deps)."""
    s = str(value)
    if not s:
        return '""'
    if any(ch in s for ch in (":", "#", "\n", "\"", "'", "[", "]", "{", "}", "*", "&")):
        escaped = s.replace("\\", "\\\\").replace("\"", "\\\"")
        return f'"{escaped}"'
    if s.strip() != s:
        return f'"{s}"'
    return s


__all__ = [
    "Draft",
    "DraftHistoryEntry",
    "TERMINAL_STATE",
    "VALID_STATES",
]
