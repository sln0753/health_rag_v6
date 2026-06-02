# health_rag_v6/tests/test_youtube_items_from_topics.py
# Per-source max_videos from custom_topics.json.

from services.youtube_service import youtube_items_from_topics


def test_youtube_items_from_topics_preserves_max_videos():
    catalog = {
        "fursov": {
            "sources": [
                {"type": "youtube", "url": "https://youtu.be/abc", "max_videos": 1},
                {"type": "youtube", "url": "https://www.youtube.com/c/channel", "max_videos": 200},
            ],
        },
    }
    items, skipped = youtube_items_from_topics(["fursov"], catalog=catalog)
    assert not skipped
    assert items[0]["max_videos"] == 1
    assert items[1]["max_videos"] == 200
