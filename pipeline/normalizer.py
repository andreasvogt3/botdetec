"""Raw JSON export discovery and platform-specific normalization into unified accounts and posts."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.constants import BOT_TYPE_BENIGN
from core.geo_codes import normalize_country_code
from core.text import parse_iso_datetime
from core.text_signals import detect_language, extract_hashtags, extract_urls


def discover_json_files(input_path: Path) -> list[Path]:
    """Resolve one or more raw JSON export files from a directory or file path."""
    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")
    if input_path.is_file():
        return [input_path]
    return sorted(p for p in input_path.glob("*.json") if p.is_file())


def _normalize_reddit_export(
    data: Mapping[str, Any],
    accounts: dict[str, dict[str, Any]],
    posts: list[dict[str, Any]],
) -> str:
    """Normalize one Reddit raw JSON export into ``accounts`` and ``posts``; return target_context."""
    target_kind = str(data.get("target_kind") or "subreddit")
    subreddit_name = str(data.get("subreddit") or data.get("target_value") or "unknown")
    target_val = str(data.get("target_value") or subreddit_name)
    target_context = (
        f"subreddit:{subreddit_name}"
        if target_kind == "subreddit"
        else f"reddit_post:{target_val}"
    )

    users: Mapping[str, Mapping[str, Any]] = data.get("users") or {}
    for raw_comment in data.get("comments") or []:
        uid = raw_comment.get("author_id")
        comment_id = raw_comment.get("comment_id")
        if not uid or not comment_id:
            continue

        account_id = f"reddit:{uid}"
        user = users.get(str(uid)) or {}
        username = (
            str(user.get("username") or raw_comment.get("author_username") or uid)
            .strip()
            .removeprefix("u/")
            .removeprefix("U/")
        )
        handle = f"u/{username}"

        if account_id not in accounts:
            link_k = user.get("link_karma")
            comm_k = user.get("comment_karma")
            total_k = (
                int(link_k or 0) + int(comm_k or 0)
                if (link_k is not None or comm_k is not None)
                else None
            )
            accounts[account_id] = {
                "account_id": account_id,
                "platform": "reddit",
                "platform_account_id": str(uid),
                "handle": handle,
                "display_name": handle,
                "account_created_at": user.get("created_at"),
                "account_age_days": None,
                "followers_count": total_k,
                "following_count": None,
                "media_count": None,
                "hidden_subscribers": False,
                "is_default_avatar": bool(user.get("is_default_avatar", False)),
                "bot_score": 0.0,
                "bot_type": BOT_TYPE_BENIGN,
                "indicators": {},
                "profile_metadata": {
                    "link_karma": link_k,
                    "comment_karma": comm_k,
                    "total_karma": total_k,
                    "is_mod": bool(user.get("is_mod", False)),
                    "has_verified_email": bool(user.get("has_verified_email", False)),
                    "description": user.get("description"),
                    "profile_image_url": user.get("profile_image_url"),
                    "source": data.get("source"),
                },
            }

        parent_id = raw_comment.get("parent_id")
        permalink = str(raw_comment.get("permalink") or "")
        comment_url = (
            f"https://www.reddit.com{permalink}"
            if permalink.startswith("/")
            else permalink or f"https://www.reddit.com/r/{subreddit_name}"
        )
        comment_text = str(raw_comment.get("text") or "")
        merged_urls = list(dict.fromkeys([*(raw_comment.get("urls") or []), *extract_urls(comment_text)]))
        posts.append(
            {
                "post_id": f"reddit:{comment_id}",
                "platform": "reddit",
                "platform_post_id": str(comment_id),
                "account_id": account_id,
                "target_context": target_context,
                "parent_post_id": f"reddit:{parent_id}" if parent_id else None,
                "is_reply": bool(raw_comment.get("is_reply", False)),
                "text": comment_text,
                "lang": detect_language(comment_text),
                "hashtags": extract_hashtags(comment_text),
                "urls": merged_urls,
                "published_at": raw_comment.get("created_at"),
                "like_count": int(raw_comment.get("score") or 0),
                "cluster_id": None,
                "nlp_metrics": {},
                "behavior_metrics": {},
                "raw_metadata": {
                    "subreddit": f"r/{raw_comment.get('subreddit') or subreddit_name}",
                    "post_id": raw_comment.get("post_id"),
                    "post_title": raw_comment.get("post_title"),
                    "permalink": permalink,
                    "comment_url": comment_url,
                    "source": data.get("source"),
                },
            }
        )

    return target_context


def _normalize_youtube_export(
    file_path: Path,
    data: Mapping[str, Any],
    accounts: dict[str, dict[str, Any]],
    posts: list[dict[str, Any]],
) -> str:
    """Normalize one YouTube raw JSON export into ``accounts`` and ``posts``; return target_context."""
    video_id = str(data.get("video_id") or file_path.stem.removeprefix("youtube_"))
    video_meta = data.get("video_metadata") or {}
    target_context = f"video:{video_id}"

    channels: Mapping[str, Mapping[str, Any]] = data.get("channels") or {}
    source_ch_id = video_meta.get("channel_id")
    source_ch = channels.get(source_ch_id) or {} if source_ch_id else {}
    source_ch_title = video_meta.get("channel_title") or source_ch.get("title")
    source_ch_handle = video_meta.get("channel_handle") or source_ch.get("customUrl")
    video_title = video_meta.get("video_title") or video_id
    video_url = video_meta.get("video_url") or f"https://www.youtube.com/watch?v={video_id}"

    for raw_comment in data.get("comments") or []:
        cid = raw_comment.get("author_channel_id")
        comment_id = raw_comment.get("comment_id")
        if not cid or not comment_id:
            continue

        account_id = f"youtube:{cid}"
        ch = channels.get(cid) or {}
        yt_handle: str | None = (
            raw_comment.get("author_display_name") or ch.get("customUrl") or ch.get("title")
        )
        if account_id not in accounts:
            accounts[account_id] = {
                "account_id": account_id,
                "platform": "youtube",
                "platform_account_id": str(cid),
                "handle": yt_handle,
                "display_name": ch.get("title") or yt_handle,
                "account_created_at": ch.get("publishedAt"),
                "account_age_days": None,
                "followers_count": ch.get("subscriberCount"),
                "following_count": None,
                "media_count": ch.get("videoCount"),
                "hidden_subscribers": bool(ch.get("hiddenSubscriberCount", False)),
                "is_default_avatar": False,
                "bot_score": 0.0,
                "bot_type": BOT_TYPE_BENIGN,
                "indicators": {},
                "profile_metadata": {
                    "country": normalize_country_code(ch.get("country")),
                    "customUrl": ch.get("customUrl"),
                    "viewCount": ch.get("viewCount"),
                    "description": ch.get("description"),
                },
            }

        parent_raw = raw_comment.get("parent_id")
        yt_text = str(raw_comment.get("text_original") or raw_comment.get("text_display") or "")
        posts.append(
            {
                "post_id": f"youtube:{comment_id}",
                "platform": "youtube",
                "platform_post_id": str(comment_id),
                "account_id": account_id,
                "target_context": target_context,
                "parent_post_id": f"youtube:{parent_raw}" if parent_raw else None,
                "is_reply": bool(raw_comment.get("is_reply", False)),
                "text": yt_text,
                "lang": detect_language(yt_text),
                "hashtags": extract_hashtags(yt_text),
                "urls": extract_urls(yt_text),
                "published_at": raw_comment.get("published_at"),
                "like_count": int(raw_comment.get("like_count") or 0),
                "cluster_id": None,
                "nlp_metrics": {},
                "behavior_metrics": {},
                "raw_metadata": {
                    "video_id": video_id,
                    "video_title": video_title,
                    "video_published_at": video_meta.get("video_published_at"),
                    "video_url": video_url,
                    "comment_url": f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}",
                    "source_channel_id": source_ch_id,
                    "source_channel_title": source_ch_title,
                    "source_channel_handle": source_ch_handle,
                },
            }
        )

    return target_context


def _normalize_x_export(
    file_path: Path,
    data: Mapping[str, Any],
    accounts: dict[str, dict[str, Any]],
    posts: list[dict[str, Any]],
) -> str:
    """Normalize one X (Twitter) raw JSON export into ``accounts`` and ``posts``; return target_context."""
    hashtag = str(data.get("hashtag") or file_path.stem.removeprefix("x_"))
    target_context = f"hashtag:{hashtag}"

    x_users: Mapping[str, Mapping[str, Any]] = data.get("users") or {}
    for raw_tweet in data.get("tweets") or []:
        uid = raw_tweet.get("author_id")
        tweet_id = raw_tweet.get("tweet_id")
        if not uid or not tweet_id:
            continue

        account_id = f"x:{uid}"
        user = x_users.get(str(uid)) or {}
        username = user.get("username") or str(uid)
        clean_username = str(username).lstrip("@")
        handle = f"@{clean_username}"

        if account_id not in accounts:
            accounts[account_id] = {
                "account_id": account_id,
                "platform": "x",
                "platform_account_id": str(uid),
                "handle": handle,
                "display_name": user.get("name") or handle,
                "account_created_at": user.get("created_at"),
                "account_age_days": None,
                "followers_count": user.get("followers_count"),
                "following_count": user.get("following_count"),
                "media_count": user.get("tweet_count"),
                "hidden_subscribers": False,
                "is_default_avatar": bool(user.get("is_default_avatar", False)),
                "bot_score": 0.0,
                "bot_type": BOT_TYPE_BENIGN,
                "indicators": {},
                "profile_metadata": {
                    "country": normalize_country_code(user.get("country"), user.get("location")),
                    "location": user.get("location"),
                    "description": user.get("description"),
                    "profile_image_url": user.get("profile_image_url"),
                    "verified": bool(user.get("verified", False)),
                    "source": data.get("source"),
                },
            }

        refs = raw_tweet.get("referenced_tweets") or []
        is_reply = any(r.get("type") == "replied_to" for r in refs)
        parent_ref = next((r.get("id") for r in refs if r.get("id")), None)
        metrics = raw_tweet.get("public_metrics") or {}

        tweet_text = str(raw_tweet.get("text") or "")
        raw_lang = str(raw_tweet.get("lang") or "").strip().lower()
        resolved_lang = raw_lang if raw_lang and raw_lang not in ("und", "unknown", "none") else detect_language(tweet_text)
        posts.append(
            {
                "post_id": f"x:{tweet_id}",
                "platform": "x",
                "platform_post_id": str(tweet_id),
                "account_id": account_id,
                "target_context": target_context,
                "parent_post_id": f"x:{parent_ref}" if parent_ref else None,
                "is_reply": is_reply,
                "text": tweet_text,
                "lang": resolved_lang,
                "hashtags": list(raw_tweet.get("hashtags") or []) or extract_hashtags(tweet_text),
                "urls": list(dict.fromkeys([*(raw_tweet.get("urls") or []), *extract_urls(tweet_text)])),
                "published_at": raw_tweet.get("created_at"),
                "like_count": int(metrics.get("like_count") or 0),
                "cluster_id": None,
                "nlp_metrics": {},
                "behavior_metrics": {},
                "raw_metadata": {
                    "hashtag": f"#{hashtag}",
                    "source": data.get("source"),
                    "tweet_url": f"https://x.com/{clean_username}/status/{tweet_id}",
                },
            }
        )

    return target_context


def backfill_post_metadata(posts: Sequence[dict[str, Any]]) -> dict[str, int]:
    """Enrich existing Neon posts in place with missing ``lang``, ``hashtags``, and ``urls``."""
    updated = {"lang": 0, "hashtags": 0, "urls": 0}
    for post in posts:
        text = str(post.get("text") or "")
        if not text:
            continue
        cur_lang = str(post.get("lang") or "").strip().lower()
        if not cur_lang or cur_lang in ("und", "unknown", "none"):
            detected = detect_language(text)
            if detected:
                post["lang"] = detected
                updated["lang"] += 1
        if not post.get("hashtags"):
            tags = extract_hashtags(text)
            if tags:
                post["hashtags"] = tags
                updated["hashtags"] += 1
        existing_urls = list(post.get("urls") or [])
        extracted_urls = extract_urls(text)
        if extracted_urls:
            merged = list(dict.fromkeys([*existing_urls, *extracted_urls]))
            if len(merged) > len(existing_urls):
                post["urls"] = merged
                updated["urls"] += 1
    return updated


_ACCOUNT_FILL_SCALARS: tuple[str, ...] = (
    "account_created_at",
    "followers_count",
    "following_count",
    "media_count",
)


def _merge_account_metadata(existing: dict[str, Any], candidate: Mapping[str, Any]) -> None:
    """Fill missing scalar fields and profile metadata keys without overwriting present values."""
    for field in _ACCOUNT_FILL_SCALARS:
        if existing.get(field) is None and candidate.get(field) is not None:
            existing[field] = candidate[field]
    if not existing.get("is_default_avatar") and candidate.get("is_default_avatar"):
        existing["is_default_avatar"] = True
    if not existing.get("hidden_subscribers") and candidate.get("hidden_subscribers"):
        existing["hidden_subscribers"] = True
    cur_meta = existing.setdefault("profile_metadata", {})
    cand_meta = candidate.get("profile_metadata")
    if isinstance(cur_meta, dict) and isinstance(cand_meta, Mapping):
        for key, val in cand_meta.items():
            if val is not None and val != "" and (cur_meta.get(key) is None or cur_meta.get(key) == ""):
                cur_meta[key] = val


def _merge_and_dedupe_posts(posts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate normalized posts by post_id while preserving order and merging tags/URLs."""
    deduped: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for post in posts:
        pid = str(post.get("post_id") or "")
        if not pid:
            deduped.append(post)
            continue
        existing = by_id.get(pid)
        if existing is None:
            by_id[pid] = post
            deduped.append(post)
            continue
        merged_tags = list(dict.fromkeys([*(existing.get("hashtags") or ()), *(post.get("hashtags") or ())]))
        merged_urls = list(dict.fromkeys([*(existing.get("urls") or ()), *(post.get("urls") or ())]))
        existing["hashtags"] = merged_tags
        existing["urls"] = merged_urls
    return deduped


def _normalize_export_entry(
    file_path: Path,
    data: Mapping[str, Any],
    platform_filter: str | None,
    accounts: dict[str, dict[str, Any]],
    posts: list[dict[str, Any]],
) -> str | None:
    """Dispatch one raw JSON export to its platform normalizer, honoring platform_filter."""
    if data.get("platform") == "reddit" or file_path.name.startswith("reddit_"):
        if platform_filter and platform_filter != "reddit":
            return None
        return _normalize_reddit_export(data, accounts, posts)
    if "comments" in data or file_path.name.startswith("youtube_"):
        if platform_filter and platform_filter != "youtube":
            return None
        return _normalize_youtube_export(file_path, data, accounts, posts)
    if "tweets" in data or file_path.name.startswith("x_"):
        if platform_filter and platform_filter != "x":
            return None
        return _normalize_x_export(file_path, data, accounts, posts)
    return None


def load_and_normalize_exports(
    json_files: Sequence[Path],
    platform_filter: str | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[str], datetime]:
    """Load YouTube, X, and Reddit raw JSON files into unified accounts and posts structures."""
    accounts: dict[str, dict[str, Any]] = {}
    posts: list[dict[str, Any]] = []
    target_contexts: list[str] = []
    reference_times: list[datetime] = []

    for file_path in json_files:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        file_accounts: dict[str, dict[str, Any]] = {}
        ctx = _normalize_export_entry(file_path, data, platform_filter, file_accounts, posts)
        if ctx is None:
            continue
        target_contexts.append(ctx)
        fetched_dt = parse_iso_datetime(data.get("fetched_at"))
        if fetched_dt is not None:
            reference_times.append(fetched_dt)
        for aid, acc in file_accounts.items():
            if aid in accounts:
                _merge_account_metadata(accounts[aid], acc)
            else:
                accounts[aid] = acc

    ref_time = max(reference_times) if reference_times else datetime.now(timezone.utc)
    return accounts, _merge_and_dedupe_posts(posts), list(dict.fromkeys(target_contexts)), ref_time
