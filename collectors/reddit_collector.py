"""Reddit collector supporting PRAW OAuth2 API, Arctic Shift public research API, and sample fallback.

``praw`` is imported lazily inside live OAuth2 methods so importing this module never pulls in
optional networking clients at dashboard startup.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from collectors.reddit_source import (
    DEFAULT_USER_AGENT,
    parse_reddit_target,
    resolve_reddit_source,
)
from core.env import RAW_DATA_DIR, load_project_env, write_json_export
from core.text import safe_filename_tag as _safe_filename_part

logger = logging.getLogger(__name__)

_URL_RE = re.compile(r"https?://[^\s\)\]>\"']+", re.IGNORECASE)
_REDDIT_USER_PREFIX_RE = re.compile(r"^u/", re.IGNORECASE)
_BASE36_USER_ID_RE = re.compile(r"^[a-z0-9]{4,16}$", re.IGNORECASE)

_IGNORED_AUTHORS = frozenset({"[deleted]", "AutoModerator"})
_REMOVED_BODIES = frozenset({"[deleted]", "[removed]"})

# Static sample-fallback user & content pools
_SAMPLE_NORMAL_USERS: tuple[tuple[str, int, int, int, bool, bool, str], ...] = (
    ("KaffeeUndCode", 2450, 9820, 1850, False, True, "Softwareentwickler & Hobbykoch."),
    ("Nordlicht_HH", 890, 4310, 1420, False, True, "Aus dem Norden. Politik, Bahn, Technik."),
    ("Dr_Lesezeichen", 3120, 15400, 2680, True, True, "Wissenschaft & Medienkompetenz."),
    ("RadwegPlaner", 410, 2890, 1190, False, True, "Verkehrswende & Stadtplanung."),
    ("AlpenWanderer88", 620, 3450, 1640, False, True, ""),
    ("DatenschutzNerd", 1540, 7210, 2110, False, True, "Open Source, Linux, Privacy."),
    ("AlltagsPhysik", 780, 5120, 1340, False, True, "Erkläre gerne komplizierte Dinge einfach."),
    ("MittelstandPM", 340, 1980, 980, False, True, ""),
)

_SAMPLE_IRONY_USERS: tuple[tuple[str, int, int, int, bool, bool, str], ...] = (
    ("SarkasmusDetektor", 1920, 12300, 2240, False, True, "Kein /s nötig."),
    ("ZynischerRealist", 540, 6480, 1790, False, True, "Kritische Einordnung seit 2019."),
    ("BuerokratieFan", 1180, 8920, 1510, False, True, "Faxgerät läuft noch."),
    ("Gegenwind_DE", 430, 3910, 1120, False, True, "Immer skeptisch bleiben."),
)

# Realistic Reddit bot archetypes: auto-generated Word-Word-1234 handles, low karma, young/sleeper
_SAMPLE_BOT_TEMPLATES: tuple[tuple[str, int, int, int, bool, bool, str], ...] = (
    ("Silent-Signal-", 1, -2, 3, False, False, ""),
    ("Rapid_Drop_", 0, 1, 2, False, False, "DM for exclusive crypto signals"),
    ("Lucky-Vault-", 2, 0, 5, False, False, ""),
    ("Calm_Trader_", 1, 3, 240, False, False, ""),  # Sleeper account
    ("Fast-Claim-", 0, -4, 1, False, False, "Verified Airdrop Alerts"),
    ("Auto_Mint_", 3, 2, 4, False, False, ""),
)

_SAMPLE_IRONY_TEXTS: tuple[str, ...] = (
    "Klar, das lösen wir bestimmt einfach mit noch einem Arbeitskreis und drei neuen Formularen per Fax. Funktioniert seit 1998 tadellos.",
    "Unpopuläre Meinung: Bevor wir alle sechs Monate die nächste Sau durchs Dorf treiben, könnten wir vielleicht erstmal die Grundlagen reparieren.",
    "Ich warte schon auf den Moment, in dem das als 'historischer Durchbruch' verkauft wird, obwohl sich am Ende genau gar nichts ändert.",
    "Widerspruch zu dem Hype-Kommentar oben: Kritische Nachfragen sind keine Panikmache, sondern genau das, wofür solche Threads da sind.",
)

_SAMPLE_BOT_SPAM_TEXTS: tuple[str, ...] = (
    "🚀 Instant crypto bonus live right now! Verified payout for new wallets 👉 https://claim-airdrop-bonus.xyz/reddit-drop",
    "🔥 Don't miss the 2x USDT staking snapshot — limited slots open today: https://free-usdt-mint.top/verify",
)
_SAMPLE_BOT_SHILL_PROMPTS: tuple[str, ...] = (
    "Has anyone actually tested the new automated trading bot mentioned here? Looking for a legit link.",
)
_SAMPLE_BOT_SHILL_REPLIES: tuple[str, ...] = (
    "Yes! I used https://fast-reward-vault.click/start yesterday and got instant profits, 100% legit check it out now!",
    "Same here, https://fast-reward-vault.click/start worked immediately for me, best platform right now!",
)


def _utc_iso(timestamp: Any) -> str | None:
    if timestamp is None:
        return None
    if isinstance(timestamp, datetime):
        dt = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    try:
        return datetime.fromtimestamp(float(timestamp), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _extract_urls(text: str) -> list[str]:
    if not text:
        return []
    seen: list[str] = []
    for match in _URL_RE.findall(text):
        cleaned = match.rstrip(".,;:!?")
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


def _is_default_reddit_avatar(icon_img: str | None) -> bool:
    if not icon_img:
        return True
    low = icon_img.lower()
    return "avatar_default" in low or "default_avatar" in low


def _normalize_redditor(author: Any) -> dict[str, Any] | None:
    """Normalize a PRAW Redditor object into the botdetec Reddit user schema."""
    if author is None:
        return None
    try:
        username = getattr(author, "name", None)
        if not username or username in _IGNORED_AUTHORS:
            return None
        author_id = str(getattr(author, "id", None) or username)
        created_at = _utc_iso(getattr(author, "created_utc", None))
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
            "is_default_avatar": _is_default_reddit_avatar(icon_img),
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
    if not body or body in _REMOVED_BODIES:
        return None
    author = getattr(comment, "author", None)
    username = getattr(author, "name", None) if author is not None else None
    if not username or username in _IGNORED_AUTHORS:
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
        "urls": _extract_urls(body),
        "created_at": _utc_iso(getattr(comment, "created_utc", None)),
        "score": score,
        "permalink": permalink,
    }


def generate_sample_reddit_data(
    target_kind: str,
    target_value: str,
    max_comments: int = 50,
    max_posts: int = 3,
) -> dict[str, Any]:
    """Generate realistic, target-specific sample Reddit data matching the live PRAW schema.

    Uses a deterministic seed derived from ``(target_kind, target_value)`` so different
    subreddits/threads get distinct account IDs and realistic variation in bot rates.
    """
    now = datetime.now(timezone.utc)
    seed_key = f"reddit-sample-{target_kind}-{target_value.lower()}-{max_comments}"
    rng = random.Random(seed_key)
    tag_hash = zlib.crc32(f"{target_kind}:{target_value.lower()}".encode()) % 900_000 + 100_000

    subreddit = target_value if target_kind == "subreddit" else "de"
    base_post_id = target_value if target_kind == "post" else f"r{tag_hash:06x}"[:7]

    # Target-specific variation in bot ratio (18% - 34%) so different subreddits look distinct
    bot_ratio = rng.uniform(0.18, 0.34)
    irony_ratio = rng.uniform(0.20, 0.28)

    bot_specs = [
        (f"{prefix}{rng.randint(1000, 9999)}", link_k, comm_k, age_d, is_mod, verified_mail, desc)
        for prefix, link_k, comm_k, age_d, is_mod, verified_mail, desc in _SAMPLE_BOT_TEMPLATES
    ]

    post_titles = [
        f"Diskussion: Aktuelle Entwicklungen in r/{subreddit}",
        f"Erfahrungsbericht & Quellenlage zu r/{subreddit} (Megathread)",
        f"Was haltet ihr von den neuen Vorschlägen in r/{subreddit}?",
    ][: max(1, min(max_posts, 3)) if target_kind == "subreddit" else 1]

    normal_texts = [
        f"Guter Punkt im Artikel. Gerade im Kontext von r/{subreddit} fehlt oft die saubere Datenbasis für langfristige Vergleiche.",
        "Kann ich aus der Praxis bestätigen — wir haben das im Team letztes Quartal ähnlich beobachtet, die Zahlen schwanken aber stark nach Region.",
        "Danke für die Zusammenfassung! Hat jemand noch die Originalstudie als PDF? Der Link im Artikel führt leider hinter eine Paywall.",
        "Ich sehe das differenzierter: Einerseits spart das Verfahren Zeit, andererseits entstehen neue Abhängigkeiten, die man vorher prüfen muss.",
        "Wichtiger Hinweis in Absatz 3: Die Methodik vergleicht unterschiedliche Zeiträume, deshalb sollte man das Ergebnis nicht überbewerten.",
        "Spannende Debatte hier. Wenn man sich die offiziellen Berichte anschaut, sieht die Lage deutlich unspektakulärer aus als in der Überschrift.",
    ]

    users: dict[str, dict[str, Any]] = {}

    def _register_user(uid: str, spec: tuple[Any, ...], is_bot: bool) -> None:
        if uid in users:
            return
        uname, link_k, comm_k, age_d, is_mod, verified_mail, desc = spec
        created_at = (now - timedelta(days=age_d, hours=rng.randint(0, 23))).isoformat()
        icon_img = (
            "https://www.redditstatic.com/avatars/defaults/v2/avatar_default_3.png"
            if is_bot
            else f"https://styles.redditmedia.com/t5_{uid}/styles/profileIcon_{uid}.png"
        )
        users[uid] = {
            "author_id": uid,
            "username": uname,
            "name": f"u/{uname}",
            "created_at": created_at,
            "link_karma": link_k,
            "comment_karma": comm_k,
            "total_karma": link_k + comm_k,
            "is_mod": is_mod,
            "has_verified_email": verified_mail,
            "profile_image_url": icon_img,
            "is_default_avatar": is_bot,
            "description": desc,
        }

    bot_count = max(2, round(max_comments * bot_ratio)) if max_comments >= 6 else 0
    irony_count = max(1, round(max_comments * irony_ratio)) if max_comments >= 4 else 0
    normal_count = max(0, max_comments - bot_count - irony_count)

    categories = ["normal"] * normal_count + ["irony"] * irony_count + ["bot"] * bot_count
    rng.shuffle(categories)

    comments: list[dict[str, Any]] = []
    burst_anchor = now - timedelta(minutes=14)
    bot_idx = 0
    shill_root_id: str | None = None

    for idx, cat in enumerate(categories):
        p_idx = idx % len(post_titles)
        pid = base_post_id if p_idx == 0 else f"{base_post_id[:5]}{p_idx}"
        ptitle = post_titles[p_idx]
        cid = f"c{tag_hash:05x}{idx:03x}"

        if cat == "normal":
            u_idx = rng.randrange(len(_SAMPLE_NORMAL_USERS))
            uid = f"rd_{tag_hash}_n{u_idx:02d}"
            _register_user(uid, _SAMPLE_NORMAL_USERS[u_idx], is_bot=False)
            text = rng.choice(normal_texts)
            created_at = (now - timedelta(minutes=rng.randint(12, 480))).isoformat()
            score = rng.randint(2, 145)
            parent_id = None
            is_reply = False

        elif cat == "irony":
            u_idx = rng.randrange(len(_SAMPLE_IRONY_USERS))
            uid = f"rd_{tag_hash}_i{u_idx:02d}"
            _register_user(uid, _SAMPLE_IRONY_USERS[u_idx], is_bot=False)
            text = rng.choice(_SAMPLE_IRONY_TEXTS)
            created_at = (now - timedelta(minutes=rng.randint(15, 520))).isoformat()
            score = rng.randint(8, 310)
            parent_id = None
            is_reply = False

        else:
            b_idx = bot_idx % len(bot_specs)
            uid = f"rd_{tag_hash}_b{b_idx:02d}"
            _register_user(uid, bot_specs[b_idx], is_bot=True)
            created_at = (burst_anchor + timedelta(seconds=bot_idx * rng.randint(3, 8))).isoformat()
            score = rng.randint(-3, 2)
            # First bot posts a shill question; next two bots reply to it (reply-chain coordination)
            if bot_idx == 0:
                text = _SAMPLE_BOT_SHILL_PROMPTS[0]
                shill_root_id = cid
                parent_id = None
                is_reply = False
            elif bot_idx in (1, 2) and shill_root_id:
                text = _SAMPLE_BOT_SHILL_REPLIES[(bot_idx - 1) % len(_SAMPLE_BOT_SHILL_REPLIES)]
                parent_id = shill_root_id
                is_reply = True
            else:
                text = _SAMPLE_BOT_SPAM_TEXTS[bot_idx % len(_SAMPLE_BOT_SPAM_TEXTS)]
                parent_id = None
                is_reply = False
            bot_idx += 1

        comments.append(
            {
                "comment_id": cid,
                "author_id": uid,
                "author_username": users[uid]["username"],
                "post_id": pid,
                "post_title": ptitle,
                "subreddit": subreddit,
                "parent_id": parent_id,
                "is_reply": is_reply,
                "text": text,
                "urls": _extract_urls(text),
                "created_at": created_at,
                "score": score,
                "permalink": f"/r/{subreddit}/comments/{pid}/_/{cid}/",
            }
        )

    comments.sort(key=lambda c: c.get("created_at") or "", reverse=True)
    return {
        "platform": "reddit",
        "target_kind": target_kind,
        "target_value": subreddit if target_kind == "subreddit" else base_post_id,
        "subreddit": subreddit,
        "source": "sample_fallback",
        "fetched_at": now.isoformat(),
        "posts_scanned": [
            {
                "post_id": base_post_id if i == 0 else f"{base_post_id[:5]}{i}",
                "title": title,
                "subreddit": subreddit,
            }
            for i, title in enumerate(post_titles)
        ],
        "comments": comments,
        "users": users,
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


ARCTIC_SHIFT_BASE_URL = "https://arctic-shift.photon-reddit.com"
ARCTIC_SHIFT_MAX_PROBE_COMMENTS = 500


class ArcticShiftError(RuntimeError):
    """Raised when the Arctic Shift public Reddit archive API fails or returns an error."""


def normalize_arctic_shift_comment(
    raw: Mapping[str, Any],
    fallback_subreddit: str = "",
    post_titles: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """Normalize an Arctic Shift comment JSON object into the botdetec Reddit comment schema."""
    body = str(raw.get("body") or "").strip()
    if not body or body in _REMOVED_BODIES:
        return None
    author = str(raw.get("author") or "").strip()
    if not author or author in _IGNORED_AUTHORS:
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
        "urls": _extract_urls(body),
        "created_at": _utc_iso(raw.get("created_utc")),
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
    created_at = _utc_iso(min(earliest_candidates)) if earliest_candidates else None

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
        "is_default_avatar": _is_default_reddit_avatar(profile_img) if profile_img else False,
        "description": "",
        "in_user_archive": bool(archive_entry),
    }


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

    def _get_json(self, path: str, params: Mapping[str, Any], retries: int = 4) -> dict[str, Any]:
        """GET with exponential backoff for transient overload errors (422/429/5xx/'Timeout')."""
        for attempt in range(retries + 1):
            try:
                return self._get_json_once(path, params)
            except ArcticShiftError as exc:
                msg = str(exc)
                transient = any(
                    marker in msg
                    for marker in ("HTTP 429", "Fehler 422", "Fehler 5", "Timeout", "nicht erreichbar")
                )
                if not transient or attempt >= retries:
                    raise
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

    def _fetch_posts_by_ids(self, post_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        unique = list(dict.fromkeys(pid.removeprefix("t3_") for pid in post_ids if pid))
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(unique), 100):
            batch = unique[i : i + 100]
            try:
                resp = self._get_json("/api/posts/ids", {"ids": ",".join(batch)})
            except ArcticShiftError:
                continue
            for item in resp.get("data") or []:
                if isinstance(item, Mapping) and item.get("id"):
                    out[str(item["id"])] = dict(item)
        return out

    def _fetch_users_by_ids(self, author_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        # Only valid base36 Reddit account IDs (exclude raw usernames that had no author_fullname)
        unique = list(
            dict.fromkeys(
                aid.removeprefix("t2_")
                for aid in author_ids
                if aid and _BASE36_USER_ID_RE.match(aid.removeprefix("t2_"))
            )
        )
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(unique), 200):
            batch = unique[i : i + 200]
            try:
                resp = self._get_json("/api/users/ids", {"ids": ",".join(batch)})
            except ArcticShiftError:
                continue
            for item in resp.get("data") or []:
                if isinstance(item, Mapping) and item.get("id"):
                    out[str(item["id"])] = dict(item)
        return out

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
            if want_unseen:
                if unseen_count >= want_unseen:
                    break
                remaining = max(50, want_unseen - unseen_count)
            else:
                if len(collected) >= max_comments:
                    break
                remaining = max_comments - len(collected)

            params = dict(base_params)
            params["limit"] = min(100, max(10, remaining))
            params["sort"] = "desc"
            if before_ts is not None:
                params["before"] = before_ts

            resp = self._get_json("/api/comments/search", params)
            rows = resp.get("data") or []
            if not rows:
                break

            oldest_ts: int | None = None
            added_this_page = 0
            for r in rows:
                if not isinstance(r, Mapping):
                    continue
                cid = str(r.get("id") or "")
                ts_val = r.get("created_utc")
                if ts_val is not None:
                    try:
                        ts_int = int(float(ts_val))
                        oldest_ts = ts_int if oldest_ts is None else min(oldest_ts, ts_int)
                    except (TypeError, ValueError):
                        pass
                if cid and cid not in seen_ids:
                    seen_ids.add(cid)
                    if want_unseen and cid in known:
                        continue
                    collected.append(dict(r))
                    added_this_page += 1
                    if cid not in known:
                        unseen_count += 1
                    if want_unseen:
                        if unseen_count >= want_unseen:
                            break
                    elif len(collected) >= max_comments:
                        break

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
        # Fill in any missing post titles via one batch /api/posts/ids call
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
                {
                    "username": norm["author_username"],
                    "profile_img": None,
                    "is_mod": False,
                },
            )
            if not cue["profile_img"] and raw.get("profile_img"):
                cue["profile_img"] = str(raw["profile_img"])
            if raw.get("distinguished") == "moderator":
                cue["is_mod"] = True

            if len(comments) >= max_comments:
                break

        archive_users = self._fetch_users_by_ids(list(author_cues.keys()))
        users: dict[str, dict[str, Any]] = {}
        for aid, cue in author_cues.items():
            users[aid] = normalize_arctic_shift_user(
                author_id=aid,
                username=cue["username"],
                archive_entry=archive_users.get(aid),
                profile_img=cue["profile_img"],
                is_mod=cue["is_mod"],
            )

        # Build posts_scanned summary from unique posts appearing in collected comments
        seen_posts: dict[str, dict[str, Any]] = {}
        for c in comments:
            pid = c.get("post_id") or ""
            if pid and pid not in seen_posts:
                pm = merged_posts.get(pid) or {}
                perm = str(pm.get("permalink") or "")
                seen_posts[pid] = {
                    "post_id": pid,
                    "title": str(pm.get("title") or c.get("post_title") or pid),
                    "subreddit": str(pm.get("subreddit") or c.get("subreddit") or subreddit),
                    "url": (
                        f"https://www.reddit.com{perm}"
                        if perm.startswith("/")
                        else f"https://www.reddit.com/comments/{pid}"
                    ),
                }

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

        # 1. Discover currently active threads from the latest subreddit comments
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

        # Rank threads by (unseen comment count, total active comment count)
        thread_counts: Counter[str] = Counter()
        thread_unseen: Counter[str] = Counter()
        for r in recent_rows:
            body = str(r.get("body") or "").strip()
            author = str(r.get("author") or "").strip()
            lid = str(r.get("link_id") or "").removeprefix("t3_")
            cid = str(r.get("id") or "")
            if lid and body and body not in _REMOVED_BODIES and author and author not in _IGNORED_AUTHORS:
                thread_counts[lid] += 1
                if cid and cid not in known:
                    thread_unseen[lid] += 1

        ranked_post_ids = sorted(
            thread_counts.keys(),
            key=lambda pid: (thread_unseen[pid], thread_counts[pid]),
            reverse=True,
        )
        max_threads_to_scan = (
            max(max_posts * 4, 12) if target_new else max(1, max_posts)
        )
        candidate_post_ids = ranked_post_ids[:max_threads_to_scan]
        combined_rows: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        scanned_post_ids: list[str] = []
        unseen_collected = 0

        if candidate_post_ids:
            base_post_count = max(1, min(max_posts, len(candidate_post_ids)))
            per_post_cap = max(15, (max_comments + base_post_count - 1) // base_post_count + 10)
            for idx, pid in enumerate(candidate_post_ids):
                in_overflow = idx >= max_posts
                if in_overflow:
                    if not target_new or unseen_collected >= target_new:
                        break
                elif len(combined_rows) >= max_comments and (not target_new or unseen_collected >= target_new):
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
                for r in thread_rows:
                    cid = str(r.get("id") or "")
                    if cid and cid not in seen_cids:
                        seen_cids.add(cid)
                        combined_rows.append(r)
                        if cid not in known:
                            unseen_collected += 1

        # Top up with remaining recent subreddit comments (preferring unseen)
        if len(combined_rows) < max_comments or (target_new and unseen_collected < target_new):
            ordered_recent = (
                sorted(recent_rows, key=lambda r: str(r.get("id") or "") in known)
                if known
                else recent_rows
            )
            for r in ordered_recent:
                cid = str(r.get("id") or "")
                if cid and cid not in seen_cids:
                    seen_cids.add(cid)
                    combined_rows.append(r)
                    if cid not in known:
                        unseen_collected += 1
                    if len(combined_rows) >= max_comments + 15 and (
                        not target_new or unseen_collected >= target_new
                    ):
                        break

        # Place unseen comments first so `_assemble_payload`'s max_comments cap keeps new posts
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

        raw_comments = self._fetch_paginated_comments(
            {"link_id": clean_pid},
            max_comments=max_comments + 15,
        )
        return self._assemble_payload(
            target_kind="post",
            target_value=clean_pid,
            subreddit=sub_name,
            raw_comments=raw_comments,
            post_meta_by_id=post_meta,
            max_comments=max_comments,
        )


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
