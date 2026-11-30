"""Behavioral feature extraction for YouTube and X accounts and posts."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import urlparse

_URL_EXTRACT_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_TRAILING_DIGITS_RE = re.compile(r"\d{4,}$")
_BOT_HANDLE_PREFIX_RE = re.compile(
    r"^(user|crypto|airdrop|wallet|trader|mint|alpha|bot|promo|claim|token|nft)[_-]?\d{3,}$",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[^\s\W_]+", re.UNICODE)

_SUSPICIOUS_TLDS = {
    ".xyz",
    ".top",
    ".click",
    ".buzz",
    ".vip",
    ".icu",
    ".tk",
    ".ml",
    ".ga",
    ".cf",
    ".work",
    ".loan",
}
_URL_SHORTENERS = {
    "bit.ly",
    "tinyurl.com",
    "rb.gy",
    "cutt.ly",
    "is.gd",
    "ow.ly",
    "shorturl.at",
    "t.ly",
    "tiny.cc",
}
_SUSPICIOUS_URL_KEYWORDS = (
    "airdrop",
    "claim",
    "usdt",
    "wallet",
    "mint",
    "bonus",
    "vault",
    "giveaway",
    "payout",
    "whitelist",
    "free-",
    "drop",
)
_SCAM_CTA_PATTERNS = [
    re.compile(r"\b(instant\s+airdrop|claim\s+\d+\s*(usdt|btc|eth|sol)|connect\s+wallet)\b", re.IGNORECASE),
    re.compile(r"\b(instant\s+payout|whitelist\s+open|verify\s+eligibility.*reward|dm\s+for\s+signals)\b", re.IGNORECASE),
    re.compile(r"\b(whatsapp|telegram)\b.{0,25}(\+?\d{7,}|t\.me/|@\w+)", re.IGNORECASE),
]
# Match invisible zero-width obfuscation characters inserted inside/adjacent to word characters
# (explicitly excludes U+200D ZWJ used in compound emojis like 🤷‍♀️ or 👨‍👩‍👧).
_ZERO_WIDTH_OBFUSCATION_RE = re.compile(r"(?<=\w)[\u200b\u200c\ufeff\u2060]+(?=\w)", re.UNICODE)


def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    if not value:
        return None
    try:
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _script_family(ch: str) -> Optional[str]:
    """Return coarse Unicode script family for alphabetic characters."""
    if not ch.isalpha():
        return None
    name = unicodedata.name(ch, "")
    if "LATIN" in name:
        return "LATIN"
    if "CYRILLIC" in name:
        return "CYRILLIC"
    if "GREEK" in name:
        return "GREEK"
    return None


def detect_unicode_obfuscation(text: str) -> dict[str, Any]:
    """Detect zero-width obfuscation inside words, mathematical fancy-font spam, and intra-word homoglyphs.

    Legitimate single-script non-Latin text (such as pure Cyrillic) and compound emojis
    containing U+200D ZWJ (such as 🤷‍♀️) are NOT flagged.
    """
    if not text:
        return {
            "has_unicode_obfuscation": False,
            "zero_width_count": 0,
            "math_symbol_count": 0,
            "mixed_script_words": [],
        }

    zero_width_count = len(_ZERO_WIDTH_OBFUSCATION_RE.findall(text))
    math_symbol_count = sum(1 for ch in text if 0x1D400 <= ord(ch) <= 0x1D7FF)

    mixed_script_words: list[str] = []
    for match in _WORD_RE.finditer(text):
        word = match.group(0)
        scripts = {_script_family(ch) for ch in word}
        scripts.discard(None)
        if len(scripts) >= 2:
            mixed_script_words.append(word)

    has_obfuscation = bool(
        zero_width_count > 0 or math_symbol_count >= 3 or mixed_script_words
    )
    return {
        "has_unicode_obfuscation": has_obfuscation,
        "zero_width_count": zero_width_count,
        "math_symbol_count": math_symbol_count,
        "mixed_script_words": mixed_script_words[:5],
    }


def analyze_handle_pattern(handle: Optional[str]) -> dict[str, Any]:
    """Evaluate numeric and bot-like handle naming patterns (e.g. @wallet_41827365)."""
    clean = re.sub(r"^(?:@|u/)", "", (handle or "").strip(), flags=re.IGNORECASE)
    if not clean:
        return {
            "has_numeric_handle": False,
            "trailing_digit_run": 0,
            "digit_ratio": 0.0,
            "matches_bot_prefix": False,
        }

    alnum = [ch for ch in clean if ch.isalnum()]
    digits = [ch for ch in alnum if ch.isdigit()]
    digit_ratio = len(digits) / len(alnum) if alnum else 0.0

    trailing_match = _TRAILING_DIGITS_RE.search(clean)
    trailing_digit_run = len(trailing_match.group(0)) if trailing_match else 0
    matches_bot_prefix = bool(_BOT_HANDLE_PREFIX_RE.match(clean))

    # Avoid false positives on single-digit usernames like @BeispielNutzer_2
    has_numeric_handle = bool(
        matches_bot_prefix
        or trailing_digit_run >= 5
        or (trailing_digit_run >= 4 and digit_ratio >= 0.30)
        or (len(digits) >= 6 and digit_ratio >= 0.45)
    )
    return {
        "has_numeric_handle": has_numeric_handle,
        "trailing_digit_run": trailing_digit_run,
        "digit_ratio": round(digit_ratio, 4),
        "matches_bot_prefix": matches_bot_prefix,
    }


def analyze_urls_and_cta(text: str, urls: Sequence[str]) -> dict[str, Any]:
    """Detect suspicious crypto/phishing/shortlink URLs and scam call-to-action phrases."""
    combined_urls = list(dict.fromkeys(list(urls) + _URL_EXTRACT_RE.findall(text or "")))
    suspicious_urls: list[str] = []
    url_reasons: list[str] = []

    for raw_url in combined_urls:
        parsed = urlparse(raw_url)
        host = (parsed.hostname or "").lower()
        full_lower = raw_url.lower()

        is_shortener = host in _URL_SHORTENERS
        has_risky_tld = any(host.endswith(tld) for tld in _SUSPICIOUS_TLDS)
        matched_kw = [kw for kw in _SUSPICIOUS_URL_KEYWORDS if kw in full_lower]

        if is_shortener or has_risky_tld or len(matched_kw) >= 2:
            suspicious_urls.append(raw_url)
            if is_shortener:
                url_reasons.append(f"shortlink:{host}")
            if has_risky_tld:
                url_reasons.append(f"risky_tld:{host}")
            if matched_kw:
                url_reasons.append(f"url_keywords:{','.join(matched_kw[:3])}")

    scam_cta_matches = [
        pat.pattern for pat in _SCAM_CTA_PATTERNS if pat.search(text or "")
    ]

    return {
        "url_count": len(combined_urls),
        "suspicious_urls": suspicious_urls,
        "has_suspicious_url": bool(suspicious_urls),
        "has_scam_cta": bool(scam_cta_matches),
        "url_reasons": list(dict.fromkeys(url_reasons)),
    }


class BehaviorFeatureExtractor:
    """Extracts account-level and post-level behavioral signals across YouTube and X."""

    def __init__(self, burst_window_seconds: float = 60.0) -> None:
        self.burst_window_seconds = burst_window_seconds

    def extract_temporal_features(
        self,
        timestamps: Sequence[str],
    ) -> dict[str, Any]:
        """Compute inter-arrival timing stats for a sequence of ISO-8601 timestamps."""
        parsed = sorted(dt for dt in (parse_iso_datetime(ts) for ts in timestamps) if dt)
        if len(parsed) < 2:
            return {
                "event_count": len(parsed),
                "min_gap_seconds": None,
                "median_gap_seconds": None,
                "span_seconds": 0.0,
            }

        gaps = [
            (parsed[i] - parsed[i - 1]).total_seconds() for i in range(1, len(parsed))
        ]
        gaps_sorted = sorted(gaps)
        mid = len(gaps_sorted) // 2
        median_gap = (
            gaps_sorted[mid]
            if len(gaps_sorted) % 2 == 1
            else (gaps_sorted[mid - 1] + gaps_sorted[mid]) / 2.0
        )
        return {
            "event_count": len(parsed),
            "min_gap_seconds": round(min(gaps), 2),
            "median_gap_seconds": round(median_gap, 2),
            "span_seconds": round((parsed[-1] - parsed[0]).total_seconds(), 2),
        }

    def extract_account_features(
        self,
        account_metadata: Mapping[str, Any],
        reference_time: Optional[datetime] = None,
    ) -> dict[str, Any]:
        """Compute account-age, handle, follower-ratio, and platform-specific profile features."""
        ref = reference_time or datetime.now(timezone.utc)
        platform = str(account_metadata.get("platform") or "unknown")
        created_dt = parse_iso_datetime(account_metadata.get("account_created_at"))
        age_days: Optional[float] = None
        if created_dt is not None:
            age_days = max(0.0, (ref - created_dt).total_seconds() / 86400.0)

        handle_info = analyze_handle_pattern(account_metadata.get("handle"))
        followers = account_metadata.get("followers_count")
        following = account_metadata.get("following_count")
        media_count = account_metadata.get("media_count")
        hidden_subs = bool(account_metadata.get("hidden_subscribers", False))
        default_avatar = bool(account_metadata.get("is_default_avatar", False))

        follower_following_ratio: Optional[float] = None
        suspicious_follow_ratio = False
        if platform == "x" and followers is not None and following is not None:
            follower_following_ratio = round(followers / max(1, following), 5)
            suspicious_follow_ratio = bool(
                following >= 200 and follower_following_ratio < 0.05
            )

        zero_videos = platform == "youtube" and media_count == 0
        yt_young_zero_video_hidden = bool(
            platform == "youtube"
            and zero_videos
            and age_days is not None
            and age_days < 60.0
            and (hidden_subs or (followers is not None and followers <= 5))
        )

        # Reddit-specific profile & karma features
        profile_meta = account_metadata.get("profile_metadata") or {}
        raw_handle = re.sub(r"^u/", "", str(account_metadata.get("handle") or "").strip(), flags=re.IGNORECASE)
        reddit_auto_handle = bool(
            platform == "reddit"
            and re.match(r"^[A-Za-z]{3,}[-_][A-Za-z]{3,}[-_]?\d{2,5}$", raw_handle)
        )
        link_karma = profile_meta.get("link_karma")
        comment_karma = profile_meta.get("comment_karma")
        total_karma = (
            int(link_karma or 0) + int(comment_karma or 0)
            if (link_karma is not None or comment_karma is not None)
            else None
        )
        reddit_low_karma_new = bool(
            platform == "reddit"
            and age_days is not None
            and age_days < 30.0
            and total_karma is not None
            and total_karma <= 10
        )
        reddit_sleeper = bool(
            platform == "reddit"
            and age_days is not None
            and age_days >= 180.0
            and total_karma is not None
            and total_karma <= 25
        )
        reddit_established_human = bool(
            platform == "reddit"
            and (
                bool(profile_meta.get("is_mod"))
                or (
                    comment_karma is not None
                    and int(comment_karma) >= 500
                    and age_days is not None
                    and age_days >= 180.0
                )
            )
        )

        return {
            "account_age_days": round(age_days, 2) if age_days is not None else None,
            "is_very_young_account": bool(age_days is not None and age_days < 14.0),
            "is_young_account": bool(age_days is not None and age_days < 30.0),
            **handle_info,
            "follower_following_ratio": follower_following_ratio,
            "suspicious_follow_ratio": suspicious_follow_ratio,
            "is_default_avatar": default_avatar,
            "zero_videos": zero_videos,
            "hidden_subscribers": hidden_subs,
            "yt_young_zero_video_hidden": yt_young_zero_video_hidden,
            "reddit_auto_handle": reddit_auto_handle,
            "reddit_total_karma": total_karma,
            "reddit_low_karma_new": reddit_low_karma_new,
            "reddit_sleeper": reddit_sleeper,
            "reddit_established_human": reddit_established_human,
        }

    def analyze_dataset(
        self,
        accounts: Mapping[str, Mapping[str, Any]],
        posts: Sequence[Mapping[str, Any]],
        nlp_by_post: Mapping[str, Mapping[str, Any]],
        reference_time: Optional[datetime] = None,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        """Compute behavioral features for all accounts and posts, including burst detection.

        Returns:
            Tuple of ``(account_behavior_map, post_behavior_map)``.
        """
        ref = reference_time or datetime.now(timezone.utc)

        account_features: dict[str, dict[str, Any]] = {
            aid: self.extract_account_features(acc, reference_time=ref)
            for aid, acc in accounts.items()
        }

        # 1. Per-post URL, scam-CTA, and Unicode obfuscation checks
        post_features: dict[str, dict[str, Any]] = {}
        for post in posts:
            pid = str(post["post_id"])
            text = str(post.get("text") or "")
            urls = list(post.get("urls") or [])
            url_info = analyze_urls_and_cta(text, urls)
            unicode_info = detect_unicode_obfuscation(text)

            post_features[pid] = {
                **url_info,
                **unicode_info,
                "in_sync_burst": False,
                "burst_peer_count": 0,
                "burst_window_seconds": None,
                "in_scam_reply_chain": False,
            }

        # 2. Temporal synchronicity (burst detection) per (platform, target_context)
        grouped_posts: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
        for post in posts:
            grouped_posts[(str(post["platform"]), str(post["target_context"]))].append(post)

        for (platform, _target), group in grouped_posts.items():
            timed = []
            for p in group:
                dt = parse_iso_datetime(p.get("published_at"))
                if dt is not None:
                    timed.append((dt, p))
            timed.sort(key=lambda item: item[0])

            for i, (dt_i, post_i) in enumerate(timed):
                pid_i = str(post_i["post_id"])
                aid_i = str(post_i["account_id"])
                tags_i = {str(t).lower() for t in (post_i.get("hashtags") or [])}
                cluster_i = (nlp_by_post.get(pid_i) or {}).get("cluster_id")
                susp_i = post_features[pid_i]["has_suspicious_url"] or post_features[pid_i]["has_scam_cta"]

                coordinated_peers: set[str] = set()
                max_span = 0.0

                for j, (dt_j, post_j) in enumerate(timed):
                    if i == j:
                        continue
                    gap = abs((dt_j - dt_i).total_seconds())
                    if gap > self.burst_window_seconds:
                        continue
                    aid_j = str(post_j["account_id"])
                    if aid_j == aid_i:
                        continue

                    pid_j = str(post_j["post_id"])
                    tags_j = {str(t).lower() for t in (post_j.get("hashtags") or [])}
                    cluster_j = (nlp_by_post.get(pid_j) or {}).get("cluster_id")
                    susp_j = post_features[pid_j]["has_suspicious_url"] or post_features[pid_j]["has_scam_cta"]

                    shares_cluster = bool(cluster_i and cluster_i == cluster_j)
                    shares_many_tags = len(tags_i & tags_j) >= 2
                    both_suspicious = bool(susp_i and susp_j)
                    same_thread = bool(
                        platform in ("youtube", "reddit")
                        and post_i.get("parent_post_id")
                        and post_i.get("parent_post_id") == post_j.get("parent_post_id")
                    )

                    if shares_cluster or shares_many_tags or both_suspicious or same_thread:
                        coordinated_peers.add(aid_j)
                        max_span = max(max_span, gap)

                if len(coordinated_peers) >= 2:
                    post_features[pid_i]["in_sync_burst"] = True
                    post_features[pid_i]["burst_peer_count"] = len(coordinated_peers)
                    post_features[pid_i]["burst_window_seconds"] = round(max_span, 2)

            # 3. YouTube & Reddit scam reply-chain check (replies with suspicious URLs/scam CTAs or obfuscation)
            if platform in ("youtube", "reddit"):
                threads: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
                for p in group:
                    parent = p.get("parent_post_id")
                    if p.get("is_reply") and parent:
                        threads[str(parent)].append(p)
                for _parent_id, replies in threads.items():
                    suspicious_replies = [
                        r
                        for r in replies
                        if post_features[str(r["post_id"])]["has_suspicious_url"]
                        or post_features[str(r["post_id"])]["has_scam_cta"]
                        or post_features[str(r["post_id"])]["has_unicode_obfuscation"]
                    ]
                    if suspicious_replies:
                        for r in suspicious_replies:
                            post_features[str(r["post_id"])]["in_scam_reply_chain"] = True

        # Aggregate post-level behavioral flags back to each account
        posts_by_account: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for p in posts:
            posts_by_account[str(p["account_id"])].append(p)

        for aid, acc_feat in account_features.items():
            acc_posts = posts_by_account.get(aid, [])
            acc_post_feats = [post_features[str(p["post_id"])] for p in acc_posts]
            acc_timestamps = [
                str(p["published_at"]) for p in acc_posts if p.get("published_at")
            ]

            acc_feat["post_count_in_dataset"] = len(acc_posts)
            acc_feat["temporal_stats"] = self.extract_temporal_features(acc_timestamps)
            acc_feat["has_suspicious_url"] = any(f["has_suspicious_url"] for f in acc_post_feats)
            acc_feat["has_scam_cta"] = any(f["has_scam_cta"] for f in acc_post_feats)
            acc_feat["has_unicode_obfuscation"] = any(
                f["has_unicode_obfuscation"] for f in acc_post_feats
            )
            acc_feat["in_sync_burst"] = any(f["in_sync_burst"] for f in acc_post_feats)
            acc_feat["max_burst_peer_count"] = max(
                (f["burst_peer_count"] for f in acc_post_feats), default=0
            )
            acc_feat["in_scam_reply_chain"] = any(
                f["in_scam_reply_chain"] for f in acc_post_feats
            )
            acc_feat["avg_like_count"] = round(
                sum(int(p.get("like_count") or 0) for p in acc_posts) / max(1, len(acc_posts)),
                2,
            )

        return account_features, post_features
