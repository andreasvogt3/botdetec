"""YouTube Data API v3 collector for comments, reply threads, and channel metadata."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from dotenv import load_dotenv
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
CHANNEL_BATCH_SIZE = 50


def _parse_int(value: Any) -> Optional[int]:
    """Safely parse numeric strings from the YouTube API into integers."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_comment(
    comment_item: Mapping[str, Any],
    *,
    video_id: str,
    parent_id: Optional[str],
    is_reply: bool,
    total_reply_count: Optional[int] = None,
) -> dict[str, Any]:
    """Normalize a YouTube top-level or reply comment into a flat dictionary."""
    snippet = comment_item.get("snippet", {})
    author_channel_obj = snippet.get("authorChannelId") or {}
    author_channel_id = author_channel_obj.get("value")

    return {
        "comment_id": comment_item.get("id"),
        "video_id": snippet.get("videoId") or video_id,
        "parent_id": parent_id if is_reply else None,
        "is_reply": is_reply,
        "author_display_name": snippet.get("authorDisplayName"),
        "author_channel_id": author_channel_id,
        "author_channel_url": snippet.get("authorChannelUrl"),
        "author_profile_image_url": snippet.get("authorProfileImageUrl"),
        "text_display": snippet.get("textDisplay"),
        "text_original": snippet.get("textOriginal"),
        "like_count": _parse_int(snippet.get("likeCount")) or 0,
        "published_at": snippet.get("publishedAt"),
        "updated_at": snippet.get("updatedAt"),
        "total_reply_count": total_reply_count,
        "can_rate": snippet.get("canRate"),
        "viewer_rating": snippet.get("viewerRating"),
    }


def _normalize_channel(channel_item: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a YouTube channel resource into structured metadata fields."""
    snippet = channel_item.get("snippet", {})
    statistics = channel_item.get("statistics", {})

    return {
        "channel_id": channel_item.get("id"),
        "title": snippet.get("title"),
        "description": snippet.get("description"),
        "publishedAt": snippet.get("publishedAt"),
        "country": snippet.get("country"),
        "customUrl": snippet.get("customUrl"),
        "subscriberCount": _parse_int(statistics.get("subscriberCount")),
        "hiddenSubscriberCount": bool(statistics.get("hiddenSubscriberCount", False)),
        "videoCount": _parse_int(statistics.get("videoCount")),
        "viewCount": _parse_int(statistics.get("viewCount")),
    }


class YouTubeCollector:
    """Fetches YouTube comments and channel metadata via the YouTube Data API v3."""

    def __init__(self, api_key: Optional[str] = None) -> None:
        """Initialize the YouTube collector and load YOUTUBE_API_KEY from .env."""
        load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
        load_dotenv()

        self.api_key = api_key or os.getenv("YOUTUBE_API_KEY")
        if not self.api_key:
            raise ValueError(
                "YOUTUBE_API_KEY is not set. Add it to .env before running the YouTube collector."
            )

        self._youtube = build(
            "youtube",
            "v3",
            developerKey=self.api_key,
            cache_discovery=False,
        )

    def fetch_video_comments(
        self,
        video_id: str,
        max_results: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch top-level comments and inline replies for a YouTube video.

        Paginates via ``nextPageToken`` until ``max_results`` total comments
        (top-level + replies) are collected or no more pages remain.

        Args:
            video_id: Target YouTube video identifier.
            max_results: Maximum total number of comments to retrieve.

        Returns:
            Flat list of normalized comment dictionaries including ``parent_id``
            and ``is_reply``.
        """
        if max_results <= 0:
            return []

        comments: list[dict[str, Any]] = []
        next_page_token: Optional[str] = None

        while len(comments) < max_results:
            request_kwargs: dict[str, Any] = {
                "part": "snippet,replies",
                "videoId": video_id,
                "maxResults": 100,
                "textFormat": "plainText",
            }
            if next_page_token:
                request_kwargs["pageToken"] = next_page_token

            try:
                response = self._youtube.commentThreads().list(**request_kwargs).execute()
            except HttpError as exc:
                raise RuntimeError(
                    f"YouTube API error while fetching comments for video '{video_id}': {exc}"
                ) from exc

            items = response.get("items", [])
            if not items:
                break

            for thread in items:
                if len(comments) >= max_results:
                    break

                thread_snippet = thread.get("snippet", {})
                top_comment = thread_snippet.get("topLevelComment")
                if not top_comment:
                    continue

                top_comment_id = top_comment.get("id")
                comments.append(
                    _normalize_comment(
                        top_comment,
                        video_id=video_id,
                        parent_id=None,
                        is_reply=False,
                        total_reply_count=_parse_int(thread_snippet.get("totalReplyCount")) or 0,
                    )
                )

                replies = thread.get("replies", {}).get("comments", [])
                for reply in replies:
                    if len(comments) >= max_results:
                        break
                    reply_parent_id = (
                        reply.get("snippet", {}).get("parentId") or top_comment_id
                    )
                    comments.append(
                        _normalize_comment(
                            reply,
                            video_id=video_id,
                            parent_id=reply_parent_id,
                            is_reply=True,
                            total_reply_count=None,
                        )
                    )

            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                break

        return comments

    def fetch_channel_metadata(
        self,
        channel_ids: Sequence[str],
    ) -> dict[str, dict[str, Any]]:
        """Fetch channel metadata in batches of 50 channel IDs.

        Args:
            channel_ids: Sequence of YouTube channel identifiers.

        Returns:
            Mapping of ``channel_id`` -> normalized channel metadata dictionary.
        """
        unique_ids = list(dict.fromkeys(cid for cid in channel_ids if cid))
        channels: dict[str, dict[str, Any]] = {}

        for start in range(0, len(unique_ids), CHANNEL_BATCH_SIZE):
            batch = unique_ids[start : start + CHANNEL_BATCH_SIZE]
            try:
                response = (
                    self._youtube.channels()
                    .list(part="snippet,statistics", id=",".join(batch))
                    .execute()
                )
            except HttpError as exc:
                raise RuntimeError(
                    f"YouTube API error while fetching channel batch ({len(batch)} IDs): {exc}"
                ) from exc

            for item in response.get("items", []):
                normalized = _normalize_channel(item)
                cid = normalized.get("channel_id")
                if cid:
                    channels[cid] = normalized

        return channels

    def export_raw(
        self,
        payload: Mapping[str, Any],
        output_path: Path,
    ) -> Path:
        """Persist combined YouTube API results as UTF-8 JSON.

        Args:
            payload: Combined dictionary containing video metadata, comments, and channels.
            output_path: Destination JSON file path under ``data/raw/``.

        Returns:
            Path to the written export file.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return output_path


def fetch_youtube_data(video_id: str, max_comments: int = 100) -> dict[str, Any]:
    """Fetch comments, replies, and channel metadata for a YouTube video and save to JSON.

    Saves the combined payload to ``data/raw/youtube_<video_id>.json``.

    Args:
        video_id: Target YouTube video identifier.
        max_comments: Maximum number of comments (top-level + replies) to fetch.

    Returns:
        Combined dictionary with keys ``video_id``, ``fetched_at``, ``comments``,
        and ``channels``.
    """
    collector = YouTubeCollector()
    comments = collector.fetch_video_comments(
        video_id=video_id,
        max_results=max_comments,
    )

    unique_channel_ids = list(
        dict.fromkeys(
            c["author_channel_id"]
            for c in comments
            if c.get("author_channel_id")
        )
    )
    channels = collector.fetch_channel_metadata(unique_channel_ids)

    payload: dict[str, Any] = {
        "video_id": video_id,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "comments": comments,
        "channels": channels,
    }

    output_path = RAW_DATA_DIR / f"youtube_{video_id}.json"
    collector.export_raw(payload, output_path)
    return payload
