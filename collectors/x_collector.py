"""X (Twitter) hashtag collector: X API v2, Playwright session collector, or sample fallback."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import tweepy

from collectors.x_samples import DEFAULT_AVATAR_URL, generate_sample_x_data
from collectors.x_source import is_default_x_avatar
from core.env import RAW_DATA_DIR, load_project_env, write_json_export
from core.text import clean_hashtag as _clean_hashtag
from core.text import safe_filename_tag as _safe_filename_tag

__all__ = [
    "DEFAULT_AVATAR_URL",
    "XCollector",
    "fetch_x_hashtag_data",
    "generate_sample_x_data",
]

_X_USER_FIELDS = [
    "created_at",
    "public_metrics",
    "profile_image_url",
    "description",
    "location",
    "verified",
]
_X_TWEET_FIELDS = [
    "created_at",
    "public_metrics",
    "entities",
    "referenced_tweets",
    "lang",
]


def _iso_timestamp(value: Any) -> str | None:
    """Convert datetime or string timestamps to ISO-8601 strings."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return str(value)


def _normalize_tweet(tweet: Any) -> dict[str, Any]:
    """Normalize a Tweepy Tweet object into a clean dictionary."""
    entities = getattr(tweet, "entities", None) or {}
    raw_hashtags = entities.get("hashtags", []) if isinstance(entities, Mapping) else []
    raw_urls = entities.get("urls", []) if isinstance(entities, Mapping) else []

    hashtags = [
        h.get("tag")
        for h in raw_hashtags
        if isinstance(h, Mapping) and h.get("tag")
    ]
    urls = [
        u.get("expanded_url") or u.get("url")
        for u in raw_urls
        if isinstance(u, Mapping) and (u.get("expanded_url") or u.get("url"))
    ]

    raw_metrics = getattr(tweet, "public_metrics", None) or {}
    public_metrics = {
        "retweet_count": int(raw_metrics.get("retweet_count", 0)),
        "reply_count": int(raw_metrics.get("reply_count", 0)),
        "like_count": int(raw_metrics.get("like_count", 0)),
        "quote_count": int(raw_metrics.get("quote_count", 0)),
        "bookmark_count": int(raw_metrics.get("bookmark_count", 0)),
        "impression_count": int(raw_metrics.get("impression_count", 0)),
    }

    raw_refs = getattr(tweet, "referenced_tweets", None) or []
    referenced_tweets = [
        {
            "type": getattr(ref, "type", None) if not isinstance(ref, Mapping) else ref.get("type"),
            "id": str(getattr(ref, "id", None) if not isinstance(ref, Mapping) else ref.get("id")),
        }
        for ref in raw_refs
    ]

    return {
        "tweet_id": str(getattr(tweet, "id", "")),
        "author_id": str(getattr(tweet, "author_id", "")),
        "text": getattr(tweet, "text", "") or "",
        "hashtags": hashtags,
        "urls": urls,
        "created_at": _iso_timestamp(getattr(tweet, "created_at", None)),
        "lang": getattr(tweet, "lang", None),
        "public_metrics": public_metrics,
        "referenced_tweets": referenced_tweets,
    }


def _normalize_user(user: Any) -> dict[str, Any]:
    """Normalize a Tweepy User object into a clean dictionary."""
    metrics = getattr(user, "public_metrics", None) or {}
    profile_image_url = getattr(user, "profile_image_url", None)

    return {
        "author_id": str(getattr(user, "id", "")),
        "username": getattr(user, "username", "") or "",
        "name": getattr(user, "name", "") or "",
        "created_at": _iso_timestamp(getattr(user, "created_at", None)),
        "followers_count": int(metrics.get("followers_count", 0)),
        "following_count": int(metrics.get("following_count", 0)),
        "tweet_count": int(metrics.get("tweet_count", 0)),
        "profile_image_url": profile_image_url,
        "is_default_avatar": is_default_x_avatar(profile_image_url),
        "description": getattr(user, "description", "") or "",
        "location": getattr(user, "location", None),
        "verified": bool(getattr(user, "verified", False)),
    }


class XCollector:
    """Fetches X hashtag posts and user metadata via the X API v2 (Tweepy)."""

    def __init__(self, bearer_token: str | None = None) -> None:
        """Initialize the X collector and load X_BEARER_TOKEN from .env."""
        load_project_env()

        self.bearer_token = (bearer_token or os.getenv("X_BEARER_TOKEN") or "").strip()
        self._client: tweepy.Client | None = (
            tweepy.Client(bearer_token=self.bearer_token, wait_on_rate_limit=True)
            if self.bearer_token
            else None
        )

    def fetch_hashtag_posts(
        self,
        hashtag: str,
        max_results: int = 100,
    ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """Fetch recent tweets matching a hashtag along with expanded author metadata.

        Args:
            hashtag: Hashtag to search for (with or without leading ``#``).
            max_results: Maximum number of tweets to retrieve.

        Returns:
            Tuple of ``(tweets, users)`` in normalized dictionary format.
        """
        if self._client is None:
            raise ValueError("X_BEARER_TOKEN is not set; cannot call live X API.")

        clean_tag = _clean_hashtag(hashtag)
        if max_results <= 0:
            return [], {}

        tweets: list[dict[str, Any]] = []
        users: dict[str, dict[str, Any]] = {}
        next_token: str | None = None

        while len(tweets) < max_results:
            remaining = max_results - len(tweets)
            # X API v2 search_recent_tweets requires max_results in [10, 100]
            page_size = min(100, max(10, remaining))

            try:
                response = self._client.search_recent_tweets(
                    query=f"#{clean_tag}",
                    max_results=page_size,
                    next_token=next_token,
                    expansions=["author_id"],
                    tweet_fields=_X_TWEET_FIELDS,
                    user_fields=_X_USER_FIELDS,
                )
            except tweepy.TweepyException as exc:
                raise RuntimeError(
                    f"X API error while searching hashtag '#{clean_tag}': {exc}"
                ) from exc

            includes = getattr(response, "includes", None) or {}
            for raw_user in includes.get("users", []):
                normalized_user = _normalize_user(raw_user)
                if normalized_user["author_id"]:
                    users[normalized_user["author_id"]] = normalized_user

            raw_tweets = getattr(response, "data", None) or []
            if not raw_tweets:
                break

            for raw_tweet in raw_tweets:
                if len(tweets) >= max_results:
                    break
                tweets.append(_normalize_tweet(raw_tweet))

            meta = getattr(response, "meta", None) or {}
            next_token = meta.get("next_token")
            if not next_token:
                break

        return tweets, users

    def fetch_user_metadata(
        self,
        user_ids: Sequence[str],
    ) -> dict[str, dict[str, Any]]:
        """Fetch user profile metadata for one or more X user IDs in batches of 100.

        Args:
            user_ids: Sequence of X user identifiers.

        Returns:
            Mapping of ``author_id`` -> normalized user metadata dictionary.
        """
        if self._client is None:
            raise ValueError("X_BEARER_TOKEN is not set; cannot call live X API.")

        unique_ids = list(dict.fromkeys(str(uid) for uid in user_ids if uid))
        users: dict[str, dict[str, Any]] = {}

        for start in range(0, len(unique_ids), 100):
            batch = unique_ids[start : start + 100]
            try:
                response = self._client.get_users(
                    ids=batch,
                    user_fields=_X_USER_FIELDS,
                )
            except tweepy.TweepyException as exc:
                raise RuntimeError(
                    f"X API error while fetching user batch ({len(batch)} IDs): {exc}"
                ) from exc

            for raw_user in getattr(response, "data", None) or []:
                normalized_user = _normalize_user(raw_user)
                if normalized_user["author_id"]:
                    users[normalized_user["author_id"]] = normalized_user

        return users

    def export_raw(
        self,
        payload: Mapping[str, Any],
        output_path: Path,
    ) -> Path:
        """Persist combined X data as UTF-8 JSON.

        Args:
            payload: Combined dictionary containing hashtag metadata, tweets, and users.
            output_path: Destination JSON file path under ``data/raw/``.

        Returns:
            Path to the written export file.
        """
        return write_json_export(payload, output_path)


def fetch_x_hashtag_data(
    hashtag: str,
    max_tweets: int = 100,
    source: str | None = None,
    headless: bool = True,
) -> dict[str, Any]:
    """Fetch recent X tweets and author metadata for a hashtag and save to JSON.

    Source selection (``source`` argument or ``X_DATA_SOURCE`` in ``.env``, default ``auto``):

    * ``auto``: ``X_BEARER_TOKEN`` set -> X API v2; else ``X_SESSION_FILE`` exists ->
      Playwright GraphQL collector; else :func:`generate_sample_x_data`. If the Playwright
      collector fails in ``auto`` mode, the sample fallback is used and the reason is stored
      in ``fallback_reason``.
    * ``api`` / ``playwright`` / ``sample``: force exactly this source (errors are raised).

    Saves the output to ``data/raw/x_<hashtag>.json``.

    Args:
        hashtag: Target hashtag (with or without leading ``#``).
        max_tweets: Maximum number of tweets to fetch or generate.
        source: Optional override for ``X_DATA_SOURCE``.
        headless: Run the Playwright browser headless (only for the Playwright source).

    Returns:
        Combined dictionary with keys ``hashtag``, ``source``, ``fetched_at``,
        ``tweets``, and ``users``.
    """
    from collectors.x_source import resolve_x_source

    clean_tag = _clean_hashtag(hashtag)
    collector = XCollector()
    status = resolve_x_source(source)
    payload: dict[str, Any]

    if status.resolved == "api":
        if not collector.bearer_token:
            raise ValueError("X_DATA_SOURCE=api, aber X_BEARER_TOKEN ist nicht gesetzt.")
        tweets, users = collector.fetch_hashtag_posts(
            hashtag=clean_tag,
            max_results=max_tweets,
        )
        payload = {
            "hashtag": clean_tag,
            "source": "x_api",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "tweets": tweets,
            "users": users,
        }
    elif status.resolved == "playwright":
        from collectors.x_scraper import XScraperError, scrape_x_hashtag

        try:
            payload = scrape_x_hashtag(
                hashtag=clean_tag,
                max_tweets=max_tweets,
                session_file=str(status.session_file),
                headless=headless,
                save=False,
            )
        except (XScraperError, ImportError) as exc:
            if status.requested != "auto":
                raise
            print(
                f"WARNUNG: Playwright-Collector fehlgeschlagen ({exc}). "
                "Verwende Demo-Daten (sample_fallback).",
                file=sys.stderr,
                flush=True,
            )
            payload = generate_sample_x_data(hashtag=clean_tag, count=max_tweets)
            payload["fallback_reason"] = str(exc)
    else:
        payload = generate_sample_x_data(hashtag=clean_tag, count=max_tweets)

    output_path = RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    collector.export_raw(payload, output_path)
    return payload
