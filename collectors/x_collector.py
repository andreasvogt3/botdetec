"""Collector skeleton for X (Twitter) hashtag posts and user metadata."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Sequence


class XCollector:
    """Fetches X hashtag posts and user metadata via the X API."""

    def __init__(self, bearer_token: Optional[str] = None) -> None:
        """Initialize the X collector with an optional Bearer token."""
        self.bearer_token = bearer_token

    def fetch_hashtag_posts(
        self,
        hashtag: str,
        max_results: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch recent posts matching a hashtag.

        Args:
            hashtag: Hashtag to search for (with or without leading ``#``).
            max_results: Maximum number of posts to retrieve.

        Returns:
            List of raw post records from the X API.
        """
        raise NotImplementedError("X hashtag post collection is not implemented yet.")

    def fetch_user_metadata(
        self,
        user_ids: Sequence[str],
    ) -> list[dict[str, Any]]:
        """Fetch user profile metadata for one or more X user IDs.

        Args:
            user_ids: Sequence of X user identifiers.

        Returns:
            List of raw user metadata dictionaries.
        """
        raise NotImplementedError("X user metadata collection is not implemented yet.")

    def export_raw(
        self,
        records: Sequence[dict[str, Any]],
        output_path: Path,
    ) -> Path:
        """Persist raw X API responses locally for inspection.

        Args:
            records: Raw records retrieved from the API.
            output_path: Destination file path under ``data/raw/``.

        Returns:
            Path to the written export file.
        """
        raise NotImplementedError("Raw X data export is not implemented yet.")
