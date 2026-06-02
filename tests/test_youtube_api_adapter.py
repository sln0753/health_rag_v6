# health_rag_v6/tests/test_youtube_api_adapter.py
# Unit tests for YouTube Data API adapter (mocked HTTP).

from adapters import youtube_api_adapter as yta


class _FakeResp:
    def __init__(self, payload, *, ok=True, status_code=200, text=""):
        self._payload = payload
        self.ok = ok
        self.status_code = status_code
        self.text = text

    def json(self):
        return self._payload


def test_parse_channel_ref_handle_and_url():
    assert yta.parse_channel_ref("@systeemtheories") == "@systeemtheories"
    assert yta.parse_channel_ref("https://www.youtube.com/c/systeemtheories") == "@systeemtheories"
    assert yta.parse_channel_ref("UCxyz123456789012345678") == "UCxyz123456789012345678"


def test_list_channel_videos_pagination(monkeypatch):
    calls: list[str] = []

    def fake_get(path, params):
        calls.append(path)
        if path == "channels" and "forHandle" in params:
            return {
                "items": [{
                    "id": "UCtestchannel00001",
                    "snippet": {"title": "Test Channel"},
                }],
            }
        if path == "channels" and params.get("part") == "contentDetails":
            return {
                "items": [{
                    "contentDetails": {
                        "relatedPlaylists": {"uploads": "UUuploads01"},
                    },
                }],
            }
        if path == "playlistItems":
            if not params.get("pageToken"):
                return {
                    "items": [
                        {
                            "snippet": {
                                "title": "Video A",
                                "publishedAt": "2024-01-01T00:00:00Z",
                                "resourceId": {"videoId": "vidA1111111"},
                            },
                        },
                    ],
                    "nextPageToken": "page2",
                }
            return {
                "items": [
                    {
                        "snippet": {
                            "title": "Video B",
                            "publishedAt": "2024-02-01T00:00:00Z",
                            "resourceId": {"videoId": "vidB2222222"},
                        },
                    },
                ],
            }
        raise AssertionError(f"unexpected path {path}")

    monkeypatch.setenv("YOUTUBE_API_KEY", "test-key")
    monkeypatch.setattr(yta, "_get", fake_get)

    videos = yta.list_channel_videos("@demo")
    assert len(videos) == 2
    assert videos[0]["video_id"] == "vidA1111111"
    assert videos[1]["url"].endswith("vidB2222222")
    assert calls.count("playlistItems") == 2


def test_videos_to_topic_sources_per_video_and_channel():
    vids = [
        {"video_id": "a", "url": "https://www.youtube.com/watch?v=a", "title": "A", "channel_id": "UCx"},
        {"video_id": "b", "url": "https://www.youtube.com/watch?v=b", "title": "B", "channel_id": "UCx"},
    ]
    per = yta.videos_to_topic_sources(vids, mode="per_video")
    assert len(per) == 2
    assert all(s["max_videos"] == 1 for s in per)

    ch = yta.videos_to_topic_sources(
        vids,
        mode="channel",
        channel_url="https://www.youtube.com/c/demo",
    )
    assert len(ch) == 1
    assert ch[0]["max_videos"] == 2
