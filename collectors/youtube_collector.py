"""Collector skeleton for YouTube comments and channel metadata."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Sequence


class YouTubeCollector:
    """Fetches YouTube comments and channel metadata via the YouTube Data API."""

    def __init__(self, api_key: Optional[str] = None) -> None:
        """Initialize the YouTube collector with an optional API key."""
        self.api_key = api_key

    def fetch_video_comments(
        self,
        video_id: str,
        max_results: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch comments for a given YouTube video ID.

        Args:
            video_id: Target YouTube video identifier.
            max_results: Maximum number of comments to retrieve.

        Returns:
            List of raw comment records from the YouTube Data API.
        """
        raise NotImplementedError("YouTube comment collection is not implemented yet.")

    def fetch_channel_metadata(
        self,
        channel_ids: Sequence[str],
    ) -> list[dict[str, Any]]:
        """Fetch channel metadata for one or more YouTube channel IDs.

        Args:
            channel_ids: Sequence of YouTube channel identifiers.

        Returns:
            List of raw channel metadata dictionaries.
        """
        raise NotImplementedError("YouTube channel metadata collection is not implemented yet.")

    def export_raw(
        self,
        records: Sequence[dict[str, Any]],
        output_path: Path,
    ) -> Path:
        """Persist raw YouTube API responses locally for inspection.

        Args:
            records: Raw records retrieved from the API.
            output_path: Destination file path under ``data/raw/``.

        Returns:
            Path to the written export file.
        """
        raise NotImplementedError("Raw YouTube data export is not implemented yet.")
