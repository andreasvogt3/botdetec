"""Lightweight resolution of the active X data source (API, Playwright session, or sample).

This module intentionally imports only the standard library and ``python-dotenv`` so that
the Streamlit dashboard can display the active X data source without importing
``tweepy`` or ``playwright`` at UI start.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from core.env import PROJECT_ROOT, load_project_env

DEFAULT_SESSION_FILE = "data/x_session.json"
VALID_X_SOURCES = ("auto", "api", "playwright", "sample")

SOURCE_LABELS = {
    "api": "X API",
    "playwright": "Playwright-Session aktiv",
    "sample": "Demo-Fallback",
    "unconfigured": "Nicht konfiguriert",
}


@dataclass(frozen=True)
class XSourceStatus:
    """Resolved X data source including a human-readable reason."""

    requested: str
    resolved: str
    reason: str
    session_file: Path
    has_bearer_token: bool
    has_session: bool

    @property
    def label(self) -> str:
        """German UI label of the resolved source."""
        return SOURCE_LABELS.get(self.resolved, self.resolved)


def resolve_session_file(session_file: str | Path | None = None) -> Path:
    """Return the absolute session file path (relative paths resolve against the project root)."""
    load_project_env()
    raw = str(session_file or os.getenv("X_SESSION_FILE") or DEFAULT_SESSION_FILE).strip()
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def normalize_source(source: str | None) -> str:
    """Validate an ``X_DATA_SOURCE`` value; unknown/empty values map to ``auto``."""
    value = (source or "").strip().lower()
    if not value:
        return "auto"
    if value not in VALID_X_SOURCES:
        raise ValueError(
            f"Ungültige X-Datenquelle '{source}'. Erlaubt: {', '.join(VALID_X_SOURCES)}."
        )
    return value


def resolve_x_source(
    source: str | None = None,
    session_file: str | Path | None = None,
) -> XSourceStatus:
    """Resolve which X data source will be used.

    Fallback chain for ``auto``: ``X_BEARER_TOKEN`` -> Playwright session file -> sample data.
    Explicit values (``api``, ``playwright``, ``sample``) are returned unchanged.
    """
    load_project_env()
    requested = normalize_source(source if source is not None else os.getenv("X_DATA_SOURCE"))
    session_path = resolve_session_file(session_file)
    has_token = bool((os.getenv("X_BEARER_TOKEN") or "").strip())
    has_session = session_path.is_file() and session_path.stat().st_size > 0

    if requested != "auto":
        reason = f"explizit gesetzt (X_DATA_SOURCE={requested})"
        return XSourceStatus(requested, requested, reason, session_path, has_token, has_session)

    if has_token:
        resolved, reason = "api", "X_BEARER_TOKEN gesetzt"
    elif has_session:
        resolved, reason = "playwright", f"Session-Datei gefunden ({session_path.name})"
    else:
        resolved = "unconfigured"
        reason = "weder X_BEARER_TOKEN noch Session-Datei vorhanden (Demo nur explizit via X_DATA_SOURCE=sample)"
    return XSourceStatus(requested, resolved, reason, session_path, has_token, has_session)


def is_default_x_avatar(profile_image_url: str | None, flag: object = None) -> bool:
    """Detect whether an X profile image URL or explicit flag indicates a default avatar."""
    if isinstance(flag, bool):
        return flag
    if not profile_image_url:
        return True
    return "default_profile_images" in profile_image_url

