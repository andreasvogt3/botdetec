"""YouTube Data API v3 collector for comments, reply threads, channel metadata, and target resolution."""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from collectors.youtube_source import (
    DEFAULT_SHORT_MAX_SECONDS,
    parse_youtube_target,
)
from core.env import RAW_DATA_DIR, load_project_env, write_json_export

logger = logging.getLogger(__name__)

CHANNEL_BATCH_SIZE = 50
MIN_UPLOAD_BUFFER = 20

_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)
_API_KEY_RE = re.compile(r"(key=)[^&\s\"'>]+", re.IGNORECASE)


def redact_api_key(text: Any) -> str:
    """Mask ``key=...`` query parameters in YouTube API error/log strings."""
    return _API_KEY_RE.sub(r"\1***REDACTED***", str(text))


def _sanitize_http_error(exc: HttpError) -> str:
    """Redact API keys from both the exception URI attribute and its string representation."""
    if getattr(exc, "uri", None):
        exc.uri = redact_api_key(exc.uri)
    return redact_api_key(exc)


def _parse_int(value: Any) -> int | None:
    """Safely parse numeric strings from the YouTube API into integers."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_iso8601_duration_seconds(duration: str | None) -> int | None:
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


def _format_duration(seconds: int | None) -> str:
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


def _normalize_comment(
    comment_item: Mapping[str, Any],
    *,
    video_id: str,
    parent_id: str | None,
    is_reply: bool,
    total_reply_count: int | None = None,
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

    def __init__(self, api_key: str | None = None) -> None:
        """Initialize the YouTube collector and load YOUTUBE_API_KEY from .env."""
        load_project_env()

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

    def _resolve_video_target(
        self,
        video_id: str,
        short_max_seconds: int,
    ) -> list[dict[str, Any]]:
        """Fetch metadata for a single video ID and return it as a 1-item resolution list."""
        try:
            response = (
                self._youtube.videos()
                .list(part="snippet,contentDetails,statistics", id=video_id)
                .execute()
            )
        except HttpError as exc:
            raise RuntimeError(
                f"YouTube API error while resolving video '{video_id}': {_sanitize_http_error(exc)}"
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
                "video_id": video_id,
                "title": snippet.get("title") or video_id,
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

    def _resolve_channel_uploads_playlist(
        self,
        kind: str,
        value: str,
        target: str,
    ) -> tuple[str | None, str, str | None]:
        """Resolve a channel handle or ID into ``(channel_id, channel_title, uploads_playlist_id)``."""
        channel_kwargs: dict[str, Any] = {"part": "snippet,contentDetails"}
        if kind == "handle":
            channel_kwargs["forHandle"] = value.lstrip("@")
        else:
            channel_kwargs["id"] = value

        try:
            ch_response = self._youtube.channels().list(**channel_kwargs).execute()
        except HttpError as exc:
            raise RuntimeError(
                f"YouTube API error while resolving channel '{value}': {_sanitize_http_error(exc)}"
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
        return channel_id, channel_title, uploads_playlist_id

    def _resolve_channel_uploads(
        self,
        kind: str,
        value: str,
        target: str,
        max_videos: int,
        exclude_shorts: bool,
        short_max_seconds: int,
        skip_disabled_comments: bool = False,
    ) -> list[dict[str, Any]]:
        """Paginate a channel's uploads playlist and enrich entries with duration/comment stats."""
        channel_id, channel_title, uploads_playlist_id = self._resolve_channel_uploads_playlist(
            kind=kind,
            value=value,
            target=target,
        )
        if not uploads_playlist_id:
            return []

        videos: list[dict[str, Any]] = []
        next_page_token: str | None = None
        scanned_uploads = 0
        buffer_target = max(MIN_UPLOAD_BUFFER, max_videos * 4)
        max_uploads_to_scan = (
            max(200, max_videos * 10)
            if (exclude_shorts or skip_disabled_comments)
            else buffer_target
        )

        while len(videos) < max_videos and scanned_uploads < max_uploads_to_scan:
            page_size = (
                50
                if (exclude_shorts or skip_disabled_comments)
                else min(50, max(buffer_target, max_videos - len(videos)))
            )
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
                err_text = _sanitize_http_error(exc)
                status = getattr(getattr(exc, "resp", None), "status", None)
                if status == 404 or "playlistNotFound" in err_text:
                    warn_msg = (
                        f"Warnung: Uploads-Playlist '{uploads_playlist_id}' für Kanal "
                        f"'{channel_title}' nicht gefunden (404 / playlistNotFound) – übersprungen."
                    )
                    logger.warning(warn_msg)
                    print(warn_msg, file=sys.stderr, flush=True)
                    return videos
                raise RuntimeError(
                    f"YouTube API error while listing uploads for '{channel_title}': {err_text}"
                ) from exc

            items = pl_response.get("items", [])
            if not items:
                break

            scanned_uploads += len(items)
            page_candidates = self._extract_playlist_candidates(items, channel_id, channel_title)
            details_map = self._fetch_video_details_batch(
                [c["video_id"] for c in page_candidates]
            )
            self._append_enriched_candidates(
                videos=videos,
                candidates=page_candidates,
                details_map=details_map,
                max_videos=max_videos,
                exclude_shorts=exclude_shorts,
                short_max_seconds=short_max_seconds,
                skip_disabled_comments=skip_disabled_comments,
            )

            next_page_token = pl_response.get("nextPageToken")
            if not next_page_token:
                break

        return videos

    @staticmethod
    def _extract_playlist_candidates(
        items: Sequence[Mapping[str, Any]],
        channel_id: str | None,
        channel_title: str,
    ) -> list[dict[str, Any]]:
        """Extract basic video candidate records from one ``playlistItems.list`` page."""
        candidates: list[dict[str, Any]] = []
        for item in items:
            snippet = item.get("snippet", {})
            content_details = item.get("contentDetails", {})
            vid = content_details.get("videoId") or snippet.get("resourceId", {}).get("videoId")
            if not vid:
                continue
            candidates.append(
                {
                    "video_id": vid,
                    "title": snippet.get("title") or vid,
                    "published_at": content_details.get("videoPublishedAt") or snippet.get("publishedAt"),
                    "channel_id": channel_id,
                    "channel_title": channel_title,
                    "target_type": "channel",
                }
            )
        return candidates

    @staticmethod
    def _append_enriched_candidates(
        videos: list[dict[str, Any]],
        candidates: Sequence[dict[str, Any]],
        details_map: Mapping[str, Mapping[str, Any]],
        max_videos: int,
        exclude_shorts: bool,
        short_max_seconds: int,
        skip_disabled_comments: bool = False,
    ) -> None:
        """Attach duration/comment metadata to candidates and append non-filtered entries."""
        for cand in candidates:
            if len(videos) >= max_videos:
                break
            det = details_map.get(cand["video_id"], {})
            dur_sec = det.get("duration_seconds")
            is_short = bool(dur_sec is not None and 0 < dur_sec <= short_max_seconds)
            if exclude_shorts and is_short:
                continue
            # YouTube omits ``commentCount`` in statistics when comments are disabled.
            if skip_disabled_comments and det and det.get("comment_count") is None:
                continue
            cand["duration_seconds"] = dur_sec
            cand["duration_label"] = det.get("duration_label", "-")
            cand["is_short"] = is_short
            cand["comment_count"] = det.get("comment_count")
            videos.append(cand)

    def resolve_target(
        self,
        target: str,
        max_videos: int = 5,
        exclude_shorts: bool = False,
        short_max_seconds: int = DEFAULT_SHORT_MAX_SECONDS,
        skip_disabled_comments: bool = False,
    ) -> list[dict[str, Any]]:
        """Resolve a Video ID/URL, @Handle, Channel URL, or Channel ID to a list of videos."""
        if max_videos <= 0:
            return []

        kind, value = parse_youtube_target(target)
        if kind == "video_id":
            return self._resolve_video_target(value, short_max_seconds)

        return self._resolve_channel_uploads(
            kind=kind,
            value=value,
            target=target,
            max_videos=max_videos,
            exclude_shorts=exclude_shorts,
            short_max_seconds=short_max_seconds,
            skip_disabled_comments=skip_disabled_comments,
        )

    def fetch_video_comments(
        self,
        video_id: str,
        max_results: int = 100,
        known_comment_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch top-level comments and inline replies for a YouTube video.

        When ``known_comment_ids`` is provided, paginates past already-stored comments
        (up to a quota-safe page cap) so repeated scans pick up newer or older unseen
        comments until ``max_results`` new comments are collected.
        """
        if max_results <= 0:
            return []

        known = known_comment_ids or set()
        filter_known = bool(known)
        max_pages = max(6, (max_results + 99) // 100 + 5) if filter_known else max(2, (max_results + 99) // 100 + 2)

        comments: list[dict[str, Any]] = []
        seen_this_call: set[str] = set()
        next_page_token: str | None = None
        pages = 0

        while len(comments) < max_results and pages < max_pages:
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
                    f"YouTube API error while fetching comments for video '{video_id}': {_sanitize_http_error(exc)}"
                ) from exc

            pages += 1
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

                top_comment_id = str(top_comment.get("id") or "")
                if top_comment_id not in seen_this_call and (not filter_known or top_comment_id not in known):
                    seen_this_call.add(top_comment_id)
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
                    reply_id = str(reply.get("id") or "")
                    if reply_id in seen_this_call or (filter_known and reply_id in known):
                        continue
                    seen_this_call.add(reply_id)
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
                    f"YouTube API error while fetching channel batch ({len(batch)} IDs): {_sanitize_http_error(exc)}"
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
        return write_json_export(payload, output_path)


def resolve_youtube_target(
    target: str,
    max_videos: int = 5,
    exclude_shorts: bool = False,
    skip_disabled_comments: bool = False,
) -> list[dict[str, Any]]:
    """Resolve a YouTube Video ID/URL, @Handle, Channel URL, or Channel ID to videos.

    Args:
        target: YouTube video ID/URL, channel ``@handle``, channel URL, or ``UC...`` ID.
        max_videos: Maximum number of latest channel uploads to return.
        exclude_shorts: If True, filter out YouTube Shorts (videos <= 180 seconds).
        skip_disabled_comments: If True, skip uploads whose statistics omit ``commentCount``.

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
        skip_disabled_comments=skip_disabled_comments,
    )


def fetch_youtube_data(
    video_id: str,
    max_comments: int = 100,
    known_comment_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Fetch comments, replies, video metadata, and channel metadata for a YouTube video."""
    collector = YouTubeCollector()
    video_metadata = collector.fetch_video_metadata(video_id)
    comments = collector.fetch_video_comments(
        video_id=video_id,
        max_results=max_comments,
        known_comment_ids=known_comment_ids,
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
    selected_video_ids: Sequence[str] | None = None,
    run_analysis: bool = True,
    exclude_shorts: bool = False,
    min_new_comments: int | None = None,
    known_comment_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Resolve latest videos for a YouTube channel/target, fetch comments, and run analysis.

    When ``min_new_comments`` is set (and ``selected_video_ids`` is ``None``), the scan
    paginates past already-stored comments per video AND keeps advancing through the upload
    buffer beyond ``max_videos`` whenever earlier videos yield too few unseen comments,
    fetching at least 50 comments per overflow video until the target is met.
    """
    if selected_video_ids is not None:
        resolved_videos = [{"video_id": vid, "title": vid} for vid in selected_video_ids]
        target_video_count = len(resolved_videos)
        max_total_videos = target_video_count
    else:
        buffer_size = max(MIN_UPLOAD_BUFFER, max_videos * 5)
        resolved_videos = resolve_youtube_target(
            channel_target,
            max_videos=buffer_size,
            exclude_shorts=exclude_shorts,
            skip_disabled_comments=True,
        )
        target_video_count = max_videos
        max_total_videos = (
            min(len(resolved_videos), max(max_videos + 10, max_videos * 4))
            if min_new_comments and min_new_comments > 0
            else target_video_count
        )

    seen_ids: set[str] = set(known_comment_ids or ())
    new_comment_ids: set[str] = set()
    fetched_files: list[Path] = []
    skipped_videos: list[dict[str, str]] = []
    total_comments = 0
    new_comments = 0

    for video in resolved_videos:
        in_overflow = len(fetched_files) >= target_video_count
        if in_overflow:
            if not min_new_comments or new_comments >= min_new_comments:
                break
            if len(fetched_files) >= max_total_videos:
                break
            # Skip videos known to have 0 comments when searching for new posts.
            if video.get("comment_count") == 0:
                continue

        vid = str(video["video_id"])
        per_video_limit = max_comments_per_video
        if in_overflow and min_new_comments:
            remaining_needed = max(50, min_new_comments - new_comments)
            per_video_limit = min(max_comments_per_video, remaining_needed)

        try:
            fetch_kwargs: dict[str, Any] = {
                "video_id": vid,
                "max_comments": per_video_limit,
            }
            if seen_ids:
                fetch_kwargs["known_comment_ids"] = seen_ids
            payload = fetch_youtube_data(**fetch_kwargs)
            comments = payload.get("comments", [])
            if comments or not seen_ids:
                fetched_files.append(RAW_DATA_DIR / f"youtube_{vid}.json")
            total_comments += len(comments)
            for comment in comments:
                cid = str(comment.get("comment_id") or "")
                if cid and cid not in seen_ids:
                    seen_ids.add(cid)
                    new_comment_ids.add(cid)
                    new_comments += 1
        except Exception as exc:
            skipped_videos.append({"video_id": vid, "error": redact_api_key(exc)})

    if run_analysis and fetched_files:
        # Lazy import keeps collectors/youtube_collector.py free of heavy ML imports at UI load
        from pipeline.runner import run_analyze_files

        run_analyze_files(fetched_files)

    return {
        "channel_target": channel_target,
        "resolved_videos": resolved_videos,
        "fetched_files": [str(p) for p in fetched_files],
        "skipped_videos": skipped_videos,
        "total_comments": total_comments,
        "new_comments": new_comments,
        "new_comment_ids": new_comment_ids,
    }
