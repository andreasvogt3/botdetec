"""Pure dashboard constants, formatting helpers, DataFrame builders, and export encoders.

Contains zero Streamlit widget calls and zero heavy ML/collector imports so it can be
tested and reused cleanly across all workspace views.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import pandas as pd

from collectors.reddit_source import parse_reddit_target
from collectors.youtube_source import parse_youtube_target
from core.constants import PLATFORM_SHORT_TAGS, normalize_bot_type
from core.text import (
    parse_iso_datetime,
    strip_trailing_video_id,
)
from core.text import (
    safe_filename_tag as _core_safe_filename_tag,
)
from ui.access import format_public_handle, redact_post_text
from ui.geo import extract_account_country

VIEW_OVERVIEW = "Lagebild"
VIEW_COMPARE = "Vergleich"
VIEW_INVESTIGATION = "Ermittlung"
VIEW_CAMPAIGNS = "Kampagnen"
VIEW_SOURCES = "Quellen & System"
VIEW_HELP = "Hilfe & Methodik"
ALL_VIEWS = [
    VIEW_OVERVIEW,
    VIEW_COMPARE,
    VIEW_INVESTIGATION,
    VIEW_CAMPAIGNS,
    VIEW_SOURCES,
    VIEW_HELP,
]

INVESTIGATION_MODE_ACCOUNTS = "Verdächtige Accounts & Dossier"
INVESTIGATION_MODE_POSTS = "Verdächtige Kommentare & Posts"

FILTER_ALL_PLATFORMS = "Alle"
FILTER_ALL_YT_CHANNELS = "Alle Kanäle"
FILTER_ALL_CONTEXTS = "Alle Videos / Posts / Hashtags"
ACTIVE_LEARNING_MIN_PER_CLASS = 6

_YT_HANDLE_URL_RE = re.compile(r"/@([A-Za-z0-9_.-]+)")
_CAMPAIGN_NUM_RE = re.compile(r"camp[_-]?(\d+)$", re.IGNORECASE)

# Central German plaintext mapping for all internal snake_case scorer indicator keys
SIGNAL_LABELS: dict[str, str] = {
    "suspicious_url_or_scam_cta": "Verdächtige URL / Scam-CTA",
    "text_cluster_coordination": "Text-Cluster / Spintax",
    "hashtag_hijacking": "Hashtag-Hijacking",
    "moderate_hashtag_hijacking": "Erhöhte Hashtag-Streuung",
    "hashtag_stuffing": "Hashtag-Stuffing",
    "very_young_account": "Sehr junger Account (< 14 T.)",
    "young_account": "Junger Account (< 30 T.)",
    "suspicious_follow_ratio": "Auffälliges Follower-Verhältnis",
    "numeric_handle": "Numerisches Handle",
    "default_avatar": "Standard-Avatar",
    "temporal_sync_burst": "Zeitlicher Sync-Burst",
    "sync_burst": "Zeitlicher Sync-Burst",
    "scam_reply_chain": "Scam-Antwortkette",
    "unicode_obfuscation": "Unicode-Obfuskation",
    "yt_burner_channel": "Junger 0-Video-Kanal",
    "yt_zero_videos_hidden_subs": "0 Videos & versteckte Abos",
    "yt_zero_videos_only": "Keine eigenen Videos",
    "reddit_low_karma_new": "Junger Reddit-Account mit Minimal-Karma",
    "reddit_sleeper_account": "Reddit Sleeper-Account (alt, kaum Karma)",
    "reddit_auto_handle": "Auto-generiertes Reddit-Handle",
    "reddit_reply_chain": "Reddit-Antwortkette",
    "narrative_cluster_coordination": "Semantisches Narrativ-Cluster (LLM)",
    "cross_target_coactivity": "Zielübergreifende Ko-Aktivität",
    "regular_posting_cadence": "Maschinelle Posting-Taktung (Entropie)",
    "no_sleep_window_24h": "24/7-Aktivität ohne Schlafpause",
    "ml_anomaly_outlier": "ML-Anomalie-Ausreißer (IsolationForest)",
}

ACCOUNTS_DF_COLUMNS: list[str] = [
    "account_id",
    "Plattform",
    "Handle",
    "Anzeigename",
    "Land",
    "_country_iso2",
    "Bot-Score",
    "Bot-Typ",
    "Starke Signale",
    "Verdächtige Posts",
    "Posts gesamt",
    "Quellen / Ziele",
    "YouTube-Kanäle",
    "Alter (Tage)",
    "Neueste Aktivität",
    "_latest_ts",
    "Follower / Karma",
    "Following",
    "Uploads / Posts",
    "Default-Avatar",
    "Versteckte Abos",
    "Max Hijacking",
    "Cluster",
    "Top-3-Indikatoren",
    "Haupt-Begründung",
    "Dossier-Link",
]

SUSPICIOUS_POSTS_DF_COLUMNS: list[str] = [
    "post_id",
    "account_id",
    "Plattform",
    "Autor",
    "Land",
    "Bot-Score",
    "Bot-Typ",
    "Quelle",
    "YouTube-Kanal",
    "Kontext",
    "Link",
    "Text",
    "Verdachtsgrund",
    "_chips",
    "Veröffentlicht",
    "_published_ts",
    "Likes",
    "cluster_id",
    "hashtag_similarity",
    "hashtag_heterogeneity",
    "URLs",
    "Hashtags",
    "Sync-Burst",
]


def humanize_signal(signal_key: Any) -> str:
    """Translate internal snake_case indicator keys into clean German labels."""
    key = str(signal_key or "").strip()
    if not key:
        return "Unbekanntes Signal"
    if key in SIGNAL_LABELS:
        return SIGNAL_LABELS[key]
    return key.replace("_", " ").strip().title()


def format_dt_short(value: Any, *, empty: str = "Noch nie") -> str:
    """Format timestamps uniformly in German DD.MM.YYYY, HH:MM UTC format."""
    dt = parse_iso_datetime(value)
    return dt.strftime("%d.%m.%Y, %H:%M UTC") if dt is not None else empty


def _clean_youtube_watchlist_display(raw: str, lbl: str) -> tuple[str, str | None]:
    """Normalize a YouTube watchlist target into ``(label, clickable_url)``."""
    try:
        kind, value = parse_youtube_target(raw)
        if kind == "handle":
            handle = f"@{value.lstrip('@')}"
            return handle, f"https://www.youtube.com/{handle}"
        if kind == "channel_id":
            nice = lbl if (lbl and not lbl.startswith("http")) else value
            return nice, f"https://www.youtube.com/channel/{value}"
        if kind == "video_id":
            nice = lbl if (lbl and not lbl.startswith("http")) else value
            return nice, f"https://www.youtube.com/watch?v={value}"
    except ValueError:
        pass

    if raw.startswith("http"):
        match = _YT_HANDLE_URL_RE.search(raw)
        if match:
            handle = f"@{match.group(1)}"
            return handle, f"https://www.youtube.com/{handle}"
        return (lbl if lbl and not lbl.startswith("http") else raw), raw
    if raw.startswith("@"):
        return raw, f"https://www.youtube.com/{raw}"
    return (lbl or raw or "-"), None


def clean_watchlist_display(
    platform: str,
    target_value: str,
    display_label: str | None = None,
) -> tuple[str, str | None]:
    """Return a clean handle/hashtag label and optional clickable URL for a watchlist target."""
    raw = str(target_value or "").strip()
    lbl = str(display_label or "").strip()

    if platform == "x":
        tag = (raw or lbl).lstrip("#").strip()
        clean_tag = f"#{tag}" if tag else "-"
        return clean_tag, (f"https://x.com/hashtag/{quote(tag, safe='')}" if tag else None)

    if platform == "reddit":
        try:
            kind, value = parse_reddit_target(raw or lbl)
            if kind == "subreddit":
                return f"r/{value}", f"https://www.reddit.com/r/{quote(value, safe='')}"
            return f"Thread {value}", f"https://www.reddit.com/comments/{quote(value, safe='')}"
        except ValueError:
            clean_rd = raw or lbl or "-"
            return clean_rd, None

    return _clean_youtube_watchlist_display(raw, lbl)


def _format_campaign_context(ctx: str, plat: str, cid: str, context_labels: Mapping[str, str]) -> str:
    """Resolve a human-readable context prefix for a campaign label."""
    raw_ctx = context_labels.get(ctx, "")
    if raw_ctx:
        clean_ctx = strip_trailing_video_id(raw_ctx)
        return f"{clean_ctx[:39].rstrip()}…" if len(clean_ctx) > 42 else clean_ctx
    if ctx.startswith("hashtag:"):
        return f"X · #{ctx.split(':', 1)[1].lstrip('#')}"
    if ctx.startswith("video:"):
        return f"YT · Video {ctx.split(':', 1)[1]}"
    if ctx.startswith("subreddit:"):
        return f"RD · r/{ctx.split(':', 1)[1]}"
    if ctx.startswith("reddit_post:"):
        return f"RD · Thread {ctx.split(':', 1)[1]}"
    if ctx.startswith("cross_target:"):
        ct_plat = ctx.split(":", 1)[1] or plat
        plat_tag = PLATFORM_SHORT_TAGS.get(ct_plat, ct_plat.upper() or "?")
        return f"{plat_tag} · Zielübergreifend"
    plat_tag = PLATFORM_SHORT_TAGS.get(plat, plat.upper() or "?")
    return f"{plat_tag} · {ctx or cid}"


def format_campaign_label(
    campaign: Mapping[str, Any],
    context_labels: Mapping[str, str],
    *,
    include_count: bool = True,
) -> str:
    """Format internal campaign IDs like 'x:hashtag:Ukraine:camp_1' into readable titles."""
    cid = str(campaign.get("campaign_id") or "")
    ctx = str(campaign.get("target_context") or "")
    plat = str(campaign.get("platform") or "")
    acc_cnt = int(campaign.get("account_count") or 0)

    match_num = _CAMPAIGN_NUM_RE.search(cid)
    camp_suffix = f"Kampagne #{match_num.group(1)}" if match_num else "Kampagne"
    clean_ctx = _format_campaign_context(ctx, plat, cid, context_labels)

    title = f"{clean_ctx} — {camp_suffix}"
    if include_count:
        title += f" ({acc_cnt} Accounts)"
    return title


def json_default(obj: Any) -> Any:
    """Serialize datetime and non-primitive values cleanly for JSON export."""
    if isinstance(obj, datetime):
        return obj.isoformat()
    return str(obj)


def safe_filename_tag(value: str) -> str:
    """Create a safe filename stem matching collectors/x_collector.py."""
    return _core_safe_filename_tag(value.strip().lstrip("#"))


def parse_hashtag_list(raw_input: str) -> list[str]:
    """Parse comma-separated X hashtags into unique clean tag strings (without '#')."""
    tags: list[str] = []
    for part in raw_input.split(","):
        cleaned = part.strip().lstrip("#").strip()
        if cleaned and cleaned not in tags:
            tags.append(cleaned)
    return tags


def extract_yt_channel_label(post: Mapping[str, Any]) -> str | None:
    """Return a human-readable YouTube source channel label from posts.raw_metadata."""
    if post.get("platform") != "youtube":
        return None
    meta = post.get("raw_metadata") or {}
    handle = meta.get("source_channel_handle")
    title = meta.get("source_channel_title")
    cid = meta.get("source_channel_id")
    if handle and title and handle.lower() != title.lower():
        return f"{handle} ({title})"
    if handle:
        return str(handle)
    if title:
        return str(title)
    if cid:
        return str(cid)
    return "Unbekannter YouTube-Kanal"


def extract_context_label(post: Mapping[str, Any]) -> str:
    """Return a human-readable Video title (+ID), Reddit target, or X #Hashtag label for a post."""
    ctx = str(post.get("target_context") or "-")
    meta = post.get("raw_metadata") or {}
    if post.get("platform") == "youtube":
        vid = str(meta.get("video_id") or ctx.removeprefix("video:"))
        title = str(meta.get("video_title") or vid)
        short_title = title if len(title) <= 56 else f"{title[:53]}..."
        return f"YT · {short_title} ({vid})"
    if post.get("platform") == "reddit":
        if ctx.startswith("subreddit:"):
            sub = str(meta.get("subreddit") or f"r/{ctx.removeprefix('subreddit:')}")
            return f"RD · {sub}"
        title = str(meta.get("post_title") or ctx.removeprefix("reddit_post:"))
        short_t = title if len(title) <= 46 else f"{title[:43]}..."
        return f"RD · {short_t}"
    tag = str(meta.get("hashtag") or f"#{ctx.removeprefix('hashtag:')}")
    return f"X · {tag}"


def extract_post_url(post: Mapping[str, Any]) -> str | None:
    """Return direct clickable YouTube video/comment link, Reddit permalink, or X post URL."""
    meta = post.get("raw_metadata") or {}
    platform = post.get("platform")
    if platform == "youtube":
        if meta.get("comment_url"):
            return str(meta["comment_url"])
        if meta.get("video_url"):
            return str(meta["video_url"])
        ctx = str(post.get("target_context") or "")
        if ctx.startswith("video:"):
            vid = ctx.split(":", 1)[1]
            cid = post.get("platform_post_id")
            return (
                f"https://www.youtube.com/watch?v={vid}&lc={cid}"
                if cid
                else f"https://www.youtube.com/watch?v={vid}"
            )
    elif platform == "x":
        if meta.get("tweet_url"):
            return str(meta["tweet_url"])
    elif platform == "reddit":
        if meta.get("comment_url"):
            return str(meta["comment_url"])
        permalink = str(meta.get("permalink") or "")
        if permalink.startswith("/"):
            return f"https://www.reddit.com{permalink}"
    return None


def is_post_suspicious(
    post: Mapping[str, Any],
    account: Mapping[str, Any] | None,
    score_threshold: float = 50.0,
) -> bool:
    """Check whether a post is suspicious based on author score or post-level anomaly flags."""
    acc_score = float((account or {}).get("bot_score") or 0.0)
    if acc_score >= score_threshold:
        return True

    beh = post.get("behavior_metrics") or {}
    nlp = post.get("nlp_metrics") or {}
    if (
        beh.get("has_suspicious_url")
        or beh.get("has_scam_cta")
        or beh.get("in_sync_burst")
        or beh.get("has_unicode_obfuscation")
        or beh.get("in_scam_reply_chain")
        or float(nlp.get("hashtag_hijacking_score") or 0.0) >= 0.45
    ):
        return True

    return bool((post.get("cluster_id") or nlp.get("narrative_cluster_id")) and acc_score >= 30.0)


def _collect_account_chips(acc: Mapping[str, Any]) -> list[str]:
    """Collect account-level behavioral and profile suspicion chips."""
    chips: list[str] = []
    acc_beh = (acc.get("indicators") or {}).get("behavior_summary") or {}

    if acc_beh.get("in_cross_target_coactivity"):
        co_p = int(acc_beh.get("coactivity_peer_count") or 0)
        chips.append(f"Ko-Aktivität ({co_p} Peers)")
    if acc_beh.get("regular_posting_cadence"):
        chips.append("Bot-Taktung")
    if acc_beh.get("no_sleep_window_24h"):
        chips.append("24/7 ohne Schlaf")

    age = acc.get("account_age_days")
    if age is not None and float(age) < 14.0:
        chips.append(f"Account {float(age):.1f}d alt")
    if acc_beh.get("is_default_avatar"):
        chips.append("Default-Avatar")
    if acc_beh.get("has_numeric_handle"):
        chips.append("Numerisches Handle")
    return chips


def build_post_suspicion_chips(
    post: Mapping[str, Any],
    account: Mapping[str, Any] | None,
) -> list[str]:
    """Build crisp signal chips for a suspicious comment/post."""
    parts: list[str] = []
    beh = post.get("behavior_metrics") or {}
    nlp = post.get("nlp_metrics") or {}
    acc = account or {}

    if beh.get("has_suspicious_url") or beh.get("has_scam_cta"):
        parts.append("Krypto-/Phishing-URL")
    if post.get("cluster_id"):
        short_cluster = str(post["cluster_id"]).split(":")[-1]
        parts.append(f"Spintax-Cluster {short_cluster}")
    elif nlp.get("narrative_cluster_id"):
        n_acc = int(nlp.get("narrative_account_count") or 0)
        parts.append(f"Narrativ-Cluster ({n_acc} Acc)")
    hijack = float(nlp.get("hashtag_hijacking_score") or 0.0)
    if hijack >= 0.45:
        parts.append(f"Hashtag-Hijacking {hijack:.2f}")
    if beh.get("in_sync_burst"):
        peers = beh.get("burst_peer_count") or 0
        parts.append(f"Sync-Burst ({peers} Peers)")
    if beh.get("has_unicode_obfuscation"):
        parts.append("Unicode-Obfuskation")
    if beh.get("in_scam_reply_chain"):
        parts.append("Scam-Antwortkette")

    parts.extend(_collect_account_chips(acc))
    if not parts:
        parts.append(f"Account-Score {float(acc.get('bot_score') or 0.0):.1f}")
    return parts


def build_context_catalog(
    posts: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, str], dict[str, set[str]], list[str]]:
    """Build readable context labels, channel->contexts mapping, and sorted YouTube channel labels."""
    context_labels: dict[str, str] = {}
    channel_to_contexts: dict[str, set[str]] = defaultdict(set)
    yt_channels: set[str] = set()

    for post in posts:
        ctx = str(post.get("target_context") or "")
        if not ctx:
            continue
        if ctx not in context_labels:
            context_labels[ctx] = extract_context_label(post)
        ch_label = extract_yt_channel_label(post)
        if ch_label:
            yt_channels.add(ch_label)
            channel_to_contexts[ch_label].add(ctx)

    return context_labels, dict(channel_to_contexts), sorted(yt_channels)


def build_accounts_dataframe(
    accounts: Sequence[Mapping[str, Any]],
    posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]],
    context_labels: Mapping[str, str],
    suspicious_threshold: float = 50.0,
    *,
    privacy_mode: bool = False,
) -> pd.DataFrame:
    """Flatten account records with post/channel summaries (explicit schema for empty DB safety)."""
    rows: list[dict[str, Any]] = []
    for acc in accounts:
        aid = str(acc.get("account_id"))
        plat = str(acc.get("platform") or "")
        acc_posts = list(posts_by_account.get(aid, ()))
        ind = acc.get("indicators") or {}
        reasons = ind.get("reasons") or []
        signals = ind.get("signals") or []
        nlp = ind.get("nlp_summary") or {}

        susp_post_cnt = sum(
            1 for p in acc_posts if is_post_suspicious(p, acc, score_threshold=suspicious_threshold)
        )
        ctx_names = sorted(
            {
                context_labels.get(str(p.get("target_context")), str(p.get("target_context")))
                for p in acc_posts
                if p.get("target_context")
            }
        )
        ch_names = sorted({ch for p in acc_posts if (ch := extract_yt_channel_label(p))})
        latest_dt = max(
            (dt for p in acc_posts if (dt := parse_iso_datetime(p.get("published_at"))) is not None),
            default=None,
        )
        top_3_indicators = (
            " | ".join(
                f"{humanize_signal(s.get('name'))} (+{s.get('weight')})"
                for s in sorted(signals, key=lambda x: -float(x.get("weight") or 0))[:3]
            )
            or "Keine"
        )
        iso2, _, country_name = extract_account_country(acc)
        country_display = f"{country_name} ({iso2})" if iso2 else "Unbekannt"
        public_handle = format_public_handle(
            aid, acc.get("handle"), plat, privacy_mode=privacy_mode
        )

        rows.append(
            {
                "account_id": aid,
                "Plattform": acc.get("platform"),
                "Handle": public_handle,
                "Anzeigename": "-" if privacy_mode else (acc.get("display_name") or "-"),
                "Land": country_display,
                "_country_iso2": iso2 or "",
                "Bot-Score": round(float(acc.get("bot_score") or 0.0), 1),
                "Bot-Typ": normalize_bot_type(acc.get("bot_type")),
                "Starke Signale": int(ind.get("strong_signal_count") or 0),
                "Verdächtige Posts": susp_post_cnt,
                "Posts gesamt": len(acc_posts),
                "Quellen / Ziele": ", ".join(ctx_names) if ctx_names else "-",
                "YouTube-Kanäle": ", ".join(ch_names) if ch_names else "-",
                "Alter (Tage)": (
                    round(float(acc["account_age_days"]), 1)
                    if acc.get("account_age_days") is not None
                    else None
                ),
                "Neueste Aktivität": format_dt_short(latest_dt, empty="-"),
                "_latest_ts": latest_dt.timestamp() if latest_dt else 0.0,
                "Follower / Karma": acc.get("followers_count"),
                "Following": acc.get("following_count"),
                "Uploads / Posts": acc.get("media_count"),
                "Default-Avatar": bool(acc.get("is_default_avatar", False)),
                "Versteckte Abos": bool(acc.get("hidden_subscribers", False)),
                "Max Hijacking": nlp.get("max_hashtag_hijacking_score"),
                "Cluster": ", ".join(nlp.get("clusters") or []),
                "Top-3-Indikatoren": top_3_indicators,
                "Haupt-Begründung": " | ".join(reasons[:2]),
                "Dossier-Link": "" if privacy_mode else f"?dossier={quote(aid, safe='')}",
            }
        )

    return pd.DataFrame(rows, columns=ACCOUNTS_DF_COLUMNS)


def sort_accounts_dataframe(df: pd.DataFrame, sort_mode: str) -> pd.DataFrame:
    """Sort the accounts DataFrame according to the selected sort mode."""
    if df.empty:
        return df
    if sort_mode == "Anzahl verdächtiger Kommentare":
        return df.sort_values(
            by=["Verdächtige Posts", "Bot-Score", "Handle"],
            ascending=[False, False, True],
        )
    if sort_mode == "Quelle / Ziel":
        return df.sort_values(
            by=["Quellen / Ziele", "Bot-Score", "Handle"],
            ascending=[True, False, True],
        )
    if sort_mode == "Neueste Aktivität":
        return df.sort_values(
            by=["_latest_ts", "Bot-Score", "Handle"],
            ascending=[False, False, True],
        )
    return df.sort_values(
        by=["Bot-Score", "Verdächtige Posts", "Handle"],
        ascending=[False, False, True],
    )


def build_suspicious_posts_dataframe(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
    score_threshold: float = 50.0,
    *,
    privacy_mode: bool = False,
) -> pd.DataFrame:
    """Build DataFrame of suspicious comments/posts with source links and concrete reasons."""
    rows: list[dict[str, Any]] = []
    for post in posts:
        aid = str(post.get("account_id") or "")
        acc = accounts_by_id.get(aid) or {}
        if not is_post_suspicious(post, acc, score_threshold=score_threshold):
            continue

        plat = str(post.get("platform") or acc.get("platform") or "")
        ctx = str(post.get("target_context") or "")
        ch_label = extract_yt_channel_label(post)
        ctx_label = context_labels.get(ctx, extract_context_label(post))
        source_display = f"{ch_label} · {ctx_label}" if ch_label else ctx_label
        pub_dt = parse_iso_datetime(post.get("published_at"))
        nlp = post.get("nlp_metrics") or {}
        beh = post.get("behavior_metrics") or {}
        chips = build_post_suspicion_chips(post, acc)
        iso2, _, country_name = extract_account_country(acc)
        country_display = f"{country_name} ({iso2})" if iso2 else "Unbekannt"

        rows.append(
            {
                "post_id": str(post.get("post_id") or ""),
                "account_id": aid,
                "Plattform": post.get("platform"),
                "Autor": format_public_handle(
                    aid, acc.get("handle"), plat, privacy_mode=privacy_mode
                ),
                "Land": country_display,
                "Bot-Score": round(float(acc.get("bot_score") or 0.0), 1),
                "Bot-Typ": normalize_bot_type(acc.get("bot_type")),
                "Quelle": source_display,
                "YouTube-Kanal": ch_label or "-",
                "Kontext": ctx_label,
                "Link": "" if privacy_mode else (extract_post_url(post) or ""),
                "Text": redact_post_text(
                    post.get("text"),
                    privacy_mode=privacy_mode,
                    text_len=post.get("_text_len"),
                ),
                "Verdachtsgrund": " + ".join(chips),
                "_chips": chips,
                "Veröffentlicht": format_dt_short(pub_dt, empty="-"),
                "_published_ts": pub_dt.timestamp() if pub_dt else 0.0,
                "Likes": int(post.get("like_count") or 0),
                "cluster_id": post.get("cluster_id") or "-",
                "hashtag_similarity": nlp.get("target_hashtag_similarity"),
                "hashtag_heterogeneity": nlp.get("hashtag_heterogeneity"),
                "URLs": "" if privacy_mode else ", ".join(post.get("urls") or []),
                "Hashtags": ", ".join(f"#{h}" for h in (post.get("hashtags") or [])),
                "Sync-Burst": bool(beh.get("in_sync_burst", False)),
            }
        )

    return pd.DataFrame(rows, columns=SUSPICIOUS_POSTS_DF_COLUMNS)


def build_export_csv(df: pd.DataFrame) -> bytes:
    """Encode a DataFrame as UTF-8 CSV bytes (stripping internal helper columns)."""
    export_cols = [c for c in df.columns if not c.startswith("_")]
    return df[export_cols].to_csv(index=False).encode("utf-8")


def build_export_json(accounts: Sequence[Mapping[str, Any]]) -> bytes:
    """Encode filtered accounts including full indicators JSON as UTF-8 bytes."""
    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account_count": len(accounts),
        "accounts": list(accounts),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False, default=json_default).encode("utf-8")
