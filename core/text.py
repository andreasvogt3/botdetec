"""Shared text, timestamp, and filename normalization helpers."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_TRAILING_YT_ID_RE = re.compile(r"\s*\([A-Za-z0-9_-]{11}\)\s*$")
_API_KEY_RE = re.compile(r"(key=)[^&\s\"'>]+", re.IGNORECASE)


def redact_api_key(text: Any) -> str:
    """Mask ``key=...`` query parameters in API error/log strings."""
    return _API_KEY_RE.sub(r"\1***REDACTED***", str(text))


def parse_iso_datetime(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp string or datetime into a timezone-aware UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        normalized = str(value).strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def clean_hashtag(hashtag: str) -> str:
    """Normalize a hashtag string by stripping whitespace and leading '#'."""
    cleaned = hashtag.strip().lstrip("#").strip()
    if not cleaned:
        raise ValueError("Hashtag must not be empty.")
    return cleaned


def safe_filename_tag(value: str) -> str:
    """Create a filesystem-safe tag component for raw JSON filenames."""
    return _SAFE_FILENAME_RE.sub("_", value.strip())


def strip_trailing_video_id(label: str) -> str:
    """Remove trailing 11-char YouTube video IDs in parentheses from display labels."""
    return _TRAILING_YT_ID_RE.sub("", label.strip()).strip()
