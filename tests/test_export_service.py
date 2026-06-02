# health_rag_v6/tests/test_export_service.py
# Unit tests for services.export_service.

from __future__ import annotations

from pathlib import Path

from services.export_service import save_query_result


def test_save_query_result_writes_local_file(tmp_path, monkeypatch):
    monkeypatch.setenv("QUERY_SAVE_DIR", str(tmp_path))
    monkeypatch.delenv("OBSIDIAN_VAULT", raising=False)
    monkeypatch.delenv("OBSIDIAN_VAULT_PATH", raising=False)

    info = save_query_result(
        "Ответ RAG по гребному тренажёру.",
        query="польза гребного тренажера",
        topic="rowing_machine_elderly",
        fmt="detailed",
    )

    assert info["ok"] is True
    assert info["saved_path"]
    path = Path(info["saved_path"])
    assert path.exists()
    assert path.read_text(encoding="utf-8") == "Ответ RAG по гребному тренажёру."
    assert info["saved_name"].startswith("rag_")


def test_save_query_result_skips_obsidian_by_default(tmp_path, monkeypatch):
    save_dir = tmp_path / "downloads"
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("QUERY_SAVE_DIR", str(save_dir))
    monkeypatch.setenv("OBSIDIAN_VAULT", str(vault))

    info = save_query_result("Только локальный txt.", query="тест", topic="demo")

    assert info["ok"] is True
    assert info["obsidian_path"] is None
    assert not list(vault.rglob("*.md"))


def test_save_query_result_writes_obsidian_copy(tmp_path, monkeypatch):
    save_dir = tmp_path / "downloads"
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("QUERY_SAVE_DIR", str(save_dir))
    monkeypatch.setenv("OBSIDIAN_VAULT", str(vault))
    monkeypatch.setenv("OBSIDIAN_CATEGORY", "Health/RAG")

    info = save_query_result(
        "Текст ответа.",
        query="тест",
        topic="demo_topic",
        obsidian=True,
    )

    assert info["ok"] is True
    assert info["obsidian_path"]
    obs_file = vault / info["obsidian_path"]
    assert obs_file.exists()
    text = obs_file.read_text(encoding="utf-8")
    assert "tags: [rag, health, health-rag-v6]" in text
    assert "## Запрос" in text
    assert "Текст ответа." in text