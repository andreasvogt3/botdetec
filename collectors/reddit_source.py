"""Lightweight Reddit target parser & data-source resolver (no praw import).

Safe to import from ``app.py`` at UI startup without pulling in ``praw``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_USER_AGENT = "botdetec/1.0 (OSINT bot-detection research)"
VALID_REDDIT_SOURCES = ("auto", "api", "arctic_shift", "sample")

SOURCE_LABELS = {
    "api": "Reddit API (OAuth2)",
    "arctic_shift": "Arctic Shift (Live-API)",
    "sample": "Demo-Fallback",
}

_POST_URL_RE = re.compile(r"/comments/([a-z0-9]{4,12})(?:/|$)", re.IGNORECASE)
_SUB_URL_RE = re.compile(r"/r/([A-Za-z0-9_]{2,32})(?:/|$)")
_SAFE_SUB_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")
_SAFE_POST_ID_RE = re.compile(r"^[a-z0-9]{4,12}$", re.IGNORECASE)


@dataclass(frozen=True)
class RedditSourceStatus:
    """Resolved Reddit data source status for UI & CLI."""

    requested: str
    resolved: str  # "api" | "arctic_shift" | "sample"
    reason: str
    has_credentials: bool

    @property
    def label(self) -> str:
        return SOURCE_LABELS.get(self.resolved, self.resolved)


def _load_env() -> None:
    load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
    load_dotenv()


def normalize_reddit_source(source: Optional[str]) -> str:
    """Validate a ``REDDIT_DATA_SOURCE`` value; empty maps to ``auto``."""
    value = (source or "").strip().lower()
    if not value:
        return "auto"
    if value not in VALID_REDDIT_SOURCES:
        raise ValueError(
            f"Ungültige Reddit-Datenquelle '{source}'. Erlaubt: {', '.join(VALID_REDDIT_SOURCES)}."
        )
    return value


def resolve_reddit_source(
    source: Optional[str] = None,
    force_sample: bool = False,
) -> RedditSourceStatus:
    """Resolve active Reddit data source.

    Fallback chain for ``auto``:
    1. ``REDDIT_CLIENT_ID`` & ``REDDIT_CLIENT_SECRET`` set -> ``api`` (official PRAW OAuth2)
    2. Otherwise -> ``arctic_shift`` (free public Arctic Shift research API, no API key needed)
    """
    _load_env()
    cid = (os.getenv("REDDIT_CLIENT_ID") or "").strip()
    csec = (os.getenv("REDDIT_CLIENT_SECRET") or "").strip()
    has_creds = bool(cid and csec)

    if force_sample:
        return RedditSourceStatus("sample", "sample", "explizit als Demo angefordert", has_creds)

    requested = normalize_reddit_source(
        source if source is not None else os.getenv("REDDIT_DATA_SOURCE")
    )
    if requested != "auto":
        reason_map = {
            "api": "explizit gesetzt (REDDIT_DATA_SOURCE=api)",
            "arctic_shift": "kostenlose Forschungs-API, kein API-Key nötig",
            "sample": "explizit gesetzt (REDDIT_DATA_SOURCE=sample)",
        }
        return RedditSourceStatus(requested, requested, reason_map[requested], has_creds)

    if has_creds:
        return RedditSourceStatus("auto", "api", "REDDIT_CLIENT_ID & SECRET gesetzt", True)
    return RedditSourceStatus(
        "auto",
        "arctic_shift",
        "kostenlose Forschungs-API, kein API-Key nötig",
        False,
    )


def parse_reddit_target(raw_target: str) -> tuple[str, str]:
    """Parse a Reddit target into ``("subreddit", name)`` or ``("post", post_id)``.

    Accepts:
    - ``r/de``, ``/r/de``, ``de``
    - ``https://www.reddit.com/r/de/``
    - ``https://www.reddit.com/r/de/comments/1abc2de/some_title/``
    - ``reddit_post:1abc2de``, ``subreddit:de``
    """
    text = (raw_target or "").strip()
    if not text:
        raise ValueError("Reddit-Ziel darf nicht leer sein.")

    low = text.lower()
    if low.startswith("reddit_post:"):
        pid = text.split(":", 1)[1].strip()
        if not _SAFE_POST_ID_RE.match(pid):
            raise ValueError(f"Ungültige Reddit-Post-ID: '{pid}'")
        return "post", pid.lower()

    if low.startswith("subreddit:"):
        sub = text.split(":", 1)[1].strip().lstrip("/").removeprefix("r/").strip("/")
        if not _SAFE_SUB_RE.match(sub):
            raise ValueError(f"Ungültiger Subreddit-Name: '{sub}'")
        return "subreddit", sub

    if "://" in text or "reddit.com" in low or "redd.it" in low:
        parsed = urlparse(text if "://" in text else f"https://{text}")
        path = parsed.path or ""
        m_post = _POST_URL_RE.search(path)
        if m_post:
            return "post", m_post.group(1).lower()
        if "redd.it" in (parsed.netloc or "").lower():
            pid = path.strip("/").split("/")[0]
            if _SAFE_POST_ID_RE.match(pid):
                return "post", pid.lower()
        m_sub = _SUB_URL_RE.search(path)
        if m_sub:
            return "subreddit", m_sub.group(1)
        raise ValueError(f"Reddit-URL konnte nicht erkannt werden: '{text}'")

    cleaned = text.lstrip("/")
    if cleaned.lower().startswith("r/"):
        sub = cleaned[2:].strip("/")
        if not _SAFE_SUB_RE.match(sub):
            raise ValueError(f"Ungültiger Subreddit-Name: '{text}'")
        return "subreddit", sub

    if _SAFE_SUB_RE.match(cleaned):
        return "subreddit", cleaned

    raise ValueError(
        f"Unbekanntes Reddit-Ziel '{text}'. Erlaubt: r/Subreddit, Subreddit-Name oder Thread-URL."
    )
