"""YouTube Data API v3 collector for comments, reply threads, channel metadata, and target resolution."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
CHANNEL_BATCH_SIZE = 50

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)
DEFAULT_SHORT_MAX_SECONDS = 180


def _parse_int(value: Any) -> Optional[int]:
    """Safely parse numeric strings from the YouTube API into integers."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_iso8601_duration_seconds(duration: Optional[str]) -> Optional[int]:
    """Parse a YouTube ISO-8601 duration string (e.g. 'PT3H55M55S') into total seconds."""
    if not duration:
        return None
    match = _DURATION_RE.match(duration.strip())
    if not match:
        return None
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _format_duration(seconds: Optional[int]) -> str:
    """Format a duration in seconds into a compact human-readable label."""
    if seconds is None:
        return "-"
    if seconds <= 0:
        return "Live/0s"
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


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

    # Handle bare @handle
    if raw.startswith("@"):
        clean_handle = raw.split("/", 1)[0].strip()
        if len(clean_handle) < 2:
            raise ValueError(f"Invalid YouTube handle: '{target}'")
        return ("handle", clean_handle)

    # Handle bare Channel ID (UC + 22 chars)
    if _CHANNEL_ID_RE.match(raw):
        return ("channel_id", raw)

    # Handle bare Video ID (11 chars)
    if _VIDEO_ID_RE.match(raw):
        return ("video_id", raw)

    # Handle URLs (including schemeless youtube.com/... or youtu.be/...)
    candidate_url = raw
    if not re.match(r"^https?://", candidate_url, re.IGNORECASE) and (
        "youtube.com" in candidate_url.lower() or "youtu.be" in candidate_url.lower()
    ):
        candidate_url = f"https://{candidate_url}"

    parsed = urlparse(candidate_url)
    host = (parsed.hostname or "").lower()
    path_parts = [p for p in parsed.path.split("/") if p]

    if "youtu.be" in host and path_parts:
        vid = path_parts[0]
        if _VIDEO_ID_RE.match(vid):
            return ("video_id", vid)

    if "youtube.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            vid = qs["v"][0]
            if _VIDEO_ID_RE.match(vid):
                return ("video_id", vid)

        if path_parts:
            first = path_parts[0]
            if first in ("shorts", "live", "embed") and len(path_parts) >= 2:
                vid = path_parts[1]
                if _VIDEO_ID_RE.match(vid):
                    return ("video_id", vid)
            if first == "channel" and len(path_parts) >= 2 and _CHANNEL_ID_RE.match(path_parts[1]):
                return ("channel_id", path_parts[1])
            if first.startswith("@"):
                return ("handle", first)

    raise ValueError(
        f"Could not parse YouTube target '{target}'. Provide a Video ID/URL, @Handle, Channel URL, or Channel ID (UC...)."
    )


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
    """Fetches YouTube videos, comments, and channel metadata via YouTube Data API v3."""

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

    def _fetch_video_details_batch(
        self,
        video_ids: Sequence[str],
    ) -> dict[str, dict[str, Any]]:
        """Fetch contentDetails and statistics for up to 50 video IDs in one API call."""
        unique_ids = list(dict.fromkeys(vid for vid in video_ids if vid))
        details: dict[str, dict[str, Any]] = {}
        for start in range(0, len(unique_ids), CHANNEL_BATCH_SIZE):
            batch = unique_ids[start : start + CHANNEL_BATCH_SIZE]
            try:
                response = (
                    self._youtube.videos()
                    .list(part="contentDetails,statistics", id=",".join(batch))
                    .execute()
                )
            except HttpError:
                continue
            for item in response.get("items", []):
                vid = item.get("id")
                if not vid:
                    continue
                dur_sec = _parse_iso8601_duration_seconds(
                    item.get("contentDetails", {}).get("duration")
                )
                stats = item.get("statistics", {})
                details[vid] = {
                    "duration_seconds": dur_sec,
                    "duration_label": _format_duration(dur_sec),
                    "comment_count": _parse_int(stats.get("commentCount")),
                }
        return details

    def resolve_target(
        self,
        target: str,
        max_videos: int = 5,
        exclude_shorts: bool = False,
        short_max_seconds: int = DEFAULT_SHORT_MAX_SECONDS,
    ) -> list[dict[str, Any]]:
        """Resolve a Video ID/URL, @Handle, Channel URL, or Channel ID to a list of videos."""
        if max_videos <= 0:
            return []

        kind, value = parse_youtube_target(target)

        if kind == "video_id":
            try:
                response = (
                    self._youtube.videos()
                    .list(part="snippet,contentDetails,statistics", id=value)
                    .execute()
                )
            except HttpError as exc:
                raise RuntimeError(
                    f"YouTube API error while resolving video '{value}': {exc}"
                ) from exc

            items = response.get("items", [])
            item = items[0] if items else {}
            snippet = item.get("snippet", {})
            dur_sec = _parse_iso8601_duration_seconds(
                item.get("contentDetails", {}).get("duration")
            )
            is_short = bool(dur_sec is not None and 0 < dur_sec <= short_max_seconds)
            return [
                {
                    "video_id": value,
                    "title": snippet.get("title") or value,
                    "published_at": snippet.get("publishedAt"),
                    "channel_id": snippet.get("channelId"),
                    "channel_title": snippet.get("channelTitle"),
                    "duration_seconds": dur_sec,
                    "duration_label": _format_duration(dur_sec),
                    "is_short": is_short,
                    "comment_count": _parse_int(item.get("statistics", {}).get("commentCount")),
                    "target_type": "video",
                }
            ]

        # Channel handle or channel ID -> resolve uploads playlist
        channel_kwargs: dict[str, Any] = {"part": "snippet,contentDetails"}
        if kind == "handle":
            channel_kwargs["forHandle"] = value.lstrip("@")
        else:
            channel_kwargs["id"] = value

        try:
            ch_response = self._youtube.channels().list(**channel_kwargs).execute()
        except HttpError as exc:
            raise RuntimeError(
                f"YouTube API error while resolving channel '{value}': {exc}"
            ) from exc

        ch_items = ch_response.get("items", [])
        if not ch_items:
            raise ValueError(f"YouTube channel not found for target '{target}'.")

        channel_item = ch_items[0]
        channel_id = channel_item.get("id")
        channel_title = channel_item.get("snippet", {}).get("title") or value
        uploads_playlist_id = (
            channel_item.get("contentDetails", {})
            .get("relatedPlaylists", {})
            .get("uploads")
        )
        if not uploads_playlist_id:
            return []

        videos: list[dict[str, Any]] = []
        next_page_token: Optional[str] = None
        scanned_uploads = 0
        max_uploads_to_scan = max(200, max_videos * 10) if exclude_shorts else max_videos

        while len(videos) < max_videos and scanned_uploads < max_uploads_to_scan:
            page_size = 50 if exclude_shorts else min(50, max_videos - len(videos))
            pl_kwargs: dict[str, Any] = {
                "part": "snippet,contentDetails",
                "playlistId": uploads_playlist_id,
                "maxResults": page_size,
            }
            if next_page_token:
                pl_kwargs["pageToken"] = next_page_token

            try:
                pl_response = self._youtube.playlistItems().list(**pl_kwargs).execute()
            except HttpError as exc:
                raise RuntimeError(
                    f"YouTube API error while listing uploads for '{channel_title}': {exc}"
                ) from exc

            items = pl_response.get("items", [])
            if not items:
                break

            scanned_uploads += len(items)
            page_candidates: list[dict[str, Any]] = []
            for item in items:
                snippet = item.get("snippet", {})
                content_details = item.get("contentDetails", {})
                vid = content_details.get("videoId") or snippet.get("resourceId", {}).get("videoId")
                if not vid:
                    continue
                page_candidates.append(
                    {
                        "video_id": vid,
                        "title": snippet.get("title") or vid,
                        "published_at": content_details.get("videoPublishedAt") or snippet.get("publishedAt"),
                        "channel_id": channel_id,
                        "channel_title": channel_title,
                        "target_type": "channel",
                    }
                )

            details_map = self._fetch_video_details_batch(
                [c["video_id"] for c in page_candidates]
            )
            for cand in page_candidates:
                if len(videos) >= max_videos:
                    break
                det = details_map.get(cand["video_id"], {})
                dur_sec = det.get("duration_seconds")
                is_short = bool(dur_sec is not None and 0 < dur_sec <= short_max_seconds)
                if exclude_shorts and is_short:
                    continue
                cand["duration_seconds"] = dur_sec
                cand["duration_label"] = det.get("duration_label", "-")
                cand["is_short"] = is_short
                cand["comment_count"] = det.get("comment_count")
                videos.append(cand)

            next_page_token = pl_response.get("nextPageToken")
            if not next_page_token:
                break

        return videos

    def fetch_video_comments(
        self,
        video_id: str,
        max_results: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch top-level comments and inline replies for a YouTube video."""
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
        """Fetch channel metadata in batches of 50 channel IDs."""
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

    def fetch_video_metadata(self, video_id: str) -> dict[str, Any]:
        """Fetch video title and owning channel metadata for a single YouTube video."""
        try:
            response = self._youtube.videos().list(part="snippet", id=video_id).execute()
        except HttpError:
            response = {}

        items = response.get("items", [])
        snippet = items[0].get("snippet", {}) if items else {}
        return {
            "video_id": video_id,
            "video_title": snippet.get("title") or video_id,
            "video_published_at": snippet.get("publishedAt"),
            "channel_id": snippet.get("channelId"),
            "channel_title": snippet.get("channelTitle"),
            "channel_handle": None,
            "video_url": f"https://www.youtube.com/watch?v={video_id}",
        }

    def export_raw(
        self,
        payload: Mapping[str, Any],
        output_path: Path,
    ) -> Path:
        """Persist combined YouTube API results as UTF-8 JSON."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return output_path


def resolve_youtube_target(
    target: str,
    max_videos: int = 5,
    exclude_shorts: bool = False,
) -> list[dict[str, Any]]:
    """Resolve a YouTube Video ID/URL, @Handle, Channel URL, or Channel ID to videos.

    Args:
        target: YouTube video ID/URL, channel ``@handle``, channel URL, or ``UC...`` ID.
        max_videos: Maximum number of latest channel uploads to return.
        exclude_shorts: If True, filter out YouTube Shorts (videos <= 180 seconds).

    Returns:
        List of dicts with ``video_id``, ``title``, ``published_at``, ``channel_id``,
        ``channel_title``, ``duration_seconds``, ``duration_label``, ``is_short``,
        ``comment_count``, and ``target_type``.
    """
    collector = YouTubeCollector()
    return collector.resolve_target(
        target=target,
        max_videos=max_videos,
        exclude_shorts=exclude_shorts,
    )


def fetch_youtube_data(video_id: str, max_comments: int = 100) -> dict[str, Any]:
    """Fetch comments, replies, video metadata, and channel metadata for a YouTube video."""
    collector = YouTubeCollector()
    video_metadata = collector.fetch_video_metadata(video_id)
    comments = collector.fetch_video_comments(
        video_id=video_id,
        max_results=max_comments,
    )

    unique_channel_ids = list(
        dict.fromkeys(
            [
                *(c["author_channel_id"] for c in comments if c.get("author_channel_id")),
                *([video_metadata["channel_id"]] if video_metadata.get("channel_id") else []),
            ]
        )
    )
    channels = collector.fetch_channel_metadata(unique_channel_ids)

    source_cid = video_metadata.get("channel_id")
    if source_cid and source_cid in channels:
        source_ch = channels[source_cid]
        video_metadata["channel_title"] = source_ch.get("title") or video_metadata.get("channel_title")
        video_metadata["channel_handle"] = source_ch.get("customUrl") or video_metadata.get("channel_handle")

    payload: dict[str, Any] = {
        "video_id": video_id,
        "video_metadata": video_metadata,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "comments": comments,
        "channels": channels,
    }

    output_path = RAW_DATA_DIR / f"youtube_{video_id}.json"
    collector.export_raw(payload, output_path)
    return payload


def fetch_youtube_channel_comments(
    channel_target: str,
    max_videos: int = 5,
    max_comments_per_video: int = 100,
    selected_video_ids: Optional[Sequence[str]] = None,
    run_analysis: bool = True,
    exclude_shorts: bool = False,
) -> dict[str, Any]:
    """Resolve latest videos for a YouTube channel/target, fetch comments, and run analysis."""
    resolved_videos = (
        [{"video_id": vid, "title": vid} for vid in selected_video_ids]
        if selected_video_ids is not None
        else resolve_youtube_target(
            channel_target,
            max_videos=max_videos,
            exclude_shorts=exclude_shorts,
        )
    )

    fetched_files: list[Path] = []
    skipped_videos: list[dict[str, str]] = []
    total_comments = 0

    for video in resolved_videos:
        vid = str(video["video_id"])
        try:
            payload = fetch_youtube_data(
                video_id=vid,
                max_comments=max_comments_per_video,
            )
            fetched_files.append(RAW_DATA_DIR / f"youtube_{vid}.json")
            total_comments += len(payload.get("comments", []))
        except Exception as exc:
            skipped_videos.append({"video_id": vid, "error": str(exc)})

    if run_analysis and fetched_files:
        # Lazy import keeps collectors/youtube_collector.py free of heavy ML imports at UI load
        from main import run_analyze_files

        run_analyze_files(fetched_files)

    return {
        "channel_target": channel_target,
        "resolved_videos": resolved_videos,
        "fetched_files": [str(p) for p in fetched_files],
        "skipped_videos": skipped_videos,
        "total_comments": total_comments,
    }
