"""Arctic Shift public Reddit research archive API client and normalizers."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from collectors.reddit_samples import extract_reddit_urls
from collectors.reddit_source import DEFAULT_USER_AGENT

ARCTIC_SHIFT_BASE_URL = "https://arctic-shift.photon-reddit.com"
ARCTIC_SHIFT_MAX_PROBE_COMMENTS = 500

_REDDIT_USER_PREFIX_RE = re.compile(r"^u/", re.IGNORECASE)
_BASE36_USER_ID_RE = re.compile(r"^[a-z0-9]{4,16}$", re.IGNORECASE)

IGNORED_AUTHORS = frozenset({"[deleted]", "AutoModerator"})
REMOVED_BODIES = frozenset({"[deleted]", "[removed]"})

_TRANSIENT_ERROR_MARKERS = (
    "HTTP 429",
    "Fehler 422",
    "Fehler 5",
    "Timeout",
    "nicht erreichbar",
)


class ArcticShiftError(RuntimeError):
    """Raised when the Arctic Shift public Reddit archive API fails or returns an error."""


def utc_iso_from_timestamp(timestamp: Any) -> str | None:
    """Convert Unix timestamp or datetime into a UTC ISO-8601 string."""
    if timestamp is None:
        return None
    if isinstance(timestamp, datetime):
        dt = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    try:
        return datetime.fromtimestamp(float(timestamp), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def is_default_reddit_avatar(icon_img: str | None) -> bool:
    """Return True if a Reddit avatar URL points to a default avatar."""
    if not icon_img:
        return True
    low = icon_img.lower()
    return "avatar_default" in low or "default_avatar" in low


def _parse_epoch_int(value: Any) -> int | None:
    """Parse a numeric Unix timestamp into an integer, returning None on invalid input."""
    if value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def normalize_arctic_shift_comment(
    raw: Mapping[str, Any],
    fallback_subreddit: str = "",
    post_titles: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """Normalize an Arctic Shift comment JSON object into the botdetec Reddit comment schema."""
    body = str(raw.get("body") or "").strip()
    if not body or body in REMOVED_BODIES:
        return None
    author = str(raw.get("author") or "").strip()
    if not author or author in IGNORED_AUTHORS:
        return None
    comment_id = str(raw.get("id") or "").strip()
    if not comment_id:
        return None

    raw_afn = str(raw.get("author_fullname") or "").strip()
    author_id = raw_afn.removeprefix("t2_") if raw_afn.startswith("t2_") else (raw_afn or author)

    raw_link_id = str(raw.get("link_id") or "").strip()
    post_id = raw_link_id.removeprefix("t3_") if raw_link_id.startswith("t3_") else raw_link_id
    subreddit = str(raw.get("subreddit") or fallback_subreddit or "").strip()

    raw_parent = str(raw.get("parent_id") or "").strip()
    is_reply = raw_parent.startswith("t1_")
    parent_comment_id = raw_parent[3:] if is_reply else None

    post_title = str(
        raw.get("link_title")
        or (post_titles or {}).get(post_id)
        or (f"r/{subreddit} ({post_id})" if post_id else f"r/{subreddit}")
    ).strip()

    permalink = str(raw.get("permalink") or "").strip()
    if not permalink and subreddit and post_id:
        permalink = f"/r/{subreddit}/comments/{post_id}/_/{comment_id}/"

    return {
        "comment_id": comment_id,
        "author_id": author_id,
        "author_username": author,
        "post_id": post_id,
        "post_title": post_title,
        "subreddit": subreddit,
        "parent_id": parent_comment_id,
        "is_reply": is_reply,
        "text": body,
        "urls": extract_reddit_urls(body),
        "created_at": utc_iso_from_timestamp(raw.get("created_utc")),
        "score": int(raw.get("score") or 0),
        "permalink": permalink,
    }


def normalize_arctic_shift_user(
    author_id: str,
    username: str,
    archive_entry: Mapping[str, Any] | None = None,
    *,
    profile_img: str | None = None,
    is_mod: bool = False,
) -> dict[str, Any]:
    """Build a botdetec Reddit user dict from Arctic Shift ``/api/users/ids`` metadata + comment cues."""
    meta = (archive_entry or {}).get("_meta") or {}
    earliest_candidates = [
        ts
        for ts in (meta.get("earliest_comment_at"), meta.get("earliest_post_at"))
        if ts is not None
    ]
    created_at = utc_iso_from_timestamp(min(earliest_candidates)) if earliest_candidates else None

    link_karma = meta.get("post_karma")
    comment_karma = meta.get("comment_karma")
    total_karma = meta.get("total_karma")
    if total_karma is None and (link_karma is not None or comment_karma is not None):
        total_karma = int(link_karma or 0) + int(comment_karma or 0)

    raw_name = str((archive_entry or {}).get("author") or username).strip()
    clean_user = _REDDIT_USER_PREFIX_RE.sub("", raw_name)
    return {
        "author_id": str(author_id),
        "username": clean_user,
        "name": f"u/{clean_user}",
        "created_at": created_at,
        "link_karma": int(link_karma) if link_karma is not None else None,
        "comment_karma": int(comment_karma) if comment_karma is not None else None,
        "total_karma": int(total_karma) if total_karma is not None else None,
        "num_posts": int(meta["num_posts"]) if meta.get("num_posts") is not None else None,
        "num_comments": int(meta["num_comments"]) if meta.get("num_comments") is not None else None,
        "is_mod": bool(is_mod),
        "has_verified_email": False,
        "profile_image_url": profile_img,
        "is_default_avatar": is_default_reddit_avatar(profile_img) if profile_img else False,
        "description": "",
        "in_user_archive": bool(archive_entry),
    }


def _rank_active_threads(
    recent_rows: Sequence[Mapping[str, Any]],
    known: set[str],
) -> list[str]:
    """Rank thread IDs by unseen active comment count, then total active comment count."""
    thread_counts: Counter[str] = Counter()
    thread_unseen: Counter[str] = Counter()
    for row in recent_rows:
        body = str(row.get("body") or "").strip()
        author = str(row.get("author") or "").strip()
        lid = str(row.get("link_id") or "").removeprefix("t3_")
        cid = str(row.get("id") or "")
        if lid and body and body not in REMOVED_BODIES and author and author not in IGNORED_AUTHORS:
            thread_counts[lid] += 1
            if cid and cid not in known:
                thread_unseen[lid] += 1
    return sorted(
        thread_counts.keys(),
        key=lambda pid: (thread_unseen[pid], thread_counts[pid]),
        reverse=True,
    )


def _normalize_comment_batch(
    raw_comments: Sequence[Mapping[str, Any]],
    *,
    subreddit: str,
    post_titles: Mapping[str, str],
    max_comments: int,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Normalize unique comments up to ``max_comments`` and extract per-author metadata cues."""
    comments: list[dict[str, Any]] = []
    seen_cids: set[str] = set()
    author_cues: dict[str, dict[str, Any]] = {}

    for raw in raw_comments:
        norm = normalize_arctic_shift_comment(
            raw,
            fallback_subreddit=subreddit,
            post_titles=post_titles,
        )
        if norm is None or norm["comment_id"] in seen_cids:
            continue
        seen_cids.add(norm["comment_id"])
        comments.append(norm)

        aid = norm["author_id"]
        cue = author_cues.setdefault(
            aid,
            {"username": norm["author_username"], "profile_img": None, "is_mod": False},
        )
        if not cue["profile_img"] and raw.get("profile_img"):
            cue["profile_img"] = str(raw["profile_img"])
        if raw.get("distinguished") == "moderator":
            cue["is_mod"] = True

        if len(comments) >= max_comments:
            break
    return comments, author_cues


def _build_posts_scanned(
    comments: Sequence[Mapping[str, Any]],
    merged_posts: Mapping[str, Mapping[str, Any]],
    subreddit: str,
) -> dict[str, dict[str, Any]]:
    """Build deduplicated post summary metadata for all posts referenced in ``comments``."""
    seen_posts: dict[str, dict[str, Any]] = {}
    for comment in comments:
        pid = str(comment.get("post_id") or "")
        if not pid or pid in seen_posts:
            continue
        pm = merged_posts.get(pid) or {}
        perm = str(pm.get("permalink") or "")
        seen_posts[pid] = {
            "post_id": pid,
            "title": str(pm.get("title") or comment.get("post_title") or pid),
            "subreddit": str(pm.get("subreddit") or comment.get("subreddit") or subreddit),
            "url": (
                f"https://www.reddit.com{perm}"
                if perm.startswith("/")
                else f"https://www.reddit.com/comments/{pid}"
            ),
        }
    return seen_posts


class ArcticShiftClient:
    """Client for the free, public Arctic Shift Reddit research archive API (no API key needed)."""

    def __init__(
        self,
        base_url: str = ARCTIC_SHIFT_BASE_URL,
        user_agent: str | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.user_agent = (
            user_agent or os.getenv("REDDIT_USER_AGENT") or DEFAULT_USER_AGENT
        ).strip()
        self.timeout = timeout

    def _try_get_json_once(
        self,
        path: str,
        params: Mapping[str, Any],
    ) -> tuple[dict[str, Any] | None, ArcticShiftError | None]:
        """Run one GET attempt and return ``(payload, None)`` or ``(None, error)``."""
        try:
            return self._get_json_once(path, params), None
        except ArcticShiftError as exc:
            return None, exc

    def _get_json(self, path: str, params: Mapping[str, Any], retries: int = 4) -> dict[str, Any]:
        """GET with exponential backoff for transient overload errors (422/429/5xx/'Timeout')."""
        for attempt in range(retries + 1):
            payload, exc = self._try_get_json_once(path, params)
            if payload is not None:
                return payload
            assert exc is not None
            msg = str(exc)
            transient = any(marker in msg for marker in _TRANSIENT_ERROR_MARKERS)
            if not transient or attempt >= retries:
                raise exc
            time.sleep(2.0 * (2**attempt))
        raise AssertionError("unreachable")

    def _get_json_once(self, path: str, params: Mapping[str, Any]) -> dict[str, Any]:
        query = urllib.parse.urlencode(
            {k: v for k, v in params.items() if v is not None and v != ""}
        )
        url = f"{self.base_url}{path}?{query}" if query else f"{self.base_url}{path}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise ArcticShiftError(
                    "Arctic Shift API meldet HTTP 429 (Rate-Limit). Bitte kurz warten und erneut versuchen."
                ) from exc
            raise ArcticShiftError(
                f"Arctic Shift API HTTP-Fehler {exc.code} bei {path}: {exc.reason}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ArcticShiftError(
                f"Arctic Shift API nicht erreichbar ({exc})."
            ) from exc
        except json.JSONDecodeError as exc:
            raise ArcticShiftError(f"Ungültige JSON-Antwort von Arctic Shift ({exc}).") from exc

        if isinstance(data, Mapping) and data.get("error"):
            raise ArcticShiftError(f"Arctic Shift Fehler: {data.get('error')}")
        return dict(data) if isinstance(data, Mapping) else {"data": []}

    def _fetch_batched_by_ids(
        self,
        path: str,
        ids: Sequence[str],
        batch_size: int,
    ) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(ids), batch_size):
            batch = ids[i : i + batch_size]
            try:
                resp = self._get_json(path, {"ids": ",".join(batch)})
            except ArcticShiftError:
                continue
            for item in resp.get("data") or []:
                if isinstance(item, Mapping) and item.get("id"):
                    out[str(item["id"])] = dict(item)
        return out

    def _fetch_posts_by_ids(self, post_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        unique = list(dict.fromkeys(pid.removeprefix("t3_") for pid in post_ids if pid))
        return self._fetch_batched_by_ids("/api/posts/ids", unique, batch_size=100)

    def _fetch_users_by_ids(self, author_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        unique = list(
            dict.fromkeys(
                aid.removeprefix("t2_")
                for aid in author_ids
                if aid and _BASE36_USER_ID_RE.match(aid.removeprefix("t2_"))
            )
        )
        return self._fetch_batched_by_ids("/api/users/ids", unique, batch_size=200)

    @staticmethod
    def _consume_comment_page(
        rows: Sequence[Any],
        *,
        collected: list[dict[str, Any]],
        seen_ids: set[str],
        known: set[str],
        want_unseen: int,
        max_comments: int,
        unseen_count: int,
    ) -> tuple[int | None, int, int]:
        """Filter and append one page of comment rows; return ``(oldest_ts, added, unseen_count)``."""
        oldest_ts: int | None = None
        added = 0
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            ts_int = _parse_epoch_int(row.get("created_utc"))
            if ts_int is not None:
                oldest_ts = ts_int if oldest_ts is None else min(oldest_ts, ts_int)
            cid = str(row.get("id") or "")
            if not cid or cid in seen_ids:
                continue
            seen_ids.add(cid)
            if want_unseen and cid in known:
                continue
            collected.append(dict(row))
            added += 1
            if cid not in known:
                unseen_count += 1
            if (want_unseen and unseen_count >= want_unseen) or (
                not want_unseen and len(collected) >= max_comments
            ):
                break
        return oldest_ts, added, unseen_count

    def _fetch_paginated_comments(
        self,
        base_params: Mapping[str, Any],
        max_comments: int,
        known_comment_ids: set[str] | None = None,
        target_unseen: int | None = None,
    ) -> list[dict[str, Any]]:
        known = known_comment_ids or set()
        want_unseen = int(target_unseen) if (known and target_unseen and target_unseen > 0) else 0

        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        unseen_count = 0
        before_ts: int | None = None
        base_pages = max(1, (max_comments + 99) // 100 + 1)
        max_pages = max(base_pages + 5, 8) if want_unseen else base_pages

        for page in range(max_pages):
            remaining = (
                max(50, want_unseen - unseen_count)
                if want_unseen
                else max_comments - len(collected)
            )
            if (want_unseen and unseen_count >= want_unseen) or (not want_unseen and remaining <= 0):
                break

            params = {**base_params, "limit": min(100, max(10, remaining)), "sort": "desc"}
            if before_ts is not None:
                params["before"] = before_ts

            rows = self._get_json("/api/comments/search", params).get("data") or []
            if not rows:
                break

            oldest_ts, added_this_page, unseen_count = self._consume_comment_page(
                rows,
                collected=collected,
                seen_ids=seen_ids,
                known=known,
                want_unseen=want_unseen,
                max_comments=max_comments,
                unseen_count=unseen_count,
            )
            if len(rows) < params["limit"] or oldest_ts is None:
                break
            if not want_unseen and added_this_page == 0:
                break
            before_ts = oldest_ts - 1
            if page < max_pages - 1:
                time.sleep(0.15)

        return collected

    def _assemble_payload(
        self,
        *,
        target_kind: str,
        target_value: str,
        subreddit: str,
        raw_comments: Sequence[Mapping[str, Any]],
        post_meta_by_id: Mapping[str, Mapping[str, Any]],
        max_comments: int,
    ) -> dict[str, Any]:
        missing_pids = [
            str(r.get("link_id") or "").removeprefix("t3_")
            for r in raw_comments
            if not r.get("link_title")
            and str(r.get("link_id") or "").removeprefix("t3_") not in post_meta_by_id
        ]
        merged_posts: dict[str, dict[str, Any]] = {
            pid: dict(meta) for pid, meta in post_meta_by_id.items()
        }
        if missing_pids:
            merged_posts.update(self._fetch_posts_by_ids(missing_pids))

        post_titles = {
            pid: str(meta.get("title") or "").strip()
            for pid, meta in merged_posts.items()
            if meta.get("title")
        }
        comments, author_cues = _normalize_comment_batch(
            raw_comments,
            subreddit=subreddit,
            post_titles=post_titles,
            max_comments=max_comments,
        )

        archive_users = self._fetch_users_by_ids(list(author_cues.keys()))
        users = {
            aid: normalize_arctic_shift_user(
                author_id=aid,
                username=cue["username"],
                archive_entry=archive_users.get(aid),
                profile_img=cue["profile_img"],
                is_mod=cue["is_mod"],
            )
            for aid, cue in author_cues.items()
        }
        seen_posts = _build_posts_scanned(comments, merged_posts, subreddit)

        resolved_sub = (
            subreddit
            or (comments[0]["subreddit"] if comments else "")
            or next((p["subreddit"] for p in seen_posts.values() if p.get("subreddit")), "")
        )
        comments.sort(key=lambda c: c.get("created_at") or "", reverse=True)
        return {
            "platform": "reddit",
            "target_kind": target_kind,
            "target_value": target_value,
            "subreddit": resolved_sub,
            "source": "arctic_shift",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "posts_scanned": list(seen_posts.values()),
            "comments": comments,
            "users": users,
        }

    def _collect_thread_comments(
        self,
        candidate_post_ids: Sequence[str],
        *,
        max_posts: int,
        max_comments: int,
        known: set[str],
        target_new: int,
    ) -> tuple[list[dict[str, Any]], set[str], list[str], int]:
        """Fetch comments across candidate threads, spilling into overflow threads when needed."""
        combined_rows: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        scanned_post_ids: list[str] = []
        unseen_collected = 0
        if not candidate_post_ids:
            return combined_rows, seen_cids, scanned_post_ids, unseen_collected

        base_post_count = max(1, min(max_posts, len(candidate_post_ids)))
        per_post_cap = max(15, (max_comments + base_post_count - 1) // base_post_count + 10)
        for idx, pid in enumerate(candidate_post_ids):
            in_overflow = idx >= max_posts
            target_met = not target_new or unseen_collected >= target_new
            if (in_overflow and target_met) or (not in_overflow and len(combined_rows) >= max_comments and target_met):
                break

            fetch_cap = (
                min(max_comments, max(50, target_new - unseen_collected + 10))
                if in_overflow
                else per_post_cap
            )
            thread_rows = self._fetch_paginated_comments(
                {"link_id": pid},
                max_comments=fetch_cap,
                known_comment_ids=known if target_new else None,
                target_unseen=fetch_cap if target_new else None,
            )
            scanned_post_ids.append(pid)
            for row in thread_rows:
                cid = str(row.get("id") or "")
                if cid and cid not in seen_cids:
                    seen_cids.add(cid)
                    combined_rows.append(row)
                    if cid not in known:
                        unseen_collected += 1
        return combined_rows, seen_cids, scanned_post_ids, unseen_collected

    @staticmethod
    def _top_up_recent_comments(
        combined_rows: list[dict[str, Any]],
        seen_cids: set[str],
        recent_rows: Sequence[dict[str, Any]],
        *,
        known: set[str],
        max_comments: int,
        target_new: int,
        unseen_collected: int,
    ) -> None:
        """Top up ``combined_rows`` with remaining recent subreddit comments, preferring unseen."""
        if len(combined_rows) >= max_comments and (not target_new or unseen_collected >= target_new):
            return
        ordered_recent = (
            sorted(recent_rows, key=lambda r: str(r.get("id") or "") in known)
            if known
            else recent_rows
        )
        for row in ordered_recent:
            cid = str(row.get("id") or "")
            if not cid or cid in seen_cids:
                continue
            seen_cids.add(cid)
            combined_rows.append(row)
            if cid not in known:
                unseen_collected += 1
            if len(combined_rows) >= max_comments + 15 and (
                not target_new or unseen_collected >= target_new
            ):
                break

    def fetch_subreddit(
        self,
        subreddit_name: str,
        max_posts: int = 3,
        max_comments: int = 100,
        known_comment_ids: set[str] | None = None,
        min_new_comments: int | None = None,
    ) -> dict[str, Any]:
        """Fetch recent active threads & comments in a subreddit via Arctic Shift.

        When ``known_comment_ids`` and ``min_new_comments`` are provided, threads with
        unseen comments are prioritized and scanning spills over to additional threads
        beyond ``max_posts`` until ``min_new_comments`` new comments are collected.
        """
        known = known_comment_ids or set()
        target_new = min(max_comments, min_new_comments) if (min_new_comments and min_new_comments > 0) else 0

        probe_limit = min(
            ARCTIC_SHIFT_MAX_PROBE_COMMENTS,
            max(40, max_comments * (2 if target_new else 1), max_posts * 20),
        )
        recent_rows = self._fetch_paginated_comments(
            {"subreddit": subreddit_name},
            max_comments=probe_limit,
            known_comment_ids=known if target_new else None,
            target_unseen=target_new if target_new else None,
        )
        if not recent_rows:
            return {
                "platform": "reddit",
                "target_kind": "subreddit",
                "target_value": subreddit_name,
                "subreddit": subreddit_name,
                "source": "arctic_shift",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "posts_scanned": [],
                "comments": [],
                "users": {},
            }

        ranked_post_ids = _rank_active_threads(recent_rows, known)
        max_threads_to_scan = max(max_posts * 4, 12) if target_new else max(1, max_posts)
        candidate_post_ids = ranked_post_ids[:max_threads_to_scan]

        combined_rows, seen_cids, scanned_post_ids, unseen_collected = self._collect_thread_comments(
            candidate_post_ids,
            max_posts=max_posts,
            max_comments=max_comments,
            known=known,
            target_new=target_new,
        )
        self._top_up_recent_comments(
            combined_rows,
            seen_cids,
            recent_rows,
            known=known,
            max_comments=max_comments,
            target_new=target_new,
            unseen_collected=unseen_collected,
        )
        if known:
            combined_rows.sort(key=lambda r: str(r.get("id") or "") in known)

        post_meta = self._fetch_posts_by_ids(scanned_post_ids or candidate_post_ids[:max_posts])
        return self._assemble_payload(
            target_kind="subreddit",
            target_value=subreddit_name,
            subreddit=subreddit_name,
            raw_comments=combined_rows,
            post_meta_by_id=post_meta,
            max_comments=max_comments,
        )

    def fetch_post(self, post_id: str, max_comments: int = 100) -> dict[str, Any]:
        """Fetch comments & user profiles for a single Reddit thread via Arctic Shift."""
        clean_pid = post_id.removeprefix("t3_").strip()
        post_meta = self._fetch_posts_by_ids([clean_pid])
        sub_name = str((post_meta.get(clean_pid) or {}).get("subreddit") or "")

        raw_comments = self._fetch_paginated_comments({"link_id": clean_pid}, max_comments=max_comments)
        return self._assemble_payload(
            target_kind="post",
            target_value=clean_pid,
            subreddit=sub_name,
            raw_comments=raw_comments,
            post_meta_by_id=post_meta,
            max_comments=max_comments,
        )
