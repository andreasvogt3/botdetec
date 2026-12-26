"""Behavioral, temporal-entropy, and cross-target co-activity feature extraction."""

from __future__ import annotations

import itertools
import math
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from core.constants import SUSPICIOUS_TLDS as _SUSPICIOUS_TLDS
from core.constants import URL_SHORTENERS as _URL_SHORTENERS
from core.text import parse_iso_datetime

from .coordination_signals import detect_cross_target_duplicates, flag_rapid_upload_swarms

_URL_EXTRACT_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_TRAILING_DIGITS_RE = re.compile(r"\d{4,}$")
_HANDLE_PREFIX_STRIP_RE = re.compile(r"^(?:@|u/)", re.IGNORECASE)
_REDDIT_PREFIX_RE = re.compile(r"^u/", re.IGNORECASE)
_REDDIT_AUTO_HANDLE_RE = re.compile(r"^[A-Za-z]{3,}[-_][A-Za-z]{3,}[-_]?\d{2,5}$")
_BOT_HANDLE_PREFIX_RE = re.compile(
    r"^(user|crypto|airdrop|wallet|trader|mint|alpha|bot|promo|claim|token|nft)[_-]?\d{3,}$",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[^\s\W_]+", re.UNICODE)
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

# Behavioral & temporal thresholds
REGULAR_CADENCE_MIN_EVENTS = 4
REGULAR_CADENCE_MAX_CV = 0.18
REGULAR_CADENCE_MIN_MEDIAN_GAP_SEC = 10.0
REGULAR_CADENCE_MAX_MEDIAN_GAP_SEC = 86400.0
NO_SLEEP_MIN_EVENTS = 12
NO_SLEEP_MIN_SPAN_SECONDS = 18.0 * 3600.0
NO_SLEEP_MIN_ACTIVE_HOURS = 20
NO_SLEEP_MAX_GAP_HOURS = 2

VERY_YOUNG_ACCOUNT_DAYS = 14.0
YOUNG_ACCOUNT_DAYS = 30.0
YT_BURNER_MAX_AGE_DAYS = 60.0
YT_BURNER_MAX_SUBSCRIBERS = 5
X_FOLLOW_RATIO_MIN_FOLLOWING = 200
X_FOLLOW_RATIO_MAX = 0.05
REDDIT_LOW_KARMA_MAX = 10
REDDIT_SLEEPER_MIN_AGE_DAYS = 180.0
REDDIT_SLEEPER_MAX_KARMA = 25
REDDIT_ESTABLISHED_MIN_COMMENT_KARMA = 500
REDDIT_ESTABLISHED_MIN_AGE_DAYS = 180.0

MAX_COACTIVITY_ACCOUNTS_PER_TARGET = 400
TIGHT_SYNC_WINDOW_SECONDS = 120.0
MIN_BURST_PEERS = 2


def _script_family(ch: str) -> str | None:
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


def analyze_handle_pattern(handle: str | None) -> dict[str, Any]:
    """Evaluate numeric and bot-like handle naming patterns (e.g. @wallet_41827365)."""
    clean = _HANDLE_PREFIX_STRIP_RE.sub("", (handle or "").strip())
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


def _compute_max_circular_sleep_gap(hour_counts: Counter[int]) -> int:
    """Return the longest contiguous inactive UTC hour gap across a circular 24h clock."""
    inactive_mask = [h not in hour_counts for h in range(24)]
    if all(not inactive for inactive in inactive_mask):
        return 0
    best_run = 0
    cur_run = 0
    for is_inactive in inactive_mask + inactive_mask:
        if is_inactive:
            cur_run += 1
            best_run = max(best_run, cur_run)
        else:
            cur_run = 0
    return min(24, best_run)


def _parse_utc_timestamps(timestamps: Sequence[Any]) -> list[datetime]:
    """Parse and sort timestamps as timezone-aware UTC datetimes."""
    parsed: list[datetime] = []
    for ts in timestamps:
        dt = ts if isinstance(ts, datetime) else parse_iso_datetime(str(ts) if ts else None)
        if dt is None:
            continue
        parsed.append(dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
    parsed.sort()
    return parsed


def _compute_hourly_entropy(hour_counts: Counter[int], total_events: int) -> float | None:
    """Return normalized 24-hour Shannon entropy in [0, 1] when enough events exist."""
    if total_events < REGULAR_CADENCE_MIN_EVENTS:
        return None
    probs = [cnt / total_events for cnt in hour_counts.values()]
    raw_h = -sum(p * math.log2(p) for p in probs if p > 0)
    return round(raw_h / math.log2(24), 4)


def _compute_inter_arrival_stats(
    parsed: Sequence[datetime],
) -> tuple[float, float, float, float | None]:
    """Return ``(min_gap, median_gap, span_seconds, inter_arrival_cv)`` for >= 2 sorted timestamps."""
    gaps = [(parsed[i] - parsed[i - 1]).total_seconds() for i in range(1, len(parsed))]
    gaps_sorted = sorted(gaps)
    mid = len(gaps_sorted) // 2
    median_gap = (
        gaps_sorted[mid]
        if len(gaps_sorted) % 2 == 1
        else (gaps_sorted[mid - 1] + gaps_sorted[mid]) / 2.0
    )
    span_seconds = (parsed[-1] - parsed[0]).total_seconds()

    pos_gaps = [g for g in gaps if g > 0]
    inter_arrival_cv: float | None = None
    if len(pos_gaps) >= 3:
        mean_g = sum(pos_gaps) / len(pos_gaps)
        if mean_g > 0:
            var_g = sum((g - mean_g) ** 2 for g in pos_gaps) / len(pos_gaps)
            inter_arrival_cv = round(math.sqrt(var_g) / mean_g, 4)
    return min(gaps), median_gap, span_seconds, inter_arrival_cv


class BehaviorFeatureExtractor:
    """Extracts account-level and post-level behavioral signals across YouTube, X, and Reddit."""

    def __init__(self, burst_window_seconds: float = 60.0) -> None:
        self.burst_window_seconds = burst_window_seconds

    def extract_temporal_features(
        self,
        timestamps: Sequence[Any],
    ) -> dict[str, Any]:
        """Compute inter-arrival cadence (CV), hourly Shannon entropy, and circular 24h sleep gap."""
        parsed = _parse_utc_timestamps(timestamps)
        n = len(parsed)
        base: dict[str, Any] = {
            "event_count": n,
            "min_gap_seconds": None,
            "median_gap_seconds": None,
            "span_seconds": 0.0,
            "inter_arrival_cv": None,
            "regular_posting_cadence": False,
            "active_hours_count": 0,
            "hourly_entropy": None,
            "max_sleep_gap_hours": None,
            "no_sleep_window_24h": False,
        }
        if n == 0:
            return base

        hour_counts = Counter(dt.hour for dt in parsed)
        active_hours_count = len(hour_counts)
        max_sleep_gap = _compute_max_circular_sleep_gap(hour_counts)
        hourly_entropy = _compute_hourly_entropy(hour_counts, n)
        base.update(
            active_hours_count=active_hours_count,
            hourly_entropy=hourly_entropy,
            max_sleep_gap_hours=max_sleep_gap,
        )
        if n < 2:
            return base

        min_gap, median_gap, span_seconds, inter_arrival_cv = _compute_inter_arrival_stats(parsed)
        regular_cadence = bool(
            n >= REGULAR_CADENCE_MIN_EVENTS
            and inter_arrival_cv is not None
            and inter_arrival_cv <= REGULAR_CADENCE_MAX_CV
            and REGULAR_CADENCE_MIN_MEDIAN_GAP_SEC <= median_gap <= REGULAR_CADENCE_MAX_MEDIAN_GAP_SEC
        )
        no_sleep_24h = bool(
            n >= NO_SLEEP_MIN_EVENTS
            and span_seconds >= NO_SLEEP_MIN_SPAN_SECONDS
            and active_hours_count >= NO_SLEEP_MIN_ACTIVE_HOURS
            and max_sleep_gap <= NO_SLEEP_MAX_GAP_HOURS
        )
        base.update(
            min_gap_seconds=round(min_gap, 2),
            median_gap_seconds=round(median_gap, 2),
            span_seconds=round(span_seconds, 2),
            inter_arrival_cv=inter_arrival_cv,
            regular_posting_cadence=regular_cadence,
            no_sleep_window_24h=no_sleep_24h,
        )
        return base

    def extract_account_features(
        self,
        account_metadata: Mapping[str, Any],
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        """Compute account-age, handle, follower-ratio, and platform-specific profile features."""
        ref = reference_time or datetime.now(timezone.utc)
        platform = str(account_metadata.get("platform") or "unknown")
        created_dt = parse_iso_datetime(account_metadata.get("account_created_at"))
        age_days: float | None = (
            max(0.0, (ref - created_dt).total_seconds() / 86400.0) if created_dt is not None else None
        )

        handle_info = analyze_handle_pattern(account_metadata.get("handle"))
        followers = account_metadata.get("followers_count")
        following = account_metadata.get("following_count")
        media_count = account_metadata.get("media_count")
        hidden_subs = bool(account_metadata.get("hidden_subscribers", False))
        default_avatar = bool(account_metadata.get("is_default_avatar", False))

        follower_following_ratio: float | None = None
        suspicious_follow_ratio = False
        if platform == "x" and followers is not None and following is not None:
            follower_following_ratio = round(followers / max(1, following), 5)
            suspicious_follow_ratio = bool(
                following >= X_FOLLOW_RATIO_MIN_FOLLOWING
                and follower_following_ratio < X_FOLLOW_RATIO_MAX
            )

        zero_videos = platform == "youtube" and media_count == 0
        yt_young_zero_video_hidden = bool(
            platform == "youtube"
            and zero_videos
            and age_days is not None
            and age_days < YT_BURNER_MAX_AGE_DAYS
            and (hidden_subs or (followers is not None and followers <= YT_BURNER_MAX_SUBSCRIBERS))
        )

        reddit_features = self._extract_reddit_profile_features(platform, account_metadata, age_days)

        return {
            "account_age_days": round(age_days, 2) if age_days is not None else None,
            "is_very_young_account": bool(age_days is not None and age_days < VERY_YOUNG_ACCOUNT_DAYS),
            "is_young_account": bool(age_days is not None and age_days < YOUNG_ACCOUNT_DAYS),
            **handle_info,
            "follower_following_ratio": follower_following_ratio,
            "suspicious_follow_ratio": suspicious_follow_ratio,
            "is_default_avatar": default_avatar,
            "zero_videos": zero_videos,
            "hidden_subscribers": hidden_subs,
            "yt_young_zero_video_hidden": yt_young_zero_video_hidden,
            **reddit_features,
        }

    @staticmethod
    def _extract_reddit_profile_features(
        platform: str,
        account_metadata: Mapping[str, Any],
        age_days: float | None,
    ) -> dict[str, Any]:
        """Compute Reddit-specific auto-handle, karma, sleeper, and established-human flags."""
        profile_meta = account_metadata.get("profile_metadata") or {}
        raw_handle = _REDDIT_PREFIX_RE.sub("", str(account_metadata.get("handle") or "").strip())
        reddit_auto_handle = bool(platform == "reddit" and _REDDIT_AUTO_HANDLE_RE.match(raw_handle))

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
            and age_days < YOUNG_ACCOUNT_DAYS
            and total_karma is not None
            and total_karma <= REDDIT_LOW_KARMA_MAX
        )
        reddit_sleeper = bool(
            platform == "reddit"
            and age_days is not None
            and age_days >= REDDIT_SLEEPER_MIN_AGE_DAYS
            and total_karma is not None
            and total_karma <= REDDIT_SLEEPER_MAX_KARMA
        )
        reddit_established_human = bool(
            platform == "reddit"
            and (
                bool(profile_meta.get("is_mod"))
                or (
                    comment_karma is not None
                    and int(comment_karma) >= REDDIT_ESTABLISHED_MIN_COMMENT_KARMA
                    and age_days is not None
                    and age_days >= REDDIT_ESTABLISHED_MIN_AGE_DAYS
                )
            )
        )
        return {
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
        reference_time: datetime | None = None,
        historical_activity: Sequence[Mapping[str, Any]] | None = None,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        """Compute behavioral, temporal-entropy, and cross-target co-activity features.

        Args:
            historical_activity: Optional lightweight longitudinal post rows from Neon
                (``account_id``, ``platform``, ``target_context``, ``published_at``,
                ``source_channel_id``) used to detect 24/7 sleep-gap anomalies and
                cross-target co-activity across previous scans.

        Returns:
            Tuple of ``(account_behavior_map, post_behavior_map)``.
        """
        ref = reference_time or datetime.now(timezone.utc)
        account_features: dict[str, dict[str, Any]] = {
            aid: self.extract_account_features(acc, reference_time=ref)
            for aid, acc in accounts.items()
        }
        post_features = self._extract_base_post_features(posts)

        grouped_posts: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
        for post in posts:
            grouped_posts[(str(post["platform"]), str(post["target_context"]))].append(post)

        for (platform, _target), group in grouped_posts.items():
            self._flag_sync_bursts(platform, group, nlp_by_post, post_features)
            if platform in ("youtube", "reddit"):
                self._flag_scam_reply_chains(group, post_features)
            flag_rapid_upload_swarms(platform, group, account_features, post_features)

        coactivity_by_account, _ = self.compute_cross_target_coactivity(
            posts=posts,
            historical_activity=historical_activity,
        )
        duplicates_by_account, _ = detect_cross_target_duplicates(posts=posts)
        ts_by_account = self._collect_account_timestamps(account_features, posts, historical_activity)
        self._aggregate_post_signals_to_accounts(
            account_features=account_features,
            posts=posts,
            post_features=post_features,
            ts_by_account=ts_by_account,
            coactivity_by_account=coactivity_by_account,
            duplicates_by_account=duplicates_by_account,
        )
        return account_features, post_features

    @staticmethod
    def _extract_base_post_features(posts: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        """Run per-post URL, scam-CTA, and Unicode obfuscation checks."""
        post_features: dict[str, dict[str, Any]] = {}
        for post in posts:
            pid = str(post["post_id"])
            text = str(post.get("text") or "")
            urls = list(post.get("urls") or [])
            post_features[pid] = {
                **analyze_urls_and_cta(text, urls),
                **detect_unicode_obfuscation(text),
                "in_sync_burst": False,
                "burst_peer_count": 0,
                "burst_window_seconds": None,
                "in_scam_reply_chain": False,
                "in_rapid_upload_swarm": False,
                "upload_lag_seconds": None,
            }
        return post_features

    def _flag_sync_bursts(
        self,
        platform: str,
        group: Sequence[Mapping[str, Any]],
        nlp_by_post: Mapping[str, Mapping[str, Any]],
        post_features: dict[str, dict[str, Any]],
    ) -> None:
        """Mark posts participating in a synchronous posting burst within burst_window_seconds."""
        timed = [
            (dt, post)
            for post in group
            if (dt := parse_iso_datetime(post.get("published_at"))) is not None
        ]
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

            if len(coordinated_peers) >= MIN_BURST_PEERS:
                post_features[pid_i]["in_sync_burst"] = True
                post_features[pid_i]["burst_peer_count"] = len(coordinated_peers)
                post_features[pid_i]["burst_window_seconds"] = round(max_span, 2)

    @staticmethod
    def _flag_scam_reply_chains(
        group: Sequence[Mapping[str, Any]],
        post_features: dict[str, dict[str, Any]],
    ) -> None:
        """Mark suspicious replies (URL/CTA/obfuscation) inside YouTube and Reddit reply threads."""
        threads: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for post in group:
            parent = post.get("parent_post_id")
            if post.get("is_reply") and parent:
                threads[str(parent)].append(post)

        for replies in threads.values():
            suspicious_replies = [
                r
                for r in replies
                if post_features[str(r["post_id"])]["has_suspicious_url"]
                or post_features[str(r["post_id"])]["has_scam_cta"]
                or post_features[str(r["post_id"])]["has_unicode_obfuscation"]
            ]
            for reply in suspicious_replies:
                post_features[str(reply["post_id"])]["in_scam_reply_chain"] = True

    @staticmethod
    def _collect_account_timestamps(
        account_features: Mapping[str, Any],
        posts: Sequence[Mapping[str, Any]],
        historical_activity: Sequence[Mapping[str, Any]] | None,
    ) -> dict[str, dict[str, Any]]:
        """Build longitudinal timestamp pool per account deduplicated by post_id."""
        ts_by_account: dict[str, dict[str, Any]] = defaultdict(dict)
        for row in historical_activity or ():
            aid = str(row.get("account_id") or "")
            pid = str(row.get("post_id") or "")
            if aid in account_features and row.get("published_at"):
                ts_by_account[aid][pid or f"h_{len(ts_by_account[aid])}"] = row["published_at"]
        for post in posts:
            aid = str(post.get("account_id") or "")
            pid = str(post.get("post_id") or "")
            if aid in account_features and post.get("published_at"):
                ts_by_account[aid][pid or f"p_{len(ts_by_account[aid])}"] = post["published_at"]
        return ts_by_account

    def _aggregate_post_signals_to_accounts(
        self,
        *,
        account_features: dict[str, dict[str, Any]],
        posts: Sequence[Mapping[str, Any]],
        post_features: Mapping[str, Mapping[str, Any]],
        ts_by_account: Mapping[str, Mapping[str, Any]],
        coactivity_by_account: Mapping[str, Mapping[str, Any]],
        duplicates_by_account: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        """Aggregate post-level behavioral flags, temporal stats, and co-activity onto each account."""
        posts_by_account: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for post in posts:
            posts_by_account[str(post["account_id"])].append(post)
        dup_map = duplicates_by_account or {}

        for aid, acc_feat in account_features.items():
            acc_posts = posts_by_account.get(aid, [])
            acc_post_feats = [post_features[str(p["post_id"])] for p in acc_posts]
            temporal_stats = self.extract_temporal_features(list(ts_by_account.get(aid, {}).values()))
            coact = coactivity_by_account.get(aid) or {}
            dup = dup_map.get(aid) or {}

            acc_feat["post_count_in_dataset"] = len(acc_posts)
            acc_feat["temporal_stats"] = temporal_stats
            acc_feat["regular_posting_cadence"] = bool(temporal_stats.get("regular_posting_cadence"))
            acc_feat["no_sleep_window_24h"] = bool(temporal_stats.get("no_sleep_window_24h"))
            acc_feat["hourly_entropy"] = temporal_stats.get("hourly_entropy")
            acc_feat["max_sleep_gap_hours"] = temporal_stats.get("max_sleep_gap_hours")
            acc_feat["inter_arrival_cv"] = temporal_stats.get("inter_arrival_cv")
            acc_feat["in_cross_target_coactivity"] = bool(coact.get("in_cross_target_coactivity"))
            acc_feat["coactivity_peer_count"] = int(coact.get("peer_count") or 0)
            acc_feat["coactivity_shared_targets"] = int(coact.get("max_shared_targets") or 0)
            acc_feat["coactivity_sync_targets"] = int(coact.get("max_sync_targets") or 0)
            acc_feat["in_cross_target_duplicate"] = bool(dup.get("in_cross_target_duplicate"))
            acc_feat["duplicate_target_count"] = int(dup.get("duplicate_target_count") or 0)
            acc_feat["duplicate_peer_count"] = int(dup.get("duplicate_peer_count") or 0)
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
            acc_feat["in_rapid_upload_swarm"] = any(
                f.get("in_rapid_upload_swarm") for f in acc_post_feats
            )
            acc_feat["avg_like_count"] = round(
                sum(int(p.get("like_count") or 0) for p in acc_posts) / max(1, len(acc_posts)),
                2,
            )

    @staticmethod
    def _merge_activity_records(
        posts: Sequence[Mapping[str, Any]],
        historical_activity: Sequence[Mapping[str, Any]] | None,
    ) -> dict[str, dict[str, Any]]:
        """Deduplicate historical and current-batch activity rows by post_id."""
        merged_by_pid: dict[str, dict[str, Any]] = {}
        for idx, row in enumerate(historical_activity or ()):
            pid = str(row.get("post_id") or f"hist_{idx}")
            merged_by_pid[pid] = {
                "account_id": str(row.get("account_id") or ""),
                "platform": str(row.get("platform") or ""),
                "target_context": str(row.get("target_context") or ""),
                "published_at": row.get("published_at"),
                "source_channel_id": row.get("source_channel_id"),
            }
        for idx, post in enumerate(posts):
            pid = str(post.get("post_id") or f"cur_{idx}")
            meta = post.get("raw_metadata") or {}
            merged_by_pid[pid] = {
                "account_id": str(post.get("account_id") or ""),
                "platform": str(post.get("platform") or ""),
                "target_context": str(post.get("target_context") or ""),
                "published_at": post.get("published_at"),
                "source_channel_id": meta.get("source_channel_id") or post.get("source_channel_id"),
            }
        return merged_by_pid

    @staticmethod
    def _evaluate_platform_coactivity(
        *,
        platform: str,
        targets_map: Mapping[str, Mapping[str, Sequence[datetime]]],
        ctx_channel: Mapping[str, str],
        sync_window_seconds: float,
    ) -> tuple[dict[str, dict[str, Any]], list[tuple[str, str, dict[str, Any]]]]:
        """Find coordinated cross-target account pairs for one platform."""
        acc_targets: dict[str, set[str]] = defaultdict(set)
        for ctx, acc_map in targets_map.items():
            for aid in acc_map:
                acc_targets[aid].add(ctx)

        multi_target_accs = {aid for aid, ctxs in acc_targets.items() if len(ctxs) >= 2}
        if len(multi_target_accs) < 2:
            return {}, []

        pair_shared: dict[tuple[str, str], set[str]] = defaultdict(set)
        for ctx, acc_map in targets_map.items():
            eligible = sorted(aid for aid in acc_map if aid in multi_target_accs)
            # Guard against O(N^2) blowup on massive single targets
            if len(eligible) > MAX_COACTIVITY_ACCOUNTS_PER_TARGET:
                eligible = eligible[:MAX_COACTIVITY_ACCOUNTS_PER_TARGET]
            for u, v in itertools.combinations(eligible, 2):
                pair_shared[(u, v)].add(ctx)

        edges: list[tuple[str, str, dict[str, Any]]] = []
        peer_sets: dict[str, set[str]] = defaultdict(set)
        max_shared_map: dict[str, int] = defaultdict(int)
        max_sync_map: dict[str, int] = defaultdict(int)

        for (u, v), shared_ctxs in pair_shared.items():
            if len(shared_ctxs) < 2:
                continue

            sync_targets, tight_sync_targets = _count_synchronized_targets(
                targets_map, shared_ctxs, u, v, sync_window_seconds
            )
            distinct_channels = {ctx_channel[c] for c in shared_ctxs if c in ctx_channel}

            if platform == "youtube":
                # Strict single-channel FP guard: require >= 2 distinct channels OR >= 3 tight-sync (<=120s) videos
                is_coordinated = (
                    (len(distinct_channels) >= 2 and len(shared_ctxs) >= 2)
                    or tight_sync_targets >= 3
                )
            else:
                is_coordinated = sync_targets >= 2 or len(shared_ctxs) >= 3

            if not is_coordinated:
                continue

            edges.append(
                (
                    u,
                    v,
                    {
                        "shared_targets": sorted(shared_ctxs),
                        "shared_target_count": len(shared_ctxs),
                        "sync_target_count": sync_targets,
                        "distinct_channel_count": len(distinct_channels),
                    },
                )
            )
            peer_sets[u].add(v)
            peer_sets[v].add(u)
            max_shared_map[u] = max(max_shared_map[u], len(shared_ctxs))
            max_shared_map[v] = max(max_shared_map[v], len(shared_ctxs))
            max_sync_map[u] = max(max_sync_map[u], sync_targets)
            max_sync_map[v] = max(max_sync_map[v], sync_targets)

        per_account = {
            aid: {
                "in_cross_target_coactivity": bool(len(peers) >= 2 or max_sync_map[aid] >= 2),
                "peer_count": len(peers),
                "max_shared_targets": max_shared_map[aid],
                "max_sync_targets": max_sync_map[aid],
            }
            for aid, peers in peer_sets.items()
        }
        return per_account, edges

    @staticmethod
    def compute_cross_target_coactivity(
        posts: Sequence[Mapping[str, Any]],
        historical_activity: Sequence[Mapping[str, Any]] | None = None,
        sync_window_seconds: float = 300.0,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, list[tuple[str, str, dict[str, Any]]]]]:
        """Detect pairs of accounts co-occurring across multiple distinct targets (videos/subreddits/hashtags).

        Uses false-positive guards so loyal subscribers or debaters commenting on a single
        YouTube channel are not falsely flagged (YouTube requires >= 2 distinct channels, or
        >= 3 tightly synchronized videos within <= 120s).

        Returns:
            Tuple of ``(per_account_summary, edges_by_platform)``.
        """
        merged_by_pid = BehaviorFeatureExtractor._merge_activity_records(posts, historical_activity)
        by_plat_target: dict[str, dict[str, dict[str, list[datetime]]]] = defaultdict(
            lambda: defaultdict(lambda: defaultdict(list))
        )
        ctx_channel: dict[str, str] = {}

        for rec in merged_by_pid.values():
            aid, plat, ctx = rec["account_id"], rec["platform"], rec["target_context"]
            if not aid or not plat or not ctx:
                continue
            if rec.get("source_channel_id"):
                ctx_channel[ctx] = str(rec["source_channel_id"])
            dt = parse_iso_datetime(rec.get("published_at"))
            if dt is not None:
                by_plat_target[plat][ctx][aid].append(dt)
            else:
                # Ensure account presence in target even if timestamp missing
                by_plat_target[plat][ctx].setdefault(aid, [])

        per_account: dict[str, dict[str, Any]] = {}
        edges_by_platform: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}

        for plat, targets_map in by_plat_target.items():
            plat_accounts, plat_edges = BehaviorFeatureExtractor._evaluate_platform_coactivity(
                platform=plat,
                targets_map=targets_map,
                ctx_channel=ctx_channel,
                sync_window_seconds=sync_window_seconds,
            )
            per_account.update(plat_accounts)
            if plat_edges:
                edges_by_platform[plat] = plat_edges

        return per_account, edges_by_platform


def _count_synchronized_targets(
    targets_map: Mapping[str, Mapping[str, Sequence[datetime]]],
    shared_ctxs: set[str],
    u: str,
    v: str,
    sync_window_seconds: float,
) -> tuple[int, int]:
    """Count shared targets where accounts u and v posted within standard and tight sync windows."""
    sync_targets = 0
    tight_sync_targets = 0
    for ctx in shared_ctxs:
        dts_u = targets_map[ctx].get(u) or ()
        dts_v = targets_map[ctx].get(v) or ()
        if dts_u and dts_v:
            min_gap = min(abs((dt_u - dt_v).total_seconds()) for dt_u in dts_u for dt_v in dts_v)
            if min_gap <= sync_window_seconds:
                sync_targets += 1
            if min_gap <= TIGHT_SYNC_WINDOW_SECONDS:
                tight_sync_targets += 1
    return sync_targets, tight_sync_targets
