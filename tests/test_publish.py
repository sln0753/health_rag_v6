# health_rag_v6/tests/test_publish.py
# FSM transitions for services.publish_service + DraftStore persistence.

import json
from pathlib import Path

import pytest

from adapters.draft_store import DraftStore
from models.draft import Draft
from services import publish_service


@pytest.fixture
def store(tmp_path: Path) -> DraftStore:
    return DraftStore(root=tmp_path / "drafts")


def test_save_draft_creates_record(store: DraftStore):
    result = publish_service.save_draft(
        text="Митохондрии — это [1] органеллы.",
        title="Митохондрии",
        topic="mito",
        query="что такое митохондрии",
        tags=["rag", "agent-v5.1"],
        citations=[{"num": 1, "source": "pubmed", "title": "Wikipedia"}],
        provenance={"model": "qwen3.5:9b", "mode": "vector"},
        store=store,
    )
    assert result["ok"] is True
    draft = result["draft"]
    assert draft["state"] == "draft"
    assert draft["topic"] == "mito"
    assert draft["citations"][0]["num"] == 1
    assert store.exists(draft["id"])

    on_disk = store.load(draft["id"])
    assert on_disk is not None
    assert on_disk.text == "Митохондрии — это [1] органеллы."
    assert on_disk.history[0].action == "created"


def test_save_draft_empty_text_rejected(store: DraftStore):
    result = publish_service.save_draft(text="   ", store=store)
    assert result["ok"] is False
    assert result["reason"] == "empty_text"


def test_save_draft_reuses_id_only_in_draft_state(store: DraftStore):
    first = publish_service.save_draft(text="A", draft_id="note1", store=store)
    assert first["ok"] is True
    publish_service.mark_reviewed(draft_id="note1", store=store)

    second = publish_service.save_draft(text="B", draft_id="note1", store=store)
    assert second["ok"] is False
    assert second["reason"] == "invalid_state_for_overwrite"


def test_update_draft_patches_text_and_tags(store: DraftStore):
    saved = publish_service.save_draft(text="старый", store=store, title="x")["draft"]
    result = publish_service.update_draft(
        draft_id=saved["id"],
        text="новый текст",
        tags=["edited"],
        store=store,
    )
    assert result["ok"] is True
    assert result["draft"]["text"] == "новый текст"
    assert result["draft"]["tags"] == ["edited"]
    history_actions = [h["action"] for h in result["draft"]["history"]]
    assert "edited" in history_actions


def test_update_draft_blocked_after_review(store: DraftStore):
    saved = publish_service.save_draft(text="x", store=store)["draft"]
    publish_service.mark_reviewed(draft_id=saved["id"], store=store)
    result = publish_service.update_draft(
        draft_id=saved["id"],
        text="нельзя",
        store=store,
    )
    assert result["ok"] is False
    assert result["reason"] == "invalid_transition"


def test_mark_reviewed_transition(store: DraftStore):
    saved = publish_service.save_draft(text="x", store=store)["draft"]
    result = publish_service.mark_reviewed(
        draft_id=saved["id"], reviewer="sln", store=store
    )
    assert result["ok"] is True
    assert result["draft"]["state"] == "reviewed"
    history_actions = [h["action"] for h in result["draft"]["history"]]
    assert history_actions[-1] == "reviewed"


def test_mark_reviewed_idempotent_returns_warning(store: DraftStore):
    saved = publish_service.save_draft(text="x", store=store)["draft"]
    publish_service.mark_reviewed(draft_id=saved["id"], store=store)
    again = publish_service.mark_reviewed(draft_id=saved["id"], store=store)
    assert again["ok"] is True
    assert "already" in " ".join(again["warnings"]).lower()


def test_mark_reviewed_from_canonical_rejected(store: DraftStore, tmp_path: Path):
    saved = publish_service.save_draft(text="x", store=store)["draft"]
    publish_service.mark_reviewed(draft_id=saved["id"], store=store)
    written: list[tuple[Path, str]] = []
    publish_service.publish_note(
        draft_id=saved["id"],
        obsidian=False,
        store=store,
        write_text=lambda p, b: written.append((p, b)),
    )
    result = publish_service.mark_reviewed(draft_id=saved["id"], store=store)
    assert result["ok"] is False
    assert result["reason"] == "invalid_transition"


def test_publish_note_requires_reviewed_state(store: DraftStore):
    saved = publish_service.save_draft(text="x", store=store)["draft"]
    result = publish_service.publish_note(draft_id=saved["id"], obsidian=False, store=store)
    assert result["ok"] is False
    assert result["reason"] == "invalid_transition"


def test_publish_note_writes_canonical_markdown(monkeypatch, store: DraftStore, tmp_path: Path):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBSIDIAN_VAULT", raising=False)
    saved = publish_service.save_draft(
        text="Текст [1].",
        title="Заметка",
        topic="mito",
        query="что",
        tags=["rag"],
        citations=[{"num": 1, "source": "pubmed", "title": "T", "url": "https://x"}],
        provenance={"mode": "vector", "model": "qwen"},
        store=store,
    )["draft"]
    publish_service.mark_reviewed(draft_id=saved["id"], store=store)

    captured: dict[Path, str] = {}

    def fake_writer(path: Path, body: str) -> None:
        captured[path] = body

    result = publish_service.publish_note(
        draft_id=saved["id"],
        obsidian=False,
        store=store,
        write_text=fake_writer,
    )
    assert result["ok"] is True
    assert result["draft"]["state"] == "canonical"
    canonical_path = Path(result["draft"]["canonical_path"])
    assert canonical_path in captured
    body = captured[canonical_path]
    assert body.startswith("---\n")
    assert "citations:" in body
    assert "num: 1" in body
    assert "Текст [1]." in body


def test_publish_note_skips_obsidian_when_vault_unset(
    monkeypatch, store: DraftStore, tmp_path: Path
):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OBSIDIAN_VAULT", raising=False)
    saved = publish_service.save_draft(text="x", store=store)["draft"]
    publish_service.mark_reviewed(draft_id=saved["id"], store=store)
    result = publish_service.publish_note(
        draft_id=saved["id"],
        obsidian=True,
        store=store,
        write_text=lambda p, b: None,
    )
    assert result["ok"] is True
    assert result["draft"]["obsidian_path"] == ""
    assert any("OBSIDIAN_VAULT" in w for w in result["warnings"])


def test_publish_note_writes_obsidian_copy(monkeypatch, store: DraftStore, tmp_path: Path):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OBSIDIAN_VAULT", str(vault))
    monkeypatch.setenv("OBSIDIAN_CATEGORY", "Health/RAG")

    saved = publish_service.save_draft(
        text="Body [1].", title="Note", topic="mito", store=store
    )["draft"]
    publish_service.mark_reviewed(draft_id=saved["id"], store=store)
    captured: list[Path] = []
    publish_service.publish_note(
        draft_id=saved["id"],
        obsidian=True,
        store=store,
        write_text=lambda p, b: captured.append(p),
    )
    assert any(str(vault) in str(p) for p in captured)


def test_export_pdf_does_not_change_state(store: DraftStore, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    saved = publish_service.save_draft(text="x", store=store)["draft"]
    captured: dict[str, object] = {}

    def fake_writer(text, out_path, *, title=""):
        captured["text"] = text
        captured["out_path"] = out_path
        captured["title"] = title
        out_path.write_bytes(b"%PDF-1.4 fake")
        return out_path

    result = publish_service.export_pdf(
        draft_id=saved["id"], store=store, write_pdf_fn=fake_writer
    )
    assert result["ok"] is True
    assert result["draft"]["state"] == "draft"  # unchanged
    pdf_path = Path(result["draft"]["pdf_path"])
    assert pdf_path.read_bytes().startswith(b"%PDF")


def test_export_pdf_handles_missing_font(store: DraftStore, monkeypatch, tmp_path: Path):
    from adapters import pdf_export

    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))
    saved = publish_service.save_draft(text="x", store=store)["draft"]

    def boom(*args, **kwargs):
        raise pdf_export.PdfFontNotFound("no font available")

    result = publish_service.export_pdf(
        draft_id=saved["id"], store=store, write_pdf_fn=boom
    )
    assert result["ok"] is False
    assert result["reason"] == "pdf_font_missing"


def test_get_draft_not_found(store: DraftStore):
    result = publish_service.get_draft("missing", store=store)
    assert result["ok"] is False
    assert result["reason"] == "draft_not_found"


def test_list_drafts_filter_by_state(store: DraftStore):
    a = publish_service.save_draft(text="A", draft_id="a", store=store)["draft"]
    publish_service.save_draft(text="B", draft_id="b", store=store)
    publish_service.mark_reviewed(draft_id=a["id"], store=store)

    drafts = publish_service.list_drafts(state="draft", store=store)
    assert drafts["ok"] is True
    assert drafts["count"] == 1
    assert drafts["drafts"][0]["id"] == "b"

    reviewed = publish_service.list_drafts(state="reviewed", store=store)
    assert reviewed["count"] == 1
    assert reviewed["drafts"][0]["id"] == "a"


def test_list_drafts_invalid_state_filter(store: DraftStore):
    result = publish_service.list_drafts(state="nonsense", store=store)
    assert result["ok"] is False
    assert result["reason"] == "invalid_state_filter"


def test_draft_store_load_handles_broken_json(tmp_path: Path):
    store = DraftStore(root=tmp_path)
    (tmp_path / "broken.json").write_text("{ this is not json", encoding="utf-8")
    assert store.load("broken") is None


def test_draft_from_dict_roundtrip():
    draft = Draft(
        id="x",
        title="T",
        text="body [1]",
        state="draft",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
        topic="mito",
        tags=["rag"],
        citations=[{"num": 1, "source": "pubmed"}],
        provenance={"mode": "vector"},
    )
    raw = json.dumps(draft.to_dict(), ensure_ascii=False)
    rebuilt = Draft.from_dict(json.loads(raw))
    assert rebuilt.text == draft.text
    assert rebuilt.citations == draft.citations
    assert rebuilt.provenance == draft.provenance


def test_draft_front_matter_includes_citations_and_provenance():
    draft = Draft(
        id="x",
        title="Demo",
        text="body",
        state="reviewed",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
        topic="mito",
        query="что",
        tags=["rag"],
        citations=[{"num": 1, "source": "pubmed", "title": "P", "url": "u"}],
        provenance={"mode": "vector", "model": "qwen"},
    )
    fm = draft.to_front_matter()
    assert fm.startswith("---")
    assert "id: x" in fm
    assert "citations:" in fm
    assert "provenance:" in fm
    assert fm.endswith("---\n")
