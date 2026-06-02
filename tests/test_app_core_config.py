# health_rag_v6/tests/test_core_config.py
# Contract tests for the centralised settings reader (core.config).

from app_core.config import Settings, get_settings, reload_settings
from version import APPLICATION_VERSION


def test_settings_application_version_matches_constant():
    s = reload_settings()
    assert isinstance(s, Settings)
    assert s.application_version == APPLICATION_VERSION


def test_settings_defaults_when_env_missing(monkeypatch):
    for var in (
        "V6_PORT",
        "AGENT_NAME",
        "DEEPSEEK_API_KEY",
        "OLLAMA_URL",
        "CUSTOM_TOPICS_FILE",
        "OUTPUT_DIR",
        "RAG_DATA_DIR",
        "OBSIDIAN_VAULT_PATH",
        "OBSIDIAN_CATEGORY",
        "TELEGRAM_BOT_TOKEN",
        "RETRIEVAL_MIN_CHUNKS",
        "RETRIEVAL_MAX_DISTANCE",
        "RETRIEVAL_DEFAULT_MODEL",
        "RETRIEVAL_N_RESULTS",
        "RETRIEVAL_MAX_TOKENS",
        "RETRIEVAL_TEMPERATURE",
        "EMBED_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)
    s = reload_settings()
    assert s.application_port == 8006
    assert s.application_name == "HealthRAG"
    assert s.ollama_url == "http://localhost:11434"
    assert s.embed_model == "bge-m3:latest"
    assert s.retrieval_min_chunks == 3
    assert s.retrieval_max_distance == 0.85
    assert s.retrieval_default_model == "qwen3.5:9b"
    assert s.retrieval_n_results == 16
    assert s.retrieval_max_tokens == 4096
    assert s.retrieval_temperature == 0.2
    assert s.obsidian_category == "Health"


def test_custom_topics_defaults_under_rag_data_dir(monkeypatch):
    monkeypatch.delenv("CUSTOM_TOPICS_FILE", raising=False)
    monkeypatch.delenv("TOPICS_FILE", raising=False)
    monkeypatch.delenv("RAG_DATA_DIR", raising=False)
    s = reload_settings()
    assert s.rag_data_dir is not None
    assert s.custom_topics_file == s.rag_data_dir / "custom_topics.json"


def test_settings_reads_port_env(monkeypatch):
    monkeypatch.setenv("V6_PORT", "8077")
    s = reload_settings()
    assert s.application_port == 8077


def test_settings_invalid_port_falls_back(monkeypatch):
    monkeypatch.setenv("V6_PORT", "not-a-number")
    s = reload_settings()
    assert s.application_port == 8006


def test_get_settings_returns_cached_instance(monkeypatch):
    monkeypatch.setenv("V6_PORT", "8088")
    s1 = reload_settings()
    s2 = get_settings()
    assert s1 is s2

    monkeypatch.setenv("V6_PORT", "8099")
    s3 = get_settings()
    assert s3 is s1
    assert s3.application_port == 8088

    s4 = reload_settings()
    assert s4.application_port == 8099


def test_settings_max_distance_invalid_falls_back(monkeypatch):
    monkeypatch.setenv("RETRIEVAL_MAX_DISTANCE", "nope")
    s = reload_settings()
    assert s.retrieval_max_distance == 0.85
