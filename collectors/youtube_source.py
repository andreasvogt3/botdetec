"""Lightweight YouTube target parser (pure stdlib, no googleapiclient import).

Safe to import from ``database/db_client.py`` or ``app.py`` without pulling in
Google API discovery clients.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

DEFAULT_SHORT_MAX_SECONDS = 180

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_SCHEME_RE = re.compile(r"^https?://", re.IGNORECASE)
_VIDEO_PATH_PREFIXES = ("shorts", "live", "embed")


def _parse_youtube_url(raw: str) -> tuple[str, str] | None:
    """Extract a YouTube target tuple from a full or schemeless YouTube URL."""
    candidate_url = raw
    lowered = candidate_url.lower()
    if not _SCHEME_RE.match(candidate_url) and ("youtube.com" in lowered or "youtu.be" in lowered):
        candidate_url = f"https://{candidate_url}"

    parsed = urlparse(candidate_url)
    host = (parsed.hostname or "").lower()
    path_parts = [p for p in parsed.path.split("/") if p]

    if "youtu.be" in host and path_parts and VIDEO_ID_RE.match(path_parts[0]):
        return ("video_id", path_parts[0])

    if "youtube.com" not in host:
        return None

    qs = parse_qs(parsed.query)
    if qs.get("v") and VIDEO_ID_RE.match(qs["v"][0]):
        return ("video_id", qs["v"][0])

    if not path_parts:
        return None

    first = path_parts[0]
    if first in _VIDEO_PATH_PREFIXES and len(path_parts) >= 2 and VIDEO_ID_RE.match(path_parts[1]):
        return ("video_id", path_parts[1])
    if first == "channel" and len(path_parts) >= 2 and CHANNEL_ID_RE.match(path_parts[1]):
        return ("channel_id", path_parts[1])
    if first.startswith("@"):
        return ("handle", first)
    return None


def parse_youtube_target(target: str) -> tuple[str, str]:
    """Classify a YouTube user input into ('video_id' | 'channel_id' | 'handle', value).

    Supports:
    - Video IDs (11 chars) and Video URLs (watch?v=..., youtu.be/..., /shorts/..., /live/..., /embed/...)
    - Channel Handles (@name) and Channel Handle URLs (youtube.com/@name)
    - Channel IDs (UC...) and Channel URLs (youtube.com/channel/UC...)
    """
    raw = (target or "").strip()
    if not raw:
        raise ValueError("YouTube target must not be empty.")

    if raw.startswith("@"):
        clean_handle = raw.split("/", 1)[0].strip()
        if len(clean_handle) < 2:
            raise ValueError(f"Invalid YouTube handle: '{target}'")
        return ("handle", clean_handle)

    if CHANNEL_ID_RE.match(raw):
        return ("channel_id", raw)

    if VIDEO_ID_RE.match(raw):
        return ("video_id", raw)

    parsed_url = _parse_youtube_url(raw)
    if parsed_url is not None:
        return parsed_url

    raise ValueError(
        f"Could not parse YouTube target '{target}'. Provide a Video ID/URL, @Handle, Channel URL, or Channel ID (UC...)."
    )
