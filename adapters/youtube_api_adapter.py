# health_rag_v6/adapters/youtube_api_adapter.py
# YouTube Data API v3 — list all videos on a channel (uploads playlist).

"""
adapters.youtube_api_adapter
============================

Uses ``YOUTUBE_API_KEY`` to enumerate public videos on a channel via the
``uploads`` playlist (official API, paginated).

Env: ``YOUTUBE_API_KEY`` (Google Cloud → YouTube Data API v3).
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests

_API_BASE = "https://www.googleapis.com/youtube/v3"
_DEFAULT_TIMEOUT = 30
_PAGE_SIZE = 50


class YouTubeApiError(Exception):
    """Raised when the YouTube Data API returns an error."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def api_key() -> str:
    return (os.getenv("YOUTUBE_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()


def _get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    key = api_key()
    if not key:
        raise YouTubeApiError("YOUTUBE_API_KEY is not set")
    q = dict(params)
    q["key"] = key
    try:
        resp = requests.get(f"{_API_BASE}/{path}", params=q, timeout=_DEFAULT_TIMEOUT)
    except requests.RequestException as exc:
        raise YouTubeApiError(str(exc)) from exc
    if resp.status_code == 403:
        raise YouTubeApiError(resp.text[:400] or "Forbidden (quota or API disabled)", status_code=403)
    if not resp.ok:
        raise YouTubeApiError(resp.text[:400] or f"HTTP {resp.status_code}", status_code=resp.status_code)
    data = resp.json()
    if not isinstance(data, dict):
        raise YouTubeApiError("Unexpected API response")
    return data


def parse_channel_ref(ref: str) -> str:
    """Normalize user input to channel id, @handle, or legacy username slug."""
    raw = (ref or "").strip()
    if not raw:
        raise YouTubeApiError("Empty channel reference")
    if raw.startswith("@"):
        return raw
    if re.fullmatch(r"UC[\w-]{20,}", raw):
        return raw
    if not raw.startswith("http"):
        return f"@{raw.lstrip('@')}"
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if "youtu" not in host:
        raise YouTubeApiError(f"Not a YouTube URL: {ref}")
    path = (parsed.path or "").strip("/")
    if path.startswith("channel/"):
        return path.split("/", 1)[1].split("/")[0]
    if path.startswith("@"):
        return path.split("/")[0]
    if path.startswith("c/"):
        return f"@{path.split('/', 1)[1].split('/')[0]}"
    if path.startswith("user/"):
        return path.split("/", 1)[1].split("/")[0]
    qs = parse_qs(parsed.query or "")
    if qs.get("channel_id"):
        return qs["channel_id"][0]
    raise YouTubeApiError(f"Cannot parse channel from URL: {ref}")


def resolve_channel_id(channel_ref: str) -> tuple[str, str]:
    """Return ``(channel_id, channel_title)``."""
    ref = parse_channel_ref(channel_ref)
    if ref.startswith("@"):
        handle = ref.lstrip("@")
        data = _get(
            "channels",
            {"part": "id,snippet", "forHandle": handle, "maxResults": 1},
        )
    elif ref.startswith("UC"):
        data = _get(
            "channels",
            {"part": "id,snippet", "id": ref, "maxResults": 1},
        )
    else:
        data = _get(
            "channels",
            {"part": "id,snippet", "forUsername": ref, "maxResults": 1},
        )
    items = data.get("items") or []
    if not items:
        raise YouTubeApiError(f"Channel not found: {channel_ref}")
    item = items[0]
    cid = str(item.get("id") or "").strip()
    title = str((item.get("snippet") or {}).get("title") or cid).strip()
    if not cid:
        raise YouTubeApiError(f"Channel id missing for: {channel_ref}")
    return cid, title


def uploads_playlist_id(channel_id: str) -> str:
    data = _get(
        "channels",
        {"part": "contentDetails", "id": channel_id, "maxResults": 1},
    )
    items = data.get("items") or []
    if not items:
        raise YouTubeApiError(f"No channel details for {channel_id}")
    related = (items[0].get("contentDetails") or {}).get("relatedPlaylists") or {}
    uploads = str(related.get("uploads") or "").strip()
    if not uploads:
        raise YouTubeApiError(f"Uploads playlist not found for {channel_id}")
    return uploads


def list_channel_videos(
    channel_ref: str,
    *,
    max_videos: int | None = None,
) -> list[dict[str, str]]:
    """List public uploads on a channel.

    Returns dicts: ``video_id``, ``url``, ``title``, ``published_at``, ``channel_id``.
    """
    channel_id, channel_title = resolve_channel_id(channel_ref)
    playlist_id = uploads_playlist_id(channel_id)
    cap = max_videos if max_videos and max_videos > 0 else None
    out: list[dict[str, str]] = []
    page_token: str | None = None

    while True:
        params: dict[str, Any] = {
            "part": "snippet,contentDetails",
            "playlistId": playlist_id,
            "maxResults": _PAGE_SIZE,
        }
        if page_token:
            params["pageToken"] = page_token
        data = _get("playlistItems", params)
        for item in data.get("items") or []:
            snippet = item.get("snippet") or {}
            vid = str(snippet.get("resourceId", {}).get("videoId") or "").strip()
            if not vid:
                continue
            title = str(snippet.get("title") or vid).strip()
            published = str(snippet.get("publishedAt") or "").strip()
            out.append({
                "video_id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": title,
                "published_at": published,
                "channel_id": channel_id,
                "channel_title": channel_title,
            })
            if cap and len(out) >= cap:
                return out
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return out


def videos_to_topic_sources(
    videos: list[dict[str, str]],
    *,
    mode: str = "per_video",
    channel_url: str = "",
) -> list[dict[str, Any]]:
    """Build ``custom_topics`` youtube source entries."""
    mode = (mode or "per_video").strip().lower()
    if mode == "channel":
        url = (channel_url or "").strip()
        if not url and videos:
            cid = videos[0].get("channel_id", "")
            url = f"https://www.youtube.com/channel/{cid}" if cid else ""
        if not url:
            raise YouTubeApiError("channel mode requires --channel-url or videos with channel_id")
        name = (videos[0].get("channel_title") if videos else "YouTube channel") or "YouTube channel"
        return [{
            "type": "youtube",
            "url": url,
            "name": name[:120],
            "max_videos": len(videos) or 9999,
        }]
    sources: list[dict[str, Any]] = []
    for v in videos:
        sources.append({
            "type": "youtube",
            "url": v["url"],
            "name": (v.get("title") or v["video_id"])[:120],
            "max_videos": 1,
        })
    return sources
