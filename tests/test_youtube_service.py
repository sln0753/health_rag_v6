# health_rag_v6/tests/test_youtube_service.py
# Unit tests for services.youtube_service progress streaming.

import json
from dataclasses import dataclass

from services.youtube_service import (
    collect_youtube,
    ensure_topic_for_video,
    topic_key_from_video_title,
)


@dataclass
class _FakeTranscription:
    url: str
    title: str
    text: str
    lang: str = "en"
    video_id: str = "abc"


class _FakeIngestResult:
    def __init__(self, chunks: int = 2, skipped: bool = False):
        self.chunks_added = chunks
        self.skipped = skipped


class _FakeRunner:
    def __init__(self, transcriptions=None):
        self._transcriptions = transcriptions or [
            _FakeTranscription(
                url="https://youtu.be/abc",
                title="Acupuncture and Baihui Point",
                text="Sample transcript text.",
            )
        ]
        self.calls: list[tuple] = []

    def collect(self, url, topic="", name="", lang=None, max_videos=None):
        self.calls.append((url, topic, max_videos))
        return self._transcriptions


class _FakeAgent:
    def ingest_raw(self, **kwargs):
        return _FakeIngestResult(chunks=3)


def test_collect_youtube_streams_progress_per_video():
    progress: list[str] = []

    outcome = collect_youtube(
        youtube_urls=["https://www.youtube.com/watch?v=abc"],
        topic="baihui_acupoint",
        max_videos=2,
        runner_factory=lambda **_: _FakeRunner(),
        ingestion_agent=_FakeAgent(),
        progress_fn=progress.append,
    )

    assert outcome["ok"] is True
    assert outcome["added_chunks"] == 3
    assert outcome["videos_ingested"] == 1
    assert any("📺 [1/1]" in line for line in progress)
    assert any("✅ Acupuncture and Baihui Point" in line for line in progress)
    assert all(m in progress for m in outcome["messages"])


def test_collect_youtube_honours_should_stop():
    progress: list[str] = []

    outcome = collect_youtube(
        youtube_urls=[
            "https://www.youtube.com/watch?v=one",
            "https://www.youtube.com/watch?v=two",
        ],
        topic="baihui_acupoint",
        runner_factory=lambda **_: _FakeRunner(),
        ingestion_agent=_FakeAgent(),
        progress_fn=progress.append,
        should_stop=lambda: True,
    )

    assert outcome.get("stopped") is True
    assert outcome["added_chunks"] == 0
    assert any("⛔ Остановлено" in line for line in progress)
    assert not any("✅" in line for line in progress)


def test_collect_youtube_single_url_uses_video_title_as_topic(tmp_path, monkeypatch):
    topics_file = tmp_path / "custom_topics.json"
    topics_file.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("CUSTOM_TOPICS_FILE", str(topics_file))

    progress: list[str] = []
    video_url = "https://www.youtube.com/watch?v=xyz123"

    def fake_meta(_url: str):
        return {
            "url": video_url,
            "title": "Можно ли дышать по Виму Хофу каждый день?",
            "video_id": "xyz123",
        }

    outcome = collect_youtube(
        youtube_urls=[video_url],
        max_videos=1,
        runner_factory=lambda **_: _FakeRunner(),
        ingestion_agent=_FakeAgent(),
        progress_fn=progress.append,
        meta_fn=fake_meta,
    )

    assert outcome["ok"] is True
    expected_key = topic_key_from_video_title(
        "Можно ли дышать по Виму Хофу каждый день?",
        video_id="xyz123",
    )
    assert outcome["topic"] == expected_key
    assert any("📁 Тема из названия" in line for line in progress)

    catalog = json.loads(topics_file.read_text(encoding="utf-8"))
    assert expected_key in catalog
    assert catalog[expected_key]["name_ru"] == "Можно ли дышать по Виму Хофу каждый день?"
    assert catalog[expected_key]["sources"][0]["url"] == video_url


def test_topic_key_from_video_title_cyrillic():
    key = topic_key_from_video_title("Как использовать точку Бай-хуэй", video_id="abc")
    assert key
    assert "бай" in key or "хуэй" in key


def test_ensure_topic_for_video_skips_existing(tmp_path):
    topics_file = tmp_path / "custom_topics.json"
    topics_file.write_text(
        json.dumps({"demo": {"name_ru": "Demo", "sources": []}}, ensure_ascii=False),
        encoding="utf-8",
    )
    ensure_topic_for_video("demo", "New title", "https://youtu.be/x", catalog_path=topics_file)
    catalog = json.loads(topics_file.read_text(encoding="utf-8"))
    assert catalog["demo"]["name_ru"] == "Demo"
