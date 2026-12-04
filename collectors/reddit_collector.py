"""Reddit collector supporting PRAW OAuth2 API, Arctic Shift public research API, and sample fallback.

``praw`` is imported lazily inside live OAuth2 methods so importing this module never pulls in
optional networking clients at dashboard startup.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collectors.reddit_arctic_shift import (
    ARCTIC_SHIFT_BASE_URL,
    ARCTIC_SHIFT_MAX_PROBE_COMMENTS,
    IGNORED_AUTHORS,
    REMOVED_BODIES,
    ArcticShiftClient,
    ArcticShiftError,
    is_default_reddit_avatar,
    normalize_arctic_shift_comment,
    normalize_arctic_shift_user,
    utc_iso_from_timestamp,
)
from collectors.reddit_samples import (
    extract_reddit_urls,
    generate_sample_reddit_data,
)
from collectors.reddit_source import (
    DEFAULT_USER_AGENT,
    parse_reddit_target,
    resolve_reddit_source,
)
from core.env import RAW_DATA_DIR, load_project_env, write_json_export
from core.text import safe_filename_tag as _safe_filename_part

__all__ = [
    "ARCTIC_SHIFT_BASE_URL",
    "ARCTIC_SHIFT_MAX_PROBE_COMMENTS",
    "ArcticShiftClient",
    "ArcticShiftError",
    "RedditCollector",
    "fetch_reddit_data",
    "generate_sample_reddit_data",
    "normalize_arctic_shift_comment",
    "normalize_arctic_shift_user",
]

logger = logging.getLogger(__name__)


def _normalize_redditor(author: Any) -> dict[str, Any] | None:
    """Normalize a PRAW Redditor object into the botdetec Reddit user schema."""
    if author is None:
        return None
    try:
        username = getattr(author, "name", None)
        if not username or username in IGNORED_AUTHORS:
            return None
        author_id = str(getattr(author, "id", None) or username)
        created_at = utc_iso_from_timestamp(getattr(author, "created_utc", None))
        link_karma = int(getattr(author, "link_karma", 0) or 0)
        comment_karma = int(getattr(author, "comment_karma", 0) or 0)
        icon_img = getattr(author, "icon_img", None)
        is_mod = bool(getattr(author, "is_mod", False))
        has_verified_email = bool(getattr(author, "has_verified_email", False))
        sub_obj = getattr(author, "subreddit", None)
        description = ""
        if isinstance(sub_obj, Mapping):
            description = str(sub_obj.get("public_description") or "")
        elif sub_obj is not None:
            description = str(getattr(sub_obj, "public_description", "") or "")
        return {
            "author_id": author_id,
            "username": str(username),
            "name": f"u/{username}",
            "created_at": created_at,
            "link_karma": link_karma,
            "comment_karma": comment_karma,
            "total_karma": link_karma + comment_karma,
            "is_mod": is_mod,
            "has_verified_email": has_verified_email,
            "profile_image_url": icon_img,
            "is_default_avatar": is_default_reddit_avatar(icon_img),
            "description": description,
        }
    except Exception as exc:
        # PRAW lazy-loads Redditor attributes over HTTP and raises PrawcoreException on
        # suspended/deleted accounts; skip cleanly without eagerly importing prawcore.
        logger.debug("Skipping inaccessible Reddit author profile: %s", exc)
        return None


def _normalize_comment(
    comment: Any,
    subreddit_name: str,
    post_id: str,
    post_title: str,
) -> dict[str, Any] | None:
    """Normalize a PRAW Comment object into the botdetec Reddit comment schema."""
    body = str(getattr(comment, "body", "") or "").strip()
    if not body or body in REMOVED_BODIES:
        return None
    author = getattr(comment, "author", None)
    username = getattr(author, "name", None) if author is not None else None
    if not username or username in IGNORED_AUTHORS:
        return None

    comment_id = str(getattr(comment, "id", "") or "")
    if not comment_id:
        return None
    author_id = str(getattr(author, "id", None) or username)
    parent_fullname = str(getattr(comment, "parent_id", "") or "")
    # t1_<id> = reply to another comment; t3_<id> = top-level reply to submission
    is_reply = parent_fullname.startswith("t1_")
    parent_comment_id = parent_fullname[3:] if is_reply else None
    permalink = str(getattr(comment, "permalink", "") or "")
    score = int(getattr(comment, "score", 0) or 0)

    return {
        "comment_id": comment_id,
        "author_id": author_id,
        "author_username": str(username),
        "post_id": post_id,
        "post_title": post_title,
        "subreddit": subreddit_name,
        "parent_id": parent_comment_id,
        "is_reply": is_reply,
        "text": body,
        "urls": extract_reddit_urls(body),
        "created_at": utc_iso_from_timestamp(getattr(comment, "created_utc", None)),
        "score": score,
        "permalink": permalink,
    }


class RedditCollector:
    """Fetches Reddit subreddit / thread comments and Redditor metadata via PRAW (OAuth2)."""

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        load_project_env()

        self.client_id = (client_id or os.getenv("REDDIT_CLIENT_ID") or "").strip()
        self.client_secret = (client_secret or os.getenv("REDDIT_CLIENT_SECRET") or "").strip()
        self.user_agent = (
            user_agent or os.getenv("REDDIT_USER_AGENT") or DEFAULT_USER_AGENT
        ).strip()
        self._reddit: Any = None

    @property
    def has_credentials(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _get_client(self) -> Any:
        if not self.has_credentials:
            raise ValueError(
                "REDDIT_CLIENT_ID und REDDIT_CLIENT_SECRET sind nicht in .env gesetzt."
            )
        if self._reddit is None:
            import praw

            self._reddit = praw.Reddit(
                client_id=self.client_id,
                client_secret=self.client_secret,
                user_agent=self.user_agent,
                check_for_async=False,
            )
            self._reddit.read_only = True
        return self._reddit

    def _collect_submission_comments(
        self,
        submission: Any,
        max_comments: int,
        comments_out: list[dict[str, Any]],
        users_out: dict[str, dict[str, Any]],
    ) -> None:
        subreddit_name = str(getattr(getattr(submission, "subreddit", None), "display_name", "") or "")
        post_id = str(getattr(submission, "id", "") or "")
        post_title = str(getattr(submission, "title", "") or post_id)

        submission.comments.replace_more(limit=0)
        for raw_comment in submission.comments.list():
            if len(comments_out) >= max_comments:
                break
            normalized = _normalize_comment(raw_comment, subreddit_name, post_id, post_title)
            if normalized is None:
                continue
            comments_out.append(normalized)
            aid = normalized["author_id"]
            if aid not in users_out:
                user_dict = _normalize_redditor(getattr(raw_comment, "author", None))
                if user_dict is not None:
                    users_out[user_dict["author_id"]] = user_dict

    def fetch_subreddit(
        self,
        subreddit_name: str,
        max_posts: int = 3,
        max_comments: int = 100,
        sort: str = "hot",
    ) -> dict[str, Any]:
        """Fetch comments & user profiles from top/hot/new submissions in a subreddit."""
        reddit = self._get_client()
        sub = reddit.subreddit(subreddit_name)
        listing = sub.new(limit=max_posts) if sort == "new" else sub.hot(limit=max_posts)

        comments: list[dict[str, Any]] = []
        users: dict[str, dict[str, Any]] = {}
        posts_scanned: list[dict[str, Any]] = []

        for submission in listing:
            if getattr(submission, "stickied", False) and len(posts_scanned) == 0:
                continue
            posts_scanned.append(
                {
                    "post_id": str(submission.id),
                    "title": str(submission.title),
                    "subreddit": str(submission.subreddit.display_name),
                    "url": f"https://www.reddit.com{submission.permalink}",
                }
            )
            self._collect_submission_comments(
                submission=submission,
                max_comments=max_comments,
                comments_out=comments,
                users_out=users,
            )
            if len(comments) >= max_comments:
                break

        return {
            "platform": "reddit",
            "target_kind": "subreddit",
            "target_value": subreddit_name,
            "subreddit": subreddit_name,
            "source": "reddit_api",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "posts_scanned": posts_scanned,
            "comments": comments,
            "users": users,
        }

    def fetch_post(self, post_id: str, max_comments: int = 100) -> dict[str, Any]:
        """Fetch comments & user profiles from a single Reddit submission."""
        reddit = self._get_client()
        submission = reddit.submission(id=post_id)
        subreddit_name = str(submission.subreddit.display_name)
        comments: list[dict[str, Any]] = []
        users: dict[str, dict[str, Any]] = {}
        self._collect_submission_comments(
            submission=submission,
            max_comments=max_comments,
            comments_out=comments,
            users_out=users,
        )
        return {
            "platform": "reddit",
            "target_kind": "post",
            "target_value": str(submission.id),
            "subreddit": subreddit_name,
            "source": "reddit_api",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "posts_scanned": [
                {
                    "post_id": str(submission.id),
                    "title": str(submission.title),
                    "subreddit": subreddit_name,
                    "url": f"https://www.reddit.com{submission.permalink}",
                }
            ],
            "comments": comments,
            "users": users,
        }

    def export_raw(self, payload: Mapping[str, Any], output_path: Path) -> Path:
        return write_json_export(payload, output_path)


def fetch_reddit_data(
    target: str,
    max_comments: int = 100,
    max_posts: int = 3,
    sort: str = "hot",
    source: str | None = None,
    force_sample: bool = False,
    known_comment_ids: set[str] | None = None,
    min_new_comments: int | None = None,
) -> tuple[dict[str, Any], Path]:
    """Fetch Reddit subreddit or thread data and save to ``data/raw/``.

    Source chain (``source`` or ``REDDIT_DATA_SOURCE`` in ``.env``, default ``auto``):
    1. ``REDDIT_CLIENT_ID`` & ``REDDIT_CLIENT_SECRET`` set -> official PRAW OAuth2 API
    2. Otherwise -> Arctic Shift public research API (free, live Reddit data, no API key needed)
    3. ``--sample`` / ``REDDIT_DATA_SOURCE=sample`` -> deterministic sample fallback
    """
    kind, value = parse_reddit_target(target)
    status = resolve_reddit_source(source=source, force_sample=force_sample)
    collector = RedditCollector()

    if status.resolved == "api":
        if kind == "subreddit":
            payload = collector.fetch_subreddit(
                subreddit_name=value,
                max_posts=max_posts,
                max_comments=max_comments,
                sort=sort,
            )
        else:
            payload = collector.fetch_post(post_id=value, max_comments=max_comments)
    elif status.resolved == "arctic_shift":
        arctic = ArcticShiftClient()
        if kind == "subreddit":
            payload = arctic.fetch_subreddit(
                subreddit_name=value,
                max_posts=max_posts,
                max_comments=max_comments,
                known_comment_ids=known_comment_ids,
                min_new_comments=min_new_comments,
            )
        else:
            payload = arctic.fetch_post(post_id=value, max_comments=max_comments)
    else:
        payload = generate_sample_reddit_data(
            target_kind=kind,
            target_value=value,
            max_comments=max_comments,
            max_posts=max_posts,
        )

    prefix = "reddit_sub" if kind == "subreddit" else "reddit_post"
    output_path = RAW_DATA_DIR / f"{prefix}_{_safe_filename_part(value)}.json"
    collector.export_raw(payload, output_path)
    return payload, output_path
