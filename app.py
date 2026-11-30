"""Interactive OSINT / Threat-Intelligence Streamlit dashboard for botdetec.

Reads directly from Neon PostgreSQL via database/db_client.py without loading
heavy NLP/PyTorch models on UI startup.
"""

from __future__ import annotations

import html
import itertools
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import quote

import networkx as nx
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from collectors.youtube_collector import parse_youtube_target, resolve_youtube_target
from collectors.x_source import resolve_x_source
from collectors.reddit_source import parse_reddit_target, resolve_reddit_source
from database import DatabaseClient
from ui import (
    BOT_TYPE_COLORS,
    EDGE_TYPE_STYLE,
    FAVICON_PATH,
    PALETTE,
    PLATFORM_COLORS,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    build_comparison_activity_figure,
    build_comparison_bot_type_mix_figure,
    build_comparison_country_figure,
    build_comparison_distribution_figure,
    build_comparison_entities,
    build_comparison_score_rate_figure,
    build_comparison_summary_df,
    build_country_stats_dataframe,
    build_world_map_figure,
    extract_account_country,
    get_logo_data_uri,
    inject_global_css,
    render_empty_state,
    render_evidence_card,
    render_header_bar,
    render_html,
    render_kpi_cards,
    render_platform_tag,
    render_section_header,
    render_severity_pill,
    risk_color,
    style_risk_cell,
)

PROJECT_ROOT = Path(__file__).resolve().parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

VIEW_OVERVIEW = "Lagebild"
VIEW_COMPARE = "Vergleich"
VIEW_INVESTIGATION = "Ermittlung"
VIEW_CAMPAIGNS = "Kampagnen"
VIEW_SOURCES = "Quellen & System"
ALL_VIEWS = [VIEW_OVERVIEW, VIEW_COMPARE, VIEW_INVESTIGATION, VIEW_CAMPAIGNS, VIEW_SOURCES]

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


# ---------------------------------------------------------------------------
# Lightweight helpers (no heavy ML imports)
# ---------------------------------------------------------------------------


def _humanize_signal(signal_key: Any) -> str:
    """Translate internal snake_case indicator keys into clean German labels."""
    key = str(signal_key or "").strip()
    if not key:
        return "Unbekanntes Signal"
    if key in SIGNAL_LABELS:
        return SIGNAL_LABELS[key]
    return key.replace("_", " ").strip().title()


def _parse_dt(value: Any) -> Optional[datetime]:
    """Parse datetime or ISO-8601 string into UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _format_dt_short(value: Any, *, empty: str = "Noch nie") -> str:
    """Format timestamps uniformly in German DD.MM.YYYY, HH:MM UTC format."""
    dt = _parse_dt(value)
    return dt.strftime("%d.%m.%Y, %H:%M UTC") if dt is not None else empty


def _clean_watchlist_display(
    platform: str,
    target_value: str,
    display_label: Optional[str] = None,
) -> tuple[str, Optional[str]]:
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
        except Exception:
            clean_rd = (raw or lbl or "-")
            return clean_rd, None

    # YouTube: normalize URLs/handles into clean @handle or ID + clickable YouTube link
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
    except Exception:
        pass

    if raw.startswith("http"):
        m = re.search(r"/@([A-Za-z0-9_.-]+)", raw)
        if m:
            handle = f"@{m.group(1)}"
            return handle, f"https://www.youtube.com/{handle}"
        return (lbl if lbl and not lbl.startswith("http") else raw), raw
    if raw.startswith("@"):
        return raw, f"https://www.youtube.com/{raw}"
    return (lbl or raw or "-"), None


def _format_campaign_label(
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

    # Extract trailing campaign number if present (e.g. camp_1 -> #1)
    m_num = re.search(r"camp[_-]?(\d+)$", cid, re.IGNORECASE)
    camp_suffix = f"Kampagne #{m_num.group(1)}" if m_num else "Kampagne"

    raw_ctx = context_labels.get(ctx, "")
    if raw_ctx:
        # Strip trailing (video_id) for cleaner readability
        clean_ctx = re.sub(r"\s*\([A-Za-z0-9_-]{11}\)\s*$", "", raw_ctx).strip()
        if len(clean_ctx) > 42:
            clean_ctx = f"{clean_ctx[:39].rstrip()}…"
    elif ctx.startswith("hashtag:"):
        clean_ctx = f"X · #{ctx.split(':', 1)[1].lstrip('#')}"
    elif ctx.startswith("video:"):
        clean_ctx = f"YT · Video {ctx.split(':', 1)[1]}"
    elif ctx.startswith("subreddit:"):
        clean_ctx = f"RD · r/{ctx.split(':', 1)[1]}"
    elif ctx.startswith("reddit_post:"):
        clean_ctx = f"RD · Thread {ctx.split(':', 1)[1]}"
    elif ctx.startswith("cross_target:"):
        ct_plat = ctx.split(":", 1)[1] or plat
        plat_tag = {"youtube": "YT", "x": "X", "reddit": "RD"}.get(ct_plat, ct_plat.upper() or "?")
        clean_ctx = f"{plat_tag} · Zielübergreifend"
    else:
        plat_tag = {"youtube": "YT", "x": "X", "reddit": "RD"}.get(plat, plat.upper() or "?")
        clean_ctx = f"{plat_tag} · {ctx or cid}"

    title = f"{clean_ctx} — {camp_suffix}"
    if include_count:
        title += f" ({acc_cnt} Accounts)"
    return title


def _json_default(obj: Any) -> Any:
    """Serialize datetime and non-primitive values cleanly for JSON export."""
    if isinstance(obj, datetime):
        return obj.isoformat()
    return str(obj)


def _safe_filename_tag(value: str) -> str:
    """Create a safe filename stem matching collectors/x_collector.py."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip().lstrip("#").strip())


def _parse_hashtag_list(raw_input: str) -> list[str]:
    """Parse comma-separated X hashtags into unique clean tag strings (without '#')."""
    tags: list[str] = []
    for part in raw_input.split(","):
        cleaned = part.strip().lstrip("#").strip()
        if cleaned and cleaned not in tags:
            tags.append(cleaned)
    return tags


def _extract_yt_channel_label(post: Mapping[str, Any]) -> Optional[str]:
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


def _extract_context_label(post: Mapping[str, Any]) -> str:
    """Return a human-readable Video title (+ID) or X #Hashtag label for a post."""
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


def _extract_post_url(post: Mapping[str, Any]) -> Optional[str]:
    """Return direct clickable YouTube video/comment link or X post URL."""
    meta = post.get("raw_metadata") or {}
    if post.get("platform") == "youtube":
        if meta.get("comment_url"):
            return str(meta["comment_url"])
        if meta.get("video_url"):
            return str(meta["video_url"])
        ctx = str(post.get("target_context") or "")
        if ctx.startswith("video:"):
            vid = ctx.split(":", 1)[1]
            cid = post.get("platform_post_id")
            return f"https://www.youtube.com/watch?v={vid}&lc={cid}" if cid else f"https://www.youtube.com/watch?v={vid}"
    elif post.get("platform") == "x":
        if meta.get("tweet_url"):
            return str(meta["tweet_url"])
    elif post.get("platform") == "reddit":
        if meta.get("comment_url"):
            return str(meta["comment_url"])
        permalink = str(meta.get("permalink") or "")
        if permalink.startswith("/"):
            return f"https://www.reddit.com{permalink}"
    return None


def _is_post_suspicious(
    post: Mapping[str, Any],
    account: Optional[Mapping[str, Any]],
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

    if (post.get("cluster_id") or nlp.get("narrative_cluster_id")) and acc_score >= 30.0:
        return True

    return False


def _build_post_suspicion_chips(
    post: Mapping[str, Any],
    account: Optional[Mapping[str, Any]],
) -> list[str]:
    """Build crisp signal chips for a suspicious comment/post."""
    parts: list[str] = []
    beh = post.get("behavior_metrics") or {}
    nlp = post.get("nlp_metrics") or {}
    acc = account or {}
    acc_ind = acc.get("indicators") or {}
    acc_beh = acc_ind.get("behavior_summary") or {}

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
    if acc_beh.get("in_cross_target_coactivity"):
        co_p = int(acc_beh.get("coactivity_peer_count") or 0)
        parts.append(f"Ko-Aktivität ({co_p} Peers)")
    if acc_beh.get("regular_posting_cadence"):
        parts.append("Bot-Taktung")
    if acc_beh.get("no_sleep_window_24h"):
        parts.append("24/7 ohne Schlaf")

    age = acc.get("account_age_days")
    if age is not None and float(age) < 14.0:
        parts.append(f"Account {float(age):.1f}d alt")
    if acc_beh.get("is_default_avatar"):
        parts.append("Default-Avatar")
    if acc_beh.get("has_numeric_handle"):
        parts.append("Numerisches Handle")

    if not parts:
        parts.append(f"Account-Score {float(acc.get('bot_score') or 0.0):.1f}")
    return parts


def _build_post_suspicion_reason(
    post: Mapping[str, Any],
    account: Optional[Mapping[str, Any]],
) -> str:
    """Build combined suspicion rationale string."""
    return " + ".join(_build_post_suspicion_chips(post, account))


# ---------------------------------------------------------------------------
# Cached Neon PostgreSQL loaders
# ---------------------------------------------------------------------------


@st.cache_data(ttl=60, show_spinner=False)
def load_all_accounts() -> list[dict[str, Any]]:
    """Load all accounts from Neon PostgreSQL ordered by bot_score descending."""
    with DatabaseClient() as db:
        return db.list_accounts()


@st.cache_data(ttl=60, show_spinner=False)
def load_all_posts() -> list[dict[str, Any]]:
    """Load all posts from Neon PostgreSQL (no raw embeddings stored)."""
    with DatabaseClient() as db:
        return db.list_posts()


@st.cache_data(ttl=60, show_spinner=False)
def load_all_campaigns() -> list[dict[str, Any]]:
    """Load all detected campaigns from Neon PostgreSQL."""
    with DatabaseClient() as db:
        return db.list_campaigns()


@st.cache_data(ttl=30, show_spinner=False)
def load_watchlist_items() -> list[dict[str, Any]]:
    """Load all saved watchlist entries from Neon PostgreSQL."""
    with DatabaseClient() as db:
        return db.list_watchlist_items()


@st.cache_data(ttl=30, show_spinner=False)
def load_account_labels() -> dict[str, dict[str, Any]]:
    """Load all analyst verification labels ('bot'/'human') from Neon PostgreSQL."""
    with DatabaseClient() as db:
        return db.list_account_labels()


# ---------------------------------------------------------------------------
# DataFrames, Sorting & Export builders
# ---------------------------------------------------------------------------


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
            context_labels[ctx] = _extract_context_label(post)
        ch_label = _extract_yt_channel_label(post)
        if ch_label:
            yt_channels.add(ch_label)
            channel_to_contexts[ch_label].add(ctx)

    return context_labels, dict(channel_to_contexts), sorted(yt_channels)


def build_accounts_dataframe(
    accounts: Sequence[Mapping[str, Any]],
    posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]],
    context_labels: Mapping[str, str],
    suspicious_threshold: float = 50.0,
) -> pd.DataFrame:
    """Flatten account records with post/channel summaries (explicit schema for empty DB safety)."""
    rows: list[dict[str, Any]] = []
    for acc in accounts:
        aid = str(acc.get("account_id"))
        acc_posts = list(posts_by_account.get(aid, ()))
        ind = acc.get("indicators") or {}
        reasons = ind.get("reasons") or []
        signals = ind.get("signals") or []
        nlp = ind.get("nlp_summary") or {}

        susp_post_cnt = sum(
            1 for p in acc_posts if _is_post_suspicious(p, acc, score_threshold=suspicious_threshold)
        )
        ctx_names = sorted(
            {
                context_labels.get(str(p.get("target_context")), str(p.get("target_context")))
                for p in acc_posts
                if p.get("target_context")
            }
        )
        ch_names = sorted(
            {ch for p in acc_posts if (ch := _extract_yt_channel_label(p))}
        )
        latest_dt = max(
            (dt for p in acc_posts if (dt := _parse_dt(p.get("published_at"))) is not None),
            default=None,
        )
        top_3_indicators = " | ".join(
            f"{_humanize_signal(s.get('name'))} (+{s.get('weight')})"
            for s in sorted(signals, key=lambda x: -float(x.get("weight") or 0))[:3]
        ) or "Keine"
        iso2, _, country_name = extract_account_country(acc)
        country_display = f"{country_name} ({iso2})" if iso2 else "Unbekannt"

        rows.append(
            {
                "account_id": aid,
                "Plattform": acc.get("platform"),
                "Handle": acc.get("handle") or aid,
                "Anzeigename": acc.get("display_name") or "-",
                "Land": country_display,
                "_country_iso2": iso2 or "",
                "Bot-Score": round(float(acc.get("bot_score") or 0.0), 1),
                "Bot-Typ": acc.get("bot_type") or "Unauffällig",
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
                "Neueste Aktivität": _format_dt_short(latest_dt, empty="-"),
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
                "Dossier-Link": f"?dossier={quote(aid, safe='')}",
            }
        )

    columns = [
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
    return pd.DataFrame(rows, columns=columns)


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
) -> pd.DataFrame:
    """Build DataFrame of suspicious comments/posts with source links and concrete reasons."""
    rows: list[dict[str, Any]] = []
    for post in posts:
        aid = str(post.get("account_id") or "")
        acc = accounts_by_id.get(aid) or {}
        if not _is_post_suspicious(post, acc, score_threshold=score_threshold):
            continue

        ctx = str(post.get("target_context") or "")
        ch_label = _extract_yt_channel_label(post)
        ctx_label = context_labels.get(ctx, _extract_context_label(post))
        source_display = f"{ch_label} · {ctx_label}" if ch_label else ctx_label
        pub_dt = _parse_dt(post.get("published_at"))
        nlp = post.get("nlp_metrics") or {}
        beh = post.get("behavior_metrics") or {}
        chips = _build_post_suspicion_chips(post, acc)
        iso2, _, country_name = extract_account_country(acc)
        country_display = f"{country_name} ({iso2})" if iso2 else "Unbekannt"

        rows.append(
            {
                "post_id": str(post.get("post_id") or ""),
                "account_id": aid,
                "Plattform": post.get("platform"),
                "Autor": acc.get("handle") or aid,
                "Land": country_display,
                "Bot-Score": round(float(acc.get("bot_score") or 0.0), 1),
                "Bot-Typ": acc.get("bot_type") or "Unauffällig",
                "Quelle": source_display,
                "YouTube-Kanal": ch_label or "-",
                "Kontext": ctx_label,
                "Link": _extract_post_url(post) or "",
                "Text": str(post.get("text") or ""),
                "Verdachtsgrund": " + ".join(chips),
                "_chips": chips,
                "Veröffentlicht": _format_dt_short(pub_dt, empty="-"),
                "_published_ts": pub_dt.timestamp() if pub_dt else 0.0,
                "Likes": int(post.get("like_count") or 0),
                "cluster_id": post.get("cluster_id") or "-",
                "hashtag_similarity": nlp.get("target_hashtag_similarity"),
                "hashtag_heterogeneity": nlp.get("hashtag_heterogeneity"),
                "URLs": ", ".join(post.get("urls") or []),
                "Hashtags": ", ".join(f"#{h}" for h in (post.get("hashtags") or [])),
                "Sync-Burst": bool(beh.get("in_sync_burst", False)),
            }
        )

    columns = [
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
    return pd.DataFrame(rows, columns=columns)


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
    return json.dumps(payload, indent=2, ensure_ascii=False, default=_json_default).encode("utf-8")


# ---------------------------------------------------------------------------
# Interactive NetworkX + Plotly Graph Builder
# ---------------------------------------------------------------------------


def _radial_text_position(x: float, y: float) -> str:
    """Choose outward Plotly textposition based on polar angle around origin."""
    angle_deg = math.degrees(math.atan2(y, x))
    if -22.5 <= angle_deg < 22.5:
        return "middle right"
    if 22.5 <= angle_deg < 67.5:
        return "top right"
    if 67.5 <= angle_deg < 112.5:
        return "top center"
    if 112.5 <= angle_deg < 157.5:
        return "top left"
    if angle_deg >= 157.5 or angle_deg < -157.5:
        return "middle left"
    if -157.5 <= angle_deg < -112.5:
        return "bottom left"
    if -112.5 <= angle_deg < -67.5:
        return "bottom center"
    return "bottom right"


def build_campaign_network_figure(
    campaign: Mapping[str, Any],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaign_posts: Sequence[Mapping[str, Any]],
    *,
    burst_window_seconds: float = 60.0,
    edge_filter: str = "Alle",
    graph_title: Optional[str] = None,
) -> tuple[go.Figure, dict[str, int]]:
    """Construct an interactive dark-slate Plotly network graph with radial outward labels."""
    member_ids = list(campaign.get("account_ids") or [])
    patient_zero_id = str(campaign.get("patient_zero_account_id") or "")
    platform = str(campaign.get("platform") or "")

    graph = nx.Graph()
    posts_by_acc: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for post in campaign_posts:
        posts_by_acc[str(post["account_id"])].append(post)

    for aid in member_ids:
        acc = accounts_by_id.get(aid) or {}
        graph.add_node(
            aid,
            handle=str(acc.get("handle") or aid),
            bot_score=float(acc.get("bot_score") or 0.0),
            bot_type=str(acc.get("bot_type") or "Unauffällig"),
            post_count=len(posts_by_acc.get(aid, [])),
            is_patient_zero=(aid == patient_zero_id),
        )

    def add_edge(u: str, v: str, signal: str) -> None:
        if u == v or u not in graph or v not in graph:
            return
        if graph.has_edge(u, v):
            graph[u][v]["signals"].add(signal)
        else:
            graph.add_edge(u, v, signals={signal})

    by_cluster: dict[str, set[str]] = defaultdict(set)
    by_narrative: dict[str, set[str]] = defaultdict(set)
    for post in campaign_posts:
        cid = post.get("cluster_id")
        if cid:
            by_cluster[str(cid)].add(str(post["account_id"]))
        nid = (post.get("nlp_metrics") or {}).get("narrative_cluster_id")
        if nid:
            by_narrative[str(nid)].add(str(post["account_id"]))
    for members in by_cluster.values():
        for u, v in itertools.combinations(sorted(members), 2):
            add_edge(u, v, "shared_text_cluster")
    for members in by_narrative.values():
        if len(members) >= 3:
            for u, v in itertools.combinations(sorted(members), 2):
                add_edge(u, v, "narrative_cluster")

    if str(campaign.get("target_context") or "").startswith("cross_target:"):
        targets_by_acc: dict[str, set[str]] = defaultdict(set)
        for post in campaign_posts:
            tctx = str(post.get("target_context") or "")
            if tctx:
                targets_by_acc[str(post["account_id"])].add(tctx)
        for u, v in itertools.combinations(sorted(member_ids), 2):
            if len(targets_by_acc.get(u, set()) & targets_by_acc.get(v, set())) >= 2:
                add_edge(u, v, "cross_target_coactivity")

    timed = []
    for post in campaign_posts:
        dt = _parse_dt(post.get("published_at"))
        if dt is not None:
            timed.append((dt, post))
    timed.sort(key=lambda item: item[0])

    for i, (dt_i, post_i) in enumerate(timed):
        aid_i = str(post_i["account_id"])
        tags_i = {str(t).lower() for t in (post_i.get("hashtags") or [])}
        beh_i = post_i.get("behavior_metrics") or {}
        for j in range(i + 1, len(timed)):
            dt_j, post_j = timed[j]
            if (dt_j - dt_i).total_seconds() > burst_window_seconds:
                break
            aid_j = str(post_j["account_id"])
            if aid_i == aid_j:
                continue
            tags_j = {str(t).lower() for t in (post_j.get("hashtags") or [])}
            beh_j = post_j.get("behavior_metrics") or {}
            if len(tags_i & tags_j) >= 2 or (
                beh_i.get("has_suspicious_url") and beh_j.get("has_suspicious_url")
            ):
                add_edge(aid_i, aid_j, "sync_burst")

    if platform in ("youtube", "reddit"):
        reply_sig = "youtube_reply_chain" if platform == "youtube" else "reddit_reply_chain"
        by_parent: dict[str, set[str]] = defaultdict(set)
        for post in campaign_posts:
            parent_id = post.get("parent_post_id")
            if post.get("is_reply") and parent_id:
                by_parent[str(parent_id)].add(str(post["account_id"]))
        for members in by_parent.values():
            for u, v in itertools.combinations(sorted(members), 2):
                add_edge(u, v, reply_sig)

    n_nodes = graph.number_of_nodes()
    density = nx.density(graph) if n_nodes > 1 else 0.0
    if n_nodes <= 1:
        pos = {aid: (0.0, 0.0) for aid in graph.nodes()}
    elif density >= 0.65 or n_nodes <= 12:
        pos = nx.circular_layout(graph, scale=1.0)
    else:
        pos = nx.spring_layout(graph, seed=42, k=1.25, scale=1.0)

    filter_to_signal: dict[str, Optional[str]] = {
        "Alle": None,
        "Text-Cluster": "shared_text_cluster",
        "Narrativ-Cluster": "narrative_cluster",
        "Ko-Aktivität": "cross_target_coactivity",
        "Sync-Burst": "sync_burst",
        "YouTube-Antwortkette": "youtube_reply_chain",
        "Reddit-Antwortkette": "reddit_reply_chain",
    }
    allowed_sig = filter_to_signal.get(edge_filter)

    edge_traces: list[go.Scatter] = []
    edge_counts: Counter[str] = Counter()

    # Slight perpendicular offset when dual signals share the exact same edge (e.g. density 1.00)
    sig_offset_map = {
        "shared_text_cluster": -0.018,
        "narrative_cluster": -0.028,
        "cross_target_coactivity": 0.028,
        "sync_burst": 0.018,
        "youtube_reply_chain": 0.0,
        "reddit_reply_chain": 0.0,
    }

    for sig_type, (color, label, dash_style) in EDGE_TYPE_STYLE.items():
        edge_x: list[Optional[float]] = []
        edge_y: list[Optional[float]] = []
        for u, v, edata in graph.edges(data=True):
            sigs = edata.get("signals", ())
            if sig_type in sigs:
                edge_counts[sig_type] += 1
                if allowed_sig is not None and sig_type != allowed_sig:
                    continue
                x0, y0 = pos[u]
                x1, y1 = pos[v]
                if allowed_sig is None and len(sigs) > 1:
                    dx, dy = x1 - x0, y1 - y0
                    length = math.hypot(dx, dy) or 1.0
                    off = sig_offset_map.get(sig_type, 0.0)
                    ox, oy = -dy / length * off, dx / length * off
                    x0, y0, x1, y1 = x0 + ox, y0 + oy, x1 + ox, y1 + oy
                edge_x.extend([x0, x1, None])
                edge_y.extend([y0, y1, None])
        if edge_x:
            edge_traces.append(
                go.Scatter(
                    x=edge_x,
                    y=edge_y,
                    mode="lines",
                    name=label,
                    line={"width": 2.2 if dash_style == "solid" else 2.4, "color": color, "dash": dash_style},
                    opacity=0.68 if dash_style == "solid" else 0.85,
                    hoverinfo="none",
                )
            )

    regular_x, regular_y, regular_hover, regular_size, regular_color = [], [], [], [], []
    pz_x, pz_y, pz_hover = [], [], []
    label_traces: list[go.Scatter] = []

    # Group radial outward labels by textposition so every handle sits cleanly outside the ring
    labels_by_pos: dict[str, tuple[list[float], list[float], list[str], list[str]]] = defaultdict(
        lambda: ([], [], [], [])
    )

    for aid, ndata in graph.nodes(data=True):
        x, y = float(pos[aid][0]), float(pos[aid][1])
        earliest = min(
            (_parse_dt(p.get("published_at")) for p in posts_by_acc.get(aid, []) if _parse_dt(p.get("published_at"))),
            default=None,
        )
        earliest_str = earliest.strftime("%d.%m.%Y, %H:%M:%S UTC") if earliest else "-"
        degree = graph.degree(aid)
        hover_html = (
            f"<b>{ndata['handle']}</b>"
            f"{' (PATIENT ZERO)' if ndata['is_patient_zero'] else ''}<br>"
            f"Account-ID: {aid}<br>"
            f"Bot-Score: <b>{ndata['bot_score']:.1f}</b> ({ndata['bot_type']})<br>"
            f"Posts in Kampagne: {ndata['post_count']} | Verbindungen: {degree}<br>"
            f"Erster Post: {earliest_str}"
        )

        # Place label radially outward beyond node marker
        dist = math.hypot(x, y)
        if dist > 1e-6:
            lx, ly = x * 1.15, y * 1.15
            tpos = _radial_text_position(x, y)
        else:
            lx, ly = 0.0, 0.16
            tpos = "top center"

        if ndata["is_patient_zero"]:
            pz_x.append(x)
            pz_y.append(y)
            pz_hover.append(hover_html)
            bx, by, bt, bc = labels_by_pos[tpos]
            bx.append(lx)
            by.append(ly)
            bt.append(f"★ {ndata['handle']}")
            bc.append("#FACC15")
        else:
            regular_x.append(x)
            regular_y.append(y)
            regular_hover.append(hover_html)
            regular_size.append(22 + min(14, ndata["post_count"] * 3))
            regular_color.append(ndata["bot_score"])
            bx, by, bt, bc = labels_by_pos[tpos]
            bx.append(lx)
            by.append(ly)
            bt.append(ndata["handle"])
            bc.append("#E2E8F0")

    for tpos, (bx, by, bt, bc) in labels_by_pos.items():
        label_traces.append(
            go.Scatter(
                x=bx,
                y=by,
                mode="text",
                text=bt,
                textposition=tpos,
                textfont={"color": bc, "size": 11.5, "family": "JetBrains Mono, monospace"},
                hoverinfo="skip",
                showlegend=False,
            )
        )

    traces: list[go.Scatter] = list(edge_traces)

    if regular_x:
        traces.append(
            go.Scatter(
                x=regular_x,
                y=regular_y,
                mode="markers",
                name="Kampagnen-Accounts",
                hovertext=regular_hover,
                hoverinfo="text",
                marker={
                    "size": regular_size,
                    "color": regular_color,
                    "colorscale": [
                        [0.0, "#14B8A6"],
                        [0.45, "#F59E0B"],
                        [0.75, "#EF4444"],
                        [1.0, "#DC2626"],
                    ],
                    "cmin": 0,
                    "cmax": 100,
                    "showscale": True,
                    "colorbar": {"title": "Score", "thickness": 11, "len": 0.72},
                    "line": {"width": 1.8, "color": "#090E1A"},
                },
            )
        )

    if pz_x:
        traces.append(
            go.Scatter(
                x=pz_x,
                y=pz_y,
                mode="markers",
                name="Patient Zero",
                hovertext=pz_hover,
                hoverinfo="text",
                marker={
                    "symbol": "star",
                    "size": 34,
                    "color": PALETTE["gold"],
                    "line": {"width": 2, "color": "#090E1A"},
                },
            )
        )

    traces.extend(label_traces)

    fig = go.Figure(data=traces)
    title_str = graph_title or f"Koordinations-Netzwerk · {campaign.get('campaign_id')}"
    apply_plotly_theme(fig, height=540, title=title_str)
    fig.update_layout(
        showlegend=True,
        hovermode="closest",
        xaxis={
            "showgrid": False,
            "zeroline": False,
            "showticklabels": False,
            "range": [-1.62, 1.62],
        },
        yaxis={
            "showgrid": False,
            "zeroline": False,
            "showticklabels": False,
            "range": [-1.42, 1.42],
            "scaleanchor": "x",
            "scaleratio": 1,
        },
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.08, "xanchor": "left", "x": 0},
        margin={"t": 46, "b": 38, "l": 12, "r": 12},
    )
    return fig, dict(edge_counts)


# ---------------------------------------------------------------------------
# Subprocess Pipeline Runners (UTF-8 safe on Windows & Linux)
# ---------------------------------------------------------------------------


def _render_x_source_status() -> str:
    """Build a compact HTML status line showing which X data source is active (no Playwright import)."""
    try:
        status = resolve_x_source()
    except ValueError as exc:
        color, label, reason = "#EF4444", "Ungültige Konfiguration", str(exc)
    else:
        color = {"api": "#14B8A6", "playwright": "#38BDF8", "sample": "#F59E0B"}.get(status.resolved, "#64748B")
        label = status.label
        reason = status.reason
        if status.resolved == "playwright" and not status.has_session:
            color, reason = "#EF4444", "keine Session-Datei – `python main.py x-login` ausführen"
        elif status.resolved == "sample" and status.requested == "auto":
            reason = "Demo-Daten · für echte Daten `python main.py x-login` oder X_BEARER_TOKEN"
    return (
        "<div style='height: 36px; display:flex; align-items:center; gap:8px; font-size:0.78rem; color:#94A3B8;'>"
        f"<span style='color:{color}; font-size:0.9rem;'>●</span>"
        f"<span><b style='color:#E2E8F0;'>X-Datenquelle: {html.escape(label)}</b>"
        f" <span style='color:#64748B;'>· {html.escape(reason)}</span></span></div>"
    )


def _render_reddit_source_status() -> str:
    """Build a compact HTML status line showing the active Reddit source (no praw import)."""
    try:
        status = resolve_reddit_source()
    except ValueError as exc:
        color, label, reason = "#EF4444", "Ungültige Konfiguration", str(exc)
    else:
        color = {"api": "#14B8A6", "arctic_shift": "#38BDF8", "sample": "#F59E0B"}.get(
            status.resolved, "#64748B"
        )
        label, reason = status.label, status.reason
    return (
        "<div style='height: 36px; display:flex; align-items:center; gap:8px; font-size:0.78rem; color:#94A3B8;'>"
        f"<span style='color:{color}; font-size:0.9rem;'>●</span>"
        f"<span><b style='color:#E2E8F0;'>Reddit-Quelle: {html.escape(label)}</b>"
        f" <span style='color:#64748B;'>· {html.escape(reason)}</span></span></div>"
    )


def _run_cli(args: Sequence[str]) -> tuple[bool, str]:
    """Execute a CLI command in an isolated subprocess under PROJECT_ROOT with UTF-8 stdio."""
    cmd = [sys.executable, "main.py", *args]
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.run(
        cmd,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    log = f"$ {' '.join(cmd)}\n{proc.stdout}\n{proc.stderr}".strip()
    return proc.returncode == 0, log


def run_live_pipeline(
    platform: str,
    target: str,
    max_items: int,
    max_videos: int = 3,
    exclude_shorts: bool = False,
) -> tuple[bool, str]:
    """Run collector + analyze pipeline in isolated subprocesses and return (ok, combined_log)."""
    cleaned_target = target.strip()
    logs: list[str] = []

    if platform == "youtube":
        kind, value = parse_youtube_target(cleaned_target)
        if kind == "video_id":
            ok_fetch, log_fetch = _run_cli(
                ["fetch-youtube", "--video-id", value, "--max", str(max_items)]
            )
            logs.append(log_fetch)
            if not ok_fetch:
                return False, "\n\n".join(logs)

            raw_file = RAW_DATA_DIR / f"youtube_{value}.json"
            ok_ana, log_ana = _run_cli(["analyze", "--input", str(raw_file)])
            logs.append(log_ana)
            return ok_ana, "\n\n".join(logs)

        ch_args = [
            "fetch-youtube",
            "--channel",
            cleaned_target,
            "--videos",
            str(max_videos),
            "--max",
            str(max_items),
        ]
        if exclude_shorts:
            ch_args.append("--exclude-shorts")
        ok_ch, log_ch = _run_cli(ch_args)
        logs.append(log_ch)
        return ok_ch, "\n\n".join(logs)

    if platform == "reddit":
        kind, value = parse_reddit_target(cleaned_target)
        if kind == "subreddit":
            rd_args = [
                "fetch-reddit",
                "--subreddit",
                value,
                "--posts",
                str(max_videos),
                "--max",
                str(max_items),
            ]
            raw_file = RAW_DATA_DIR / f"reddit_sub_{_safe_filename_tag(value)}.json"
        else:
            rd_args = [
                "fetch-reddit",
                "--post",
                value,
                "--max",
                str(max_items),
            ]
            raw_file = RAW_DATA_DIR / f"reddit_post_{_safe_filename_tag(value)}.json"
        ok_fetch, log_fetch = _run_cli(rd_args)
        logs.append(log_fetch)
        if not ok_fetch:
            return False, "\n\n".join(logs)
        ok_ana, log_ana = _run_cli(["analyze", "--input", str(raw_file)])
        logs.append(log_ana)
        return ok_ana, "\n\n".join(logs)

    clean_tag = cleaned_target.lstrip("#").strip()
    ok_fetch, log_fetch = _run_cli(
        ["fetch-x", "--hashtag", clean_tag, "--max", str(max_items)]
    )
    logs.append(log_fetch)
    if not ok_fetch:
        return False, "\n\n".join(logs)

    raw_file = RAW_DATA_DIR / f"x_{_safe_filename_tag(clean_tag)}.json"
    ok_ana, log_ana = _run_cli(["analyze", "--input", str(raw_file)])
    logs.append(log_ana)
    return ok_ana, "\n\n".join(logs)


# ---------------------------------------------------------------------------
# Workspace Renderers
# ---------------------------------------------------------------------------


def _render_account_dossier(
    acc: Mapping[str, Any],
    account_posts: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
    account_labels: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> None:
    """Render the Explainable AI Account Dossier (used inline in Master-Detail view)."""
    aid = str(acc["account_id"])
    ind = acc.get("indicators") or {}
    signals = ind.get("signals") or []
    reasons = ind.get("reasons") or []
    nlp_summary = ind.get("nlp_summary") or {}
    beh_summary = ind.get("behavior_summary") or {}
    ml_meta = ind.get("ml_calibrator") or {}
    profile_meta = acc.get("profile_metadata") or {}
    score = float(acc.get("bot_score") or 0.0)
    plat = str(acc.get("platform") or "")
    handle_str = str(acc.get("handle") or aid)
    labels_map = account_labels or {}
    current_label_row = labels_map.get(aid)
    current_label = str(current_label_row.get("label") or "").lower() if current_label_row else ""
    total_bot_labels = sum(1 for v in labels_map.values() if str(v.get("label") or "").lower() == "bot")
    total_human_labels = sum(1 for v in labels_map.values() if str(v.get("label") or "").lower() == "human")

    iso2, _, country_name = extract_account_country(acc)
    if iso2:
        country_badge = f'<span class="bd-geo-badge">{html.escape(f"{country_name} ({iso2})")}</span>'
    elif plat == "reddit":
        country_badge = (
            '<span class="bd-geo-badge">Subreddit-Mod</span>'
            if profile_meta.get("is_mod")
            else '<span class="bd-geo-badge">Reddit (kein Länderfeld)</span>'
        )
    else:
        country_badge = '<span class="bd-geo-badge">Land: Unbekannt</span>'

    if current_label == "bot":
        analyst_pill = '<span class="bd-sev bd-sev-crit">ANALYST: BOT</span>'
    elif current_label == "human":
        analyst_pill = '<span class="bd-sev bd-sev-safe">ANALYST: MENSCH</span>'
    else:
        analyst_pill = ""

    profile_url: Optional[str] = None
    if plat == "reddit":
        uname = re.sub(r"^u/", "", handle_str.strip(), flags=re.IGNORECASE)
        if uname and uname not in ("[deleted]", "AutoModerator"):
            profile_url = f"https://www.reddit.com/u/{quote(uname, safe='')}"
    elif plat == "x":
        uname = handle_str.lstrip("@").strip()
        if uname:
            profile_url = f"https://x.com/{quote(uname, safe='')}"
    elif plat == "youtube":
        plat_uid = str(acc.get("platform_account_id") or "").strip()
        if handle_str.startswith("@"):
            profile_url = f"https://www.youtube.com/{quote(handle_str, safe='@')}"
        elif plat_uid.startswith("UC"):
            profile_url = f"https://www.youtube.com/channel/{quote(plat_uid, safe='')}"

    profile_link_html = (
        f' · <a class="bd-ev-link" href="{html.escape(profile_url, quote=True)}" target="_blank" rel="noopener noreferrer">Profil öffnen ↗</a>'
        if profile_url
        else ""
    )
    created_fmt = _format_dt_short(acc.get("account_created_at"), empty="-")
    display_name_str = str(acc.get("display_name") or "")
    display_name_html = (
        f'<span style="color:#94A3B8;">{html.escape(display_name_str)}</span>'
        if display_name_str and display_name_str != handle_str
        else ""
    )

    render_html(
        f"""
        <div class="bd-panel" style="margin-top: 0.45rem;">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.65rem;">
                <div>
                    <div style="display:flex; align-items:center; flex-wrap:wrap; gap:0.5rem;">
                        {render_platform_tag(plat)}
                        <span class="mono" style="font-size:1.15rem; font-weight:700; color:#F8FAFC;">
                            {html.escape(handle_str)}
                        </span>
                        {display_name_html}
                        {country_badge}
                        {analyst_pill}
                    </div>
                    <div class="mono" style="font-size:0.75rem; color:#94A3B8; margin-top:0.28rem;">
                        ID: {html.escape(aid)} · Aktiv seit: {html.escape(created_fmt)}{profile_link_html}
                    </div>
                </div>
                <div style="display:flex; align-items:center; gap:0.55rem;">
                    {render_severity_pill(score)}
                    <span style="color:#CBD5E1; font-weight:600; font-size:0.88rem;">{html.escape(str(acc.get('bot_type') or 'Unauffällig'))}</span>
                </div>
            </div>
        </div>
        """
    )

    age_val = acc.get("account_age_days")
    if plat == "x":
        extra_kpis = [
            {"label": "Follower / Following", "value": f"{acc.get('followers_count') or 0} / {acc.get('following_count') or 0}", "sub": "X-Netzwerkverhältnis", "accent": PALETTE["cyan"]},
            {"label": "Tweets / Default-Avatar", "value": f"{acc.get('media_count') or 0} / {'Ja' if acc.get('is_default_avatar') else 'Nein'}", "sub": "Profilstatus", "accent": PALETTE["warning"] if acc.get("is_default_avatar") else PALETTE["safe"]},
        ]
    elif plat == "reddit":
        total_k = profile_meta.get("total_karma", acc.get("followers_count"))
        link_k = profile_meta.get("link_karma")
        comm_k = profile_meta.get("comment_karma")
        karma_val = f"{int(total_k):,}".replace(",", ".") if total_k is not None else "-"
        karma_sub = (
            f"Link: {link_k} · Komm.: {comm_k}"
            if (link_k is not None or comm_k is not None)
            else "Kein Archiv-Karma hinterlegt"
        )
        num_p = profile_meta.get("num_posts")
        num_c = profile_meta.get("num_comments")
        if num_p is not None or num_c is not None:
            hist_val = f"{num_p or 0} / {num_c or 0}"
            hist_sub = "Archiv: Posts / Kommentare"
        else:
            hist_val = "Ja" if acc.get("is_default_avatar") else "Nein"
            hist_sub = "Default-Snoo-Avatar"
        extra_kpis = [
            {"label": "Reddit-Karma", "value": karma_val, "sub": karma_sub, "accent": PALETTE["cyan"]},
            {"label": "Archiv-Aktivität" if (num_p is not None or num_c is not None) else "Default-Avatar", "value": hist_val, "sub": hist_sub, "accent": PALETTE["warning"] if acc.get("is_default_avatar") else PALETTE["safe"]},
        ]
    else:
        subs_str = "Versteckt" if acc.get("hidden_subscribers") else str(acc.get("followers_count") or 0)
        extra_kpis = [
            {"label": "Abonnenten", "value": subs_str, "sub": "YouTube-Kanal", "accent": PALETTE["cyan"]},
            {"label": "Eigene Videos", "value": str(acc.get("media_count") if acc.get("media_count") is not None else "-"), "sub": "Uploads auf Kanal", "accent": PALETTE["primary"]},
        ]

    render_kpi_cards(
        [
            {"label": "Bot-Score", "value": f"{score:.1f}", "sub": f"Roh-Score: {float(ind.get('raw_score') or score):.1f}", "accent": risk_color(score)},
            {"label": "Account-Alter", "value": f"{age_val:.1f}d" if age_val is not None else "-", "sub": f"Starke Signale: {int(ind.get('strong_signal_count') or 0)}", "accent": PALETTE["primary"]},
            *extra_kpis,
        ]
    )

    # --- Compact ML, Entropy & Co-Activity Telemetry Strip ---
    anom_score = ml_meta.get("anomaly_score")
    anom_val = f"{float(anom_score):.1f} / 100" if anom_score is not None else "Noch nicht kalibriert"
    anom_color = PALETTE["critical"] if ml_meta.get("is_anomaly") else ("#E2E8F0" if anom_score is not None else "#64748B")
    anom_sub = (
        f"Ausreißer (Kohorte: {int(ml_meta.get('cohort_size') or 0)})"
        if ml_meta.get("is_anomaly")
        else (f"Unauffällig (Kohorte: {int(ml_meta.get('cohort_size') or 0)})" if anom_score is not None else "Unter «Scans & Watchlist» kalibrierbar")
    )

    if ml_meta.get("active_learning_active") and ml_meta.get("ml_bot_probability") is not None:
        al_prob = float(ml_meta["ml_bot_probability"])
        al_weight = float(ml_meta.get("blend_weight") or 0.0)
        al_val = f"{al_prob:.1f}% Bot"
        al_color = risk_color(al_prob)
        top_factors = ml_meta.get("top_ml_factors") or []
        fac_txt = ", ".join(
            f"{f.get('label')} ({float(f.get('contribution') or 0):+.2f})" for f in top_factors[:2]
        )
        al_sub = f"Gewicht {al_weight:.0%}" + (f" · {fac_txt}" if fac_txt else "")
    else:
        al_val = f"{total_bot_labels}/6 Bot · {total_human_labels}/6 Mensch"
        al_color = "#94A3B8"
        al_sub = "Active Learning startet ab 6 Bot & 6 Mensch"

    h_ent = beh_summary.get("hourly_entropy")
    sleep_h = beh_summary.get("max_sleep_gap_hours")
    ent_val = f"{float(h_ent):.2f}" if h_ent is not None else "-"
    sleep_val = f"{int(sleep_h)}h" if sleep_h is not None else "-"
    ent_color = PALETTE["critical"] if beh_summary.get("no_sleep_window_24h") else "#E2E8F0"
    ent_sub = "24/7-Anomalie!" if beh_summary.get("no_sleep_window_24h") else "Stunden-Entropie & längste Pause"

    co_peers = int(beh_summary.get("coactivity_peer_count") or 0)
    co_targets = int(beh_summary.get("coactivity_shared_targets") or 0)
    cv_val = beh_summary.get("inter_arrival_cv")
    co_val = f"{co_peers} Peers ({co_targets} Ziele)" if co_peers > 0 else "Keine"
    co_color = PALETTE["warning"] if (beh_summary.get("in_cross_target_coactivity") or beh_summary.get("regular_posting_cadence")) else "#E2E8F0"
    co_sub = (
        f"Taktung CV: {float(cv_val):.2f}" + (" (Bot-Takt!)" if beh_summary.get("regular_posting_cadence") else "")
        if cv_val is not None
        else "Zielübergreifende Ko-Aktivität"
    )

    render_html(
        f"""
        <div class="bd-panel" style="padding: 0.72rem 1rem; margin-bottom: 0.75rem;">
            <div style="display:grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.75rem;">
                <div>
                    <div class="bd-mini-k">IsolationForest Anomalie</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{anom_color}; margin-top:0.15rem;">{html.escape(anom_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8;">{html.escape(anom_sub)}</div>
                </div>
                <div>
                    <div class="bd-mini-k">Active Learning (ML)</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{al_color}; margin-top:0.15rem;">{html.escape(al_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="{html.escape(al_sub)}">{html.escape(al_sub)}</div>
                </div>
                <div>
                    <div class="bd-mini-k">Entropie / Schlafpause</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{ent_color}; margin-top:0.15rem;">{html.escape(ent_val)} / {html.escape(sleep_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8;">{html.escape(ent_sub)}</div>
                </div>
                <div>
                    <div class="bd-mini-k">Ko-Aktivität / Taktung</div>
                    <div class="mono" style="font-size:0.92rem; font-weight:700; color:{co_color}; margin-top:0.15rem;">{html.escape(co_val)}</div>
                    <div style="font-size:0.72rem; color:#94A3B8;">{html.escape(co_sub)}</div>
                </div>
            </div>
        </div>
        """
    )

    # --- Human-in-the-Loop Analyst Verification Bar ---
    with st.container(border=True):
        fb_info, fb_bot, fb_hum, fb_clr = st.columns([2.7, 1.25, 1.25, 1.1])
        with fb_info:
            if current_label:
                lbl_ts = _format_dt_short((current_label_row or {}).get("labeled_at"), empty="-")
                lbl_word = "BOT" if current_label == "bot" else "MENSCH"
                st.markdown(
                    f"**Human-in-the-Loop Bewertung:** Aktuell als **{lbl_word}** verifiziert (`{lbl_ts}`) · "
                    f"Bestand: `{total_bot_labels}` Bot / `{total_human_labels}` Mensch"
                )
            else:
                st.markdown(
                    f"**Human-in-the-Loop Bewertung:** Noch unbewertet · "
                    f"Bestand: `{total_bot_labels}/6` Bot · `{total_human_labels}/6` Mensch für Active Learning"
                )
        with fb_bot:
            if st.button(
                "Als Bot bestätigen",
                key=f"lbl_bot_{aid}",
                type="primary" if current_label != "bot" else "secondary",
                width="stretch",
            ):
                with DatabaseClient() as db:
                    db.set_account_label(account_id=aid, platform=plat, label="bot")
                st.cache_data.clear()
                st.rerun()
        with fb_hum:
            if st.button(
                "Als Mensch markieren",
                key=f"lbl_hum_{aid}",
                type="secondary",
                width="stretch",
            ):
                with DatabaseClient() as db:
                    db.set_account_label(account_id=aid, platform=plat, label="human")
                st.cache_data.clear()
                st.rerun()
        with fb_clr:
            if st.button(
                "Label entfernen",
                key=f"lbl_del_{aid}",
                disabled=not bool(current_label),
                width="stretch",
            ):
                with DatabaseClient() as db:
                    db.delete_account_label(account_id=aid)
                st.cache_data.clear()
                st.rerun()

    col_xai, col_24h = st.columns([3, 2])
    with col_xai:
        fp_cap = bool(ind.get("false_positive_cap_applied"))
        organic_damp = bool(ind.get("established_organic_dampening"))
        render_section_header(
            "Explainable AI — Indikator-Aufschlüsselung",
            subtitle=f"False-Positive-Deckel: {'Aktiv' if fp_cap else 'Inaktiv'} · Etablierter-Account-Dämpfung: {'Aktiv' if organic_damp else 'Inaktiv'}",
            badge=f"{len(signals)} Signale",
        )
        if signals:
            sig_df = pd.DataFrame(signals)
            sig_df["Signal"] = sig_df["name"].map(_humanize_signal)
            sig_df["Typ"] = sig_df["strong"].map({True: "Stark", False: "Schwach"})
            has_multiple_types = sig_df["Typ"].nunique() > 1

            fig_sig = px.bar(
                sig_df,
                x="weight",
                y="Signal",
                color="Typ",
                orientation="h",
                text="weight",
                color_discrete_map={"Stark": PALETTE["critical"], "Schwach": "#64748B"},
            )
            apply_plotly_theme(fig_sig, height=max(230, 38 * len(sig_df) + 70), title="Gewichtung pro Signal")
            fig_sig.update_layout(
                xaxis_title="Punkte",
                yaxis_title="",
                yaxis={"categoryorder": "total ascending"},
                showlegend=has_multiple_types,
                legend={
                    "orientation": "h",
                    "yanchor": "bottom",
                    "y": 1.02,
                    "xanchor": "right",
                    "x": 1.0,
                    "title_text": "",
                },
            )
            st.plotly_chart(fig_sig, width="stretch", config=PLOTLY_CONFIG)

            st.dataframe(
                sig_df[["Signal", "weight", "Typ", "reason"]].rename(
                    columns={"weight": "Gewicht", "reason": "Begründung"}
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.success("Keine verdächtigen Bot-Signale für diesen Account ausgelöst.")

        with st.expander("Roh-Indikatoren & Profil-Metadaten (JSON)"):
            for r in reasons:
                st.markdown(f"- {r}")
            st.json({"indicators": ind, "profile_metadata": profile_meta})

    with col_24h:
        render_section_header(
            "24h-Aktivitätsprofil (UTC)",
            subtitle="Zeitliche Verteilung aller erfassten Beiträge (00–23 Uhr UTC).",
            badge=f"{len(account_posts)} Posts",
        )
        hour_counts = Counter(
            dt.hour for p in account_posts if (dt := _parse_dt(p.get("published_at"))) is not None
        )
        total_timed = sum(hour_counts.values())
        if total_timed >= 2:
            peak_hour, peak_cnt = hour_counts.most_common(1)[0]
            peak_pct = peak_cnt / total_timed * 100.0
            if peak_pct > 70.0:
                render_html(
                    f'<div class="bd-burst-badge">⚡ Burst: {peak_pct:.0f} % Aktivität in 1 Stunde ({peak_hour:02d}:00 UTC)</div>'
                )

        all_hours = [f"{h:02d}" for h in range(24)]
        hours_df = pd.DataFrame(
            {
                "Stunde": all_hours,
                "Posts": [hour_counts.get(h, 0) for h in range(24)],
            }
        )
        fig_24h = px.bar(hours_df, x="Stunde", y="Posts", color_discrete_sequence=[PALETTE["cyan"]])
        apply_plotly_theme(fig_24h, height=295, title="Posting-Uhrzeiten (00–23 UTC)")
        fig_24h.update_layout(
            xaxis={
                "type": "category",
                "categoryorder": "array",
                "categoryarray": all_hours,
                "dtick": 2,
                "title": "Stunde (UTC)",
            },
            yaxis={"title": "Posts", "dtick": 1 if max(hours_df["Posts"].max(), 1) <= 10 else None},
        )
        st.plotly_chart(fig_24h, width="stretch", config=PLOTLY_CONFIG)

        if nlp_summary:
            with st.expander("NLP-Zusammenfassung", expanded=True):
                st.json(nlp_summary)

    render_section_header(
        "Zugehörige Posts & Kommentare",
        subtitle="Alle erfassten Beiträge dieses Accounts inkl. Cluster- und Signal-Metriken.",
        badge=f"{len(account_posts)} Einträge",
    )
    if not account_posts:
        st.info("Keine Posts für diesen Account vorhanden.")
    else:
        post_rows = []
        for p in account_posts:
            nlp_m = p.get("nlp_metrics") or {}
            beh_m = p.get("behavior_metrics") or {}
            ctx = str(p.get("target_context") or "")
            post_rows.append(
                {
                    "Veröffentlicht": _format_dt_short(p.get("published_at"), empty="-"),
                    "Quelle": context_labels.get(ctx, _extract_context_label(p)),
                    "Antwort": bool(p.get("is_reply", False)),
                    "Text": p.get("text") or "",
                    "cluster_id": p.get("cluster_id") or "-",
                    "hashtag_similarity": nlp_m.get("target_hashtag_similarity"),
                    "hashtag_heterogeneity": nlp_m.get("hashtag_heterogeneity"),
                    "Sync-Burst": bool(beh_m.get("in_sync_burst", False)),
                    "Likes": int(p.get("like_count") or 0),
                    "Link": _extract_post_url(p) or "",
                }
            )
        st.dataframe(
            pd.DataFrame(post_rows),
            width="stretch",
            hide_index=True,
            column_config={"Link": st.column_config.LinkColumn("Quelle", display_text="Öffnen ↗")},
        )


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------


def main() -> None:
    """Render the executive 5-workspace botdetec Threat-Intelligence Dashboard."""
    st.set_page_config(
        page_title="Bot Detector — DETECT • ANALYZE • OSINT",
        page_icon=str(FAVICON_PATH) if FAVICON_PATH.exists() else "🛡️",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_css()

    # Load cached data from Neon PostgreSQL (zero ML imports!)
    try:
        all_accounts = load_all_accounts()
        all_posts = load_all_posts()
        all_campaigns = load_all_campaigns()
        watchlist_items = load_watchlist_items()
        account_labels = load_account_labels()
    except Exception as exc:
        st.error(
            f"Verbindung zur Neon-Datenbank fehlgeschlagen: {exc}\n\n"
            "Prüfe `DATABASE_URL` in `.env`."
        )
        return

    accounts_by_id: dict[str, dict[str, Any]] = {str(a["account_id"]): a for a in all_accounts}
    posts_by_account_all: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in all_posts:
        posts_by_account_all[str(p["account_id"])].append(p)

    context_labels, channel_to_contexts, yt_channel_options = build_context_catalog(all_posts)
    available_bot_types = sorted(
        {str(a.get("bot_type") or "Unauffällig") for a in all_accounts}
        | set(BOT_TYPE_COLORS.keys())
    )

    # Programmatic view navigation + ?dossier= query-param deep link
    if "active_view" not in st.session_state:
        st.session_state["active_view"] = VIEW_OVERVIEW

    qp_dossier = st.query_params.get("dossier")
    if qp_dossier and qp_dossier in accounts_by_id and st.session_state.get("_last_qp_dossier") != qp_dossier:
        st.session_state["dossier_account_id"] = qp_dossier
        st.session_state["active_view"] = VIEW_INVESTIGATION
        st.session_state["investigation_mode"] = "Verdächtige Accounts & Dossier"
        st.session_state["_last_qp_dossier"] = qp_dossier

    # --- Slim Executive Sidebar: Brand, Navigation, Collapsed Watchlist & Clean Filters ---
    total_high_risk_all = sum(1 for a in all_accounts if float(a.get("bot_score") or 0.0) >= 70.0)
    active_wl_count = sum(1 for w in watchlist_items if w.get("is_active"))
    logo_uri = get_logo_data_uri()
    sb_logo_html = (
        f'<img src="{logo_uri}" class="bd-brand-logo" alt="Bot Detector Logo" />'
        if logo_uri
        else ""
    )

    with st.sidebar:
        render_html(
            f"""
            <div class="bd-brand">
                <div class="bd-brand-row">
                    {sb_logo_html}
                    <div>
                        <div class="bd-brand-title">BOT DETECTOR</div>
                        <div class="bd-brand-tagline">DETECT • ANALYZE • OSINT</div>
                    </div>
                </div>
                <div class="bd-brand-sub">
                    <span class="bd-dot"></span>
                    Neon live · {len(all_accounts)} Acc · {len(all_posts)} Posts
                </div>
            </div>
            """
        )

        st.caption("ARBEITSBEREICHE")
        nav_labels = {
            VIEW_OVERVIEW: "Lagebild & Weltkarte",
            VIEW_COMPARE: f"Vergleich ({len(context_labels)} Ziele)",
            VIEW_INVESTIGATION: f"Ermittlung ({total_high_risk_all} krit.)",
            VIEW_CAMPAIGNS: f"Kampagnen ({len(all_campaigns)})",
            VIEW_SOURCES: f"Scans & Watchlist ({active_wl_count})",
        }
        selected_view = st.radio(
            "Navigation",
            options=ALL_VIEWS,
            index=ALL_VIEWS.index(st.session_state["active_view"])
            if st.session_state["active_view"] in ALL_VIEWS
            else 0,
            format_func=lambda v: nav_labels[v],
            label_visibility="collapsed",
        )
        if selected_view != st.session_state["active_view"]:
            st.session_state["active_view"] = selected_view
            st.rerun()

        st.divider()
        with st.expander(f"Watchlist ({active_wl_count} aktiv)", expanded=False):
            if watchlist_items:
                wl_lines = []
                for w in watchlist_items[:8]:
                    dot = "●" if w.get("is_active") else "○"
                    color = PALETTE["safe"] if w.get("is_active") else "#64748B"
                    plat = str(w.get("platform") or "")
                    plat_tag = {"youtube": "YT", "x": "X", "reddit": "RD"}.get(plat, plat.upper())
                    clean_lbl, _ = _clean_watchlist_display(
                        plat, str(w.get("target_value") or ""), w.get("display_label")
                    )
                    wl_lines.append(
                        f'<div class="bd-sb-row">'
                        f'<span style="color:{color};">{dot}</span> '
                        f'<span class="mono" style="color:#94A3B8;">[{plat_tag}]</span> {html.escape(clean_lbl)}</div>'
                    )
                if len(watchlist_items) > 8:
                    wl_lines.append(
                        f'<div style="font-size:0.72rem; color:#64748B; margin-top:0.2rem;">+ {len(watchlist_items) - 8} weitere Ziele</div>'
                    )
                render_html(f'<div class="bd-sb-card">{"".join(wl_lines)}</div>')
            else:
                st.caption("Noch keine Ziele gespeichert.")
            if st.button("Watchlist verwalten →", key="sb_open_watchlist", width="stretch"):
                st.session_state["active_view"] = VIEW_SOURCES
                st.rerun()

        st.caption("GLOBALE FILTER")

        platform_choice = st.selectbox(
            "Plattform",
            options=["Alle", "youtube", "x", "reddit"],
            index=0,
            key="gf_platform",
        )

        selected_yt_channel = st.selectbox(
            "YouTube-Kanal",
            options=["Alle Kanäle", *yt_channel_options],
            index=0,
            disabled=(platform_choice in ("x", "reddit") or not yt_channel_options),
            key="gf_yt_channel",
        )

        available_contexts = sorted(
            ctx
            for ctx in context_labels
            if (
                platform_choice == "Alle"
                or (platform_choice == "youtube" and ctx.startswith("video:"))
                or (platform_choice == "x" and ctx.startswith("hashtag:"))
                or (platform_choice == "reddit" and (ctx.startswith("subreddit:") or ctx.startswith("reddit_post:")))
            )
            and (
                selected_yt_channel == "Alle Kanäle"
                or ctx in channel_to_contexts.get(selected_yt_channel, set())
            )
        )
        selected_context = st.selectbox(
            "Video / Post / Hashtag",
            options=["Alle Videos / Posts / Hashtags", *available_contexts],
            format_func=lambda c: c if c == "Alle Videos / Posts / Hashtags" else context_labels.get(c, c),
            index=0,
            key="gf_context",
        )

        min_score = st.slider(
            "Mindest-Bot-Score",
            min_value=0,
            max_value=100,
            value=0,
            step=1,
            key="gf_min_score",
        )

        selected_bot_types = st.multiselect(
            "Bot-Typ",
            options=available_bot_types,
            default=[],
            placeholder="Alle Bot-Typen (zum Filtern wählen)",
            key="gf_bot_types",
        )

        filters_modified = (
            platform_choice != "Alle"
            or selected_yt_channel != "Alle Kanäle"
            or selected_context != "Alle Videos / Posts / Hashtags"
            or min_score > 0
            or bool(selected_bot_types)
        )
        if filters_modified:
            if st.button("Filter zurücksetzen", key="sb_reset_filters", width="stretch"):
                for k in ("gf_platform", "gf_yt_channel", "gf_context", "gf_min_score", "gf_bot_types"):
                    st.session_state.pop(k, None)
                st.rerun()

        st.divider()
        if st.button("Neon-Daten aktualisieren", width="stretch"):
            st.cache_data.clear()
            st.rerun()

    # --- Apply Global Filters ---
    filtered_posts = [
        p
        for p in all_posts
        if (platform_choice == "Alle" or p.get("platform") == platform_choice)
        and (selected_yt_channel == "Alle Kanäle" or _extract_yt_channel_label(p) == selected_yt_channel)
        and (selected_context == "Alle Videos / Posts / Hashtags" or str(p.get("target_context")) == selected_context)
    ]

    posts_by_account_filtered: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in filtered_posts:
        posts_by_account_filtered[str(p["account_id"])].append(p)

    context_filter_active = (
        selected_yt_channel != "Alle Kanäle" or selected_context != "Alle Videos / Posts / Hashtags"
    )
    eligible_aids = set(posts_by_account_filtered.keys())

    filtered_accounts = [
        acc
        for acc in all_accounts
        if (platform_choice == "Alle" or acc.get("platform") == platform_choice)
        and (not context_filter_active or str(acc["account_id"]) in eligible_aids)
        and float(acc.get("bot_score") or 0.0) >= float(min_score)
        and (not selected_bot_types or str(acc.get("bot_type") or "Unauffällig") in selected_bot_types)
    ]
    filtered_account_ids = {str(a["account_id"]) for a in filtered_accounts}
    filtered_posts_by_selected_accounts = [
        p for p in filtered_posts if str(p["account_id"]) in filtered_account_ids
    ]

    def _campaign_matches_scope(camp: Mapping[str, Any]) -> bool:
        if platform_choice != "Alle" and camp.get("platform") != platform_choice:
            return False
        ctx = str(camp.get("target_context") or "")
        shared = set((camp.get("coordination_signals") or {}).get("shared_targets") or ())
        if selected_yt_channel != "Alle Kanäle":
            ch_ctxs = channel_to_contexts.get(selected_yt_channel, set())
            if ctx not in ch_ctxs and not (shared & ch_ctxs):
                return False
        if selected_context != "Alle Videos / Posts / Hashtags":
            if ctx != selected_context and selected_context not in shared:
                return False
        return True

    filtered_campaigns = [camp for camp in all_campaigns if _campaign_matches_scope(camp)]

    filtered_df = build_accounts_dataframe(
        filtered_accounts,
        posts_by_account=posts_by_account_filtered if context_filter_active else posts_by_account_all,
        context_labels=context_labels,
    )

    active_pills: list[str] = [f"Plattform: {platform_choice}"]
    if selected_yt_channel != "Alle Kanäle":
        active_pills.append(f"Kanal: {selected_yt_channel}")
    if selected_context != "Alle Videos / Posts / Hashtags":
        active_pills.append(context_labels.get(selected_context, selected_context))
    if min_score > 0:
        active_pills.append(f"Score >= {min_score}")
    if selected_bot_types:
        active_pills.append(f"Typen: {len(selected_bot_types)}")

    timestamp_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    active_view = st.session_state["active_view"]

    # =======================================================================
    # WORKSPACE 1: LAGEBILD & WELTKARTE (Executive Overview + Geo Map)
    # =======================================================================
    if active_view == VIEW_OVERVIEW:
        render_header_bar(
            title="Lagebild & Herkunftskarte",
            subtitle="Executive-Überblick über Risikolage, geografische Verteilung der Accounts & Bots sowie prioritären Handlungsbedarf.",
            context_pills=active_pills,
        )

        if not all_accounts:
            render_empty_state(
                title="Noch keine Analysedaten in Neon vorhanden",
                subtitle=(
                    "Starte deinen ersten YouTube-, X- oder Reddit-Scan unter «Scans & Watchlist», "
                    "um Accounts, Herkunftsländer, Kommentare und koordinierte Kampagnen auszuwerten."
                ),
                show_logo=True,
            )
            c_left, c_mid, c_right = st.columns([2, 2, 2])
            with c_mid:
                if st.button("Ersten Scan starten →", type="primary", width="stretch"):
                    st.session_state["active_view"] = VIEW_SOURCES
                    st.rerun()
            return

        total_f = len(filtered_accounts)
        high_risk_cnt = sum(1 for a in filtered_accounts if float(a.get("bot_score") or 0.0) >= 70.0)
        susp_cnt_all = sum(1 for a in filtered_accounts if float(a.get("bot_score") or 0.0) >= 40.0)
        avg_score = (
            sum(float(a.get("bot_score") or 0.0) for a in filtered_accounts) / total_f if total_f else 0.0
        )
        high_pct = (high_risk_cnt / total_f * 100.0) if total_f else 0.0

        render_kpi_cards(
            [
                {"label": "Analysierte Accounts", "value": f"{total_f}", "sub": f"Gesamt in Neon: {len(all_accounts)}", "accent": PALETTE["primary"]},
                {"label": "Hochverdächtig (>= 70)", "value": f"{high_risk_cnt}", "sub": f"{high_pct:.1f}% · Auffällig (>= 40): {susp_cnt_all}", "accent": PALETTE["critical"]},
                {"label": "Erkannte Kampagnen", "value": f"{len(filtered_campaigns)}", "sub": f"{len(filtered_posts_by_selected_accounts)} Posts im Fokus", "accent": PALETTE["warning"]},
                {"label": "Ø Bot-Score", "value": f"{avg_score:.1f}", "sub": "Skala 0 – 100 (mit FP-Schutz)", "accent": risk_color(avg_score)},
            ]
        )

        if filtered_df.empty:
            st.info("Keine Accounts entsprechen den aktuellen globalen Filtern.")
            return

        # --- SECTION 1: INTERAKTIVE WELTKARTE (HERKUNFTSLÄNDER) ---
        _, geo_susp_cov = build_country_stats_dataframe(filtered_accounts, min_score=40.0)
        _, geo_all_cov = build_country_stats_dataframe(filtered_accounts, min_score=0.0)

        cov_pct = (
            geo_all_cov["with_country"] / geo_all_cov["total"] * 100.0
            if geo_all_cov["total"]
            else 0.0
        )
        render_section_header(
            "Weltkarte — Herkunftsländer der Accounts & Bots",
            subtitle="Geografische Auswertung auf Basis öffentlicher YouTube-Kanal-Länder und X-Profil-Standorte (Reddit veröffentlicht kein Länderfeld).",
            badge=f"{geo_all_cov['with_country']} von {geo_all_cov['total']} mit Land ({cov_pct:.1f}%) · {geo_all_cov['countries_count']} Länder",
        )

        focus_options = [
            "Auffällig & Bots (>= 40)",
            "Hochverdächtig (>= 70)",
            "Alle Accounts (>= 0)",
        ]
        default_focus_idx = 0 if geo_susp_cov["with_country"] > 0 else 2

        g_c1, g_c2, g_c3 = st.columns([2.1, 2.0, 1.5])
        with g_c1:
            geo_focus = st.selectbox(
                "Account-Fokus",
                options=focus_options,
                index=default_focus_idx,
                key="geo_map_focus",
            )
        with g_c2:
            geo_metric = st.selectbox(
                "Farb-Metrik",
                options=["Accounts", "Verdächtig (>= 40)", "Ø Bot-Score", "Bot-Anteil (%)"],
                index=0,
                key="geo_map_metric",
            )
        with g_c3:
            scope_map = {
                "Weltweit": "world",
                "Europa": "europe",
                "Nordamerika": "north america",
                "Asien": "asia",
            }
            geo_region_label = st.selectbox(
                "Kartenausschnitt",
                options=list(scope_map.keys()),
                index=0,
                key="geo_map_scope",
            )

        focus_min_score = (
            70.0 if geo_focus.startswith("Hochverdächtig")
            else (40.0 if geo_focus.startswith("Auffällig") else 0.0)
        )
        country_df, active_cov = build_country_stats_dataframe(
            filtered_accounts,
            min_score=focus_min_score,
        )

        if geo_susp_cov["with_country"] == 0 and geo_all_cov["with_country"] > 0 and focus_min_score == 0.0:
            st.caption(
                f"Hinweis: Bei den aktuell erkannten Bots (Score >= 40) ist kein öffentliches Profil-Land hinterlegt "
                f"({geo_susp_cov['without_country']} ohne Angabe). Die Karte zeigt daher standardmäßig alle "
                f"{geo_all_cov['with_country']} Accounts mit Länderangabe."
            )

        map_col, rank_col = st.columns([7.4, 4.6])
        with map_col:
            fig_map = build_world_map_figure(
                country_df,
                metric=geo_metric,
                scope=scope_map[geo_region_label],
                height=430,
            )
            st.plotly_chart(fig_map, width="stretch", config=PLOTLY_CONFIG)

        with rank_col:
            if country_df.empty:
                render_empty_state(
                    title="Keine Länderangaben in diesem Fokus",
                    subtitle=(
                        (
                            f"Reddit stellt kein öffentliches Länderfeld pro Account bereit ({active_cov['without_country']} Reddit-Accounts). "
                            "Für geografische Analysen wähle links YouTube, X oder «Alle»."
                            if platform_choice == "reddit"
                            else f"{active_cov['without_country']} Accounts in dieser Auswahl haben kein öffentliches Land hinterlegt. "
                            "Wähle oben «Alle Accounts (>= 0)» oder scanne weitere YouTube-Kanäle bzw. X-Hashtags."
                        )
                    ),
                )
            else:
                top_country_row = country_df.iloc[0]
                render_html(
                    f"""
                    <div class="bd-panel" style="padding: 0.75rem 1rem; margin-bottom: 0.65rem;">
                        <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem;">
                            <div>
                                <div class="bd-kpi-label">Häufigstes Herkunftsland</div>
                                <div style="font-size:1.05rem; font-weight:700; color:#F8FAFC; margin-top:0.15rem;">
                                    {html.escape(str(top_country_row['Land']))} ({html.escape(str(top_country_row['ISO2']))})
                                </div>
                            </div>
                            <div class="mono" style="text-align:right; font-size:0.78rem; color:#CBD5E1;">
                                <b>{int(top_country_row['Accounts'])}</b> Acc · Ø {float(top_country_row['Ø Bot-Score']):.1f}<br>
                                <span style="color:#94A3B8;">Ohne Angabe: {active_cov['without_country']}</span>
                            </div>
                        </div>
                    </div>
                    """
                )
                country_table = country_df[
                    ["Land", "ISO2", "Accounts", "Verdächtig (>= 40)", "Ø Bot-Score", "Bot-Anteil (%)"]
                ].rename(
                    columns={
                        "Verdächtig (>= 40)": "Verd.",
                        "Ø Bot-Score": "Ø Score",
                        "Bot-Anteil (%)": "Bot %",
                    }
                )
                styled_countries = (
                    country_table.style
                    .map(style_risk_cell, subset=["Ø Score", "Bot %"])
                    .format({"Ø Score": "{:.1f}", "Bot %": "{:.1f}%"})
                )
                st.dataframe(
                    styled_countries,
                    width="stretch",
                    height=275,
                    hide_index=True,
                )
                st.download_button(
                    label=f"Länder-Report als CSV ({len(country_df)} Länder)",
                    data=build_export_csv(country_df),
                    file_name=f"botdetec_countries_{timestamp_tag}.csv",
                    mime="text/csv",
                    width="stretch",
                )

        # --- SECTION 2: RISIKO- & TYP-VERTEILUNG ---
        render_section_header(
            "Risiko- & Typ-Verteilung",
            subtitle="Klassifizierung aller gefilterten Accounts nach Bot-Typ und Plattform-Score-Profil.",
            badge=f"{total_f} Accounts",
        )
        t_c1, t_c2, _ = st.columns([2.2, 1.8, 3.0])
        with t_c1:
            hide_zero_score = st.toggle(
                "Unauffällige (Score 0) ausblenden",
                value=False,
                key="ov_hide_zero_score",
            )
        with t_c2:
            use_log_axis = st.toggle(
                "Logarithmische Achse",
                value=False,
                key="ov_log_axis",
            )

        chart_df = filtered_df[filtered_df["Bot-Score"] > 0.0] if hide_zero_score else filtered_df

        if chart_df.empty:
            st.info("Alle gefilterten Accounts haben aktuell einen Bot-Score von 0. Deaktiviere den Toggle, um sie anzuzeigen.")
        else:
            col_c1, col_c2 = st.columns([1.15, 1.0])
            with col_c1:
                type_counts = chart_df["Bot-Typ"].value_counts().reset_index()
                type_counts.columns = ["Bot-Typ", "Anzahl"]
                fig_types = px.bar(
                    type_counts,
                    y="Bot-Typ",
                    x="Anzahl",
                    color="Bot-Typ",
                    orientation="h",
                    color_discrete_map=BOT_TYPE_COLORS,
                    text="Anzahl",
                )
                apply_plotly_theme(fig_types, height=320, title="Verteilung der Bot-Typen")
                fig_types.update_layout(
                    showlegend=False,
                    xaxis_title="Accounts (log)" if use_log_axis else "Accounts",
                    xaxis_type="log" if use_log_axis else "linear",
                    yaxis_title="",
                    yaxis={"categoryorder": "total ascending"},
                )
                st.plotly_chart(fig_types, width="stretch", config=PLOTLY_CONFIG)

            with col_c2:
                fig_hist = px.histogram(
                    chart_df,
                    x="Bot-Score",
                    color="Plattform",
                    nbins=20,
                    color_discrete_map=PLATFORM_COLORS,
                )
                fig_hist.add_vline(x=70, line_dash="dash", line_color=PALETTE["critical"], annotation_text="70")
                fig_hist.add_vline(x=40, line_dash="dot", line_color=PALETTE["warning"], annotation_text="40")
                apply_plotly_theme(fig_hist, height=320, title="Score-Verteilung nach Plattform")
                fig_hist.update_layout(
                    xaxis_title="Bot-Score",
                    yaxis_title="Accounts (log)" if use_log_axis else "Accounts",
                    yaxis_type="log" if use_log_axis else "linear",
                    legend_title="",
                )
                st.plotly_chart(fig_hist, width="stretch", config=PLOTLY_CONFIG)

        # --- SECTION 3: TOP-5 HANDLUNGSBEDARF & AKTIVE KAMPAGNEN ---
        render_section_header(
            "Handlungsbedarf — Top-Verdächtige",
            subtitle="Die fünf Accounts mit dem höchsten Risiko-Score inkl. Direktzugriff auf das Explainable-AI-Dossier.",
            badge="Top 5 nach Score",
        )
        top5 = sort_accounts_dataframe(filtered_df, "Bot-Score (absteigend)").head(5)
        for _, row in top5.iterrows():
            aid = str(row["account_id"])
            r_info, r_btn = st.columns([5.2, 1.0])
            country_txt = str(row.get("Land") or "Unbekannt")
            country_pill = (
                f'<span class="bd-geo-badge">{html.escape(country_txt)}</span>'
                if country_txt != "Unbekannt"
                else ""
            )
            with r_info:
                render_html(
                    f"""
                    <div class="bd-panel" style="padding:0.72rem 1.05rem; margin-bottom:0.45rem;">
                        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.45rem;">
                            <div style="display:flex; align-items:center; flex-wrap:wrap; gap:0.45rem;">
                                {render_platform_tag(str(row['Plattform']))}
                                <span class="mono" style="font-weight:700; color:#F8FAFC;">{html.escape(str(row['Handle']))}</span>
                                {render_severity_pill(float(row['Bot-Score']))}
                                {country_pill}
                                <span style="color:#CBD5E1; font-size:0.83rem;">{html.escape(str(row['Bot-Typ']))}</span>
                            </div>
                            <div class="mono" style="font-size:0.74rem; color:#94A3B8;">
                                {int(row['Verdächtige Posts'])} auffällige Posts · {html.escape(str(row['Quellen / Ziele'])[:46])}
                            </div>
                        </div>
                        <div style="font-size:0.79rem; color:#94A3B8; margin-top:0.32rem;">
                            {html.escape(str(row['Top-3-Indikatoren']))}
                        </div>
                    </div>
                    """
                )
            with r_btn:
                st.markdown("<div style='height: 11px;'></div>", unsafe_allow_html=True)
                if st.button("Dossier →", key=f"ov_jump_{aid}", width="stretch"):
                    st.session_state["dossier_account_id"] = aid
                    st.session_state["active_view"] = VIEW_INVESTIGATION
                    st.session_state["investigation_mode"] = "Verdächtige Accounts & Dossier"
                    st.rerun()

        if filtered_campaigns:
            render_section_header(
                "Aktive Kampagnen",
                subtitle="Erkannte koordinierte Netzwerke mit höchstem durchschnittlichem Bot-Score.",
                badge=f"{len(filtered_campaigns)} aktiv",
            )
            camp_top = filtered_campaigns[0]
            pz_id = str(camp_top.get("patient_zero_account_id") or "")
            pz_handle = (accounts_by_id.get(pz_id) or {}).get("handle") or pz_id
            camp_title = _format_campaign_label(camp_top, context_labels, include_count=False)
            c_txt, c_act = st.columns([4.5, 1.2])
            with c_txt:
                st.info(
                    f"**{camp_title}** ({camp_top['campaign_type']}) · "
                    f"{camp_top['account_count']} Accounts / {camp_top['post_count']} Posts · "
                    f"Ø Score {float(camp_top['avg_bot_score']):.1f} · Patient Zero: `{pz_handle}`"
                )
            with c_act:
                if st.button("Netzwerk öffnen →", type="primary", width="stretch"):
                    st.session_state["active_view"] = VIEW_CAMPAIGNS
                    st.rerun()

    # =======================================================================
    # WORKSPACE 2: VERGLEICH (Kanäle, Videos, Hashtags & Plattformen)
    # =======================================================================
    elif active_view == VIEW_COMPARE:
        render_header_bar(
            title="Benchmark & Direktvergleich",
            subtitle="Vergleiche YouTube-Kanäle, Reddit-Subreddits & X-Hashtags, einzelne Videos & Reddit-Posts oder Plattformen direkt hinsichtlich Bot-Rate, Risiko-Score, Bot-Typen und Herkunft.",
            context_pills=[f"Datenbasis: {len(all_accounts)} Accounts", f"{len(context_labels)} Ziele in Neon"],
        )

        if not all_posts:
            render_empty_state(
                title="Noch keine Daten zum Vergleichen vorhanden",
                subtitle="Scanne mindestens zwei Videos, Reddit-Posts, Kanäle, Subreddits oder Hashtags unter «Scans & Watchlist», um einen direkten Vergleich zu erstellen.",
            )
            return

        ctrl1, ctrl2, ctrl3 = st.columns([1.8, 3.6, 1.6])
        with ctrl1:
            cmp_mode = st.selectbox(
                "Vergleichsebene",
                options=["Kanäle, Subreddits & Hashtags", "Videos & Reddit-Posts", "Plattformen"],
                index=0,
                key="cmp_entity_mode",
            )

        ordered_ids, entity_data = build_comparison_entities(
            posts=all_posts,
            accounts_by_id=accounts_by_id,
            campaigns=all_campaigns,
            context_labels=context_labels,
            extract_yt_channel_label=_extract_yt_channel_label,
            entity_mode=cmp_mode,
        )

        with ctrl2:
            default_selection = ordered_ids[: min(6, len(ordered_ids))]
            selected_cmp_ids = st.multiselect(
                "Ziele zum Vergleichen auswählen",
                options=ordered_ids,
                default=default_selection,
                format_func=lambda eid: (
                    f"{entity_data[eid]['label']} ({len(entity_data[eid]['posts'])} Posts)"
                ),
                key=f"cmp_select_{cmp_mode}",
            )

        with ctrl3:
            cmp_threshold = st.slider(
                "Bot-Schwelle (Rate)",
                min_value=10,
                max_value=90,
                value=40,
                step=5,
                key="cmp_bot_threshold",
                help="Accounts ab diesem Bot-Score zählen für die Bot-Rate (%).",
            )

        if not ordered_ids:
            render_empty_state(
                title=f"Keine Einträge für «{cmp_mode}» gefunden",
                subtitle="Wähle oben eine andere Vergleichsebene oder scanne entsprechende Ziele unter «Scans & Watchlist».",
            )
            return

        if len(selected_cmp_ids) < 2:
            st.info(
                "Wähle oben mindestens **2 Ziele** aus, um einen aussagekräftigen Direktvergleich darzustellen."
                + (
                    " (Aktuell ist erst 1 Eintrag auf dieser Ebene vorhanden — scanne ein weiteres Ziel oder wechsle die Vergleichsebene.)"
                    if len(ordered_ids) < 2
                    else ""
                )
            )
            if not selected_cmp_ids:
                return

        summary_df = build_comparison_summary_df(
            selected_cmp_ids,
            entity_data,
            suspicious_threshold=float(cmp_threshold),
            high_risk_threshold=70.0,
        )
        # Keep all visual charts strictly aligned with the risk-sorted order (highest risk at top)
        risk_ordered_ids = summary_df["entity_id"].tolist()

        # Highlight Benchmark KPIs
        top_rate_row = summary_df.iloc[0]
        top_score_row = summary_df.sort_values(by=["Ø Bot-Score", "Bot-Rate (%)"], ascending=False).iloc[0]
        total_cmp_posts = int(summary_df["Posts"].sum())
        total_cmp_accs = int(summary_df["Accounts"].sum())
        total_cmp_susp = int(summary_df["Verdächtig"].sum())
        overall_rate = (total_cmp_susp / total_cmp_accs * 100.0) if total_cmp_accs else 0.0

        render_kpi_cards(
            [
                {
                    "label": "Verglichene Ziele",
                    "value": f"{len(summary_df)}",
                    "sub": f"{total_cmp_posts} Posts · {total_cmp_accs} Account-Instanzen",
                    "accent": PALETTE["primary"],
                },
                {
                    "label": "Höchste Bot-Rate",
                    "value": f"{float(top_rate_row['Bot-Rate (%)']):.1f}%",
                    "sub": str(top_rate_row["_short_label"]),
                    "accent": risk_color(float(top_rate_row["Bot-Rate (%)"])),
                },
                {
                    "label": "Höchster Ø Bot-Score",
                    "value": f"{float(top_score_row['Ø Bot-Score']):.1f}",
                    "sub": str(top_score_row["_short_label"]),
                    "accent": risk_color(float(top_score_row["Ø Bot-Score"])),
                },
                {
                    "label": f"Verdächtig (>= {cmp_threshold})",
                    "value": f"{total_cmp_susp}",
                    "sub": f"{overall_rate:.1f}% Ø über gewählte Ziele",
                    "accent": PALETTE["cyan"],
                },
            ]
        )

        # Side-by-Side Comparison Matrix (risk-colored Bot-Rate & Ø Bot-Score)
        render_section_header(
            "Vergleichsmatrix",
            subtitle="Alle Kernkennzahlen sortiert nach höchster Bot-Rate; kritische Werte sind farblich nach Risiko markiert.",
            badge=f"Schwelle >= {cmp_threshold}",
        )
        display_cmp_cols = [
            "Ziel",
            "Plattform",
            "Accounts",
            "Posts",
            "Verdächtig",
            "Hochverdächtig",
            "Bot-Rate (%)",
            "Ø Bot-Score",
            "Max Score",
            "Kampagnen",
            "Top Bot-Typ",
            "Top Herkunftsland",
        ]
        styled_cmp = (
            summary_df[display_cmp_cols]
            .style
            .map(style_risk_cell, subset=["Bot-Rate (%)", "Ø Bot-Score"])
            .format(
                {
                    "Bot-Rate (%)": "{:.1f}%",
                    "Ø Bot-Score": "{:.1f}",
                    "Max Score": "{:.1f}",
                }
            )
        )
        st.dataframe(
            styled_cmp,
            width="stretch",
            hide_index=True,
        )
        exp_c1, exp_c2 = st.columns([4.8, 1.4])
        with exp_c2:
            st.download_button(
                label="Vergleich als CSV",
                data=build_export_csv(summary_df),
                file_name=f"botdetec_comparison_{timestamp_tag}.csv",
                mime="text/csv",
                width="stretch",
            )

        # Visual Side-by-Side Charts (Row 1)
        render_section_header(
            "Visueller Direktvergleich",
            subtitle="Kritischste Ziele stehen konsistent oben; Boxplot-Farben folgen direkt dem Ø-Bot-Score.",
            badge=cmp_mode,
        )
        vc1, vc2 = st.columns(2)
        with vc1:
            fig_sr = build_comparison_score_rate_figure(summary_df, height=360)
            st.plotly_chart(fig_sr, width="stretch", config=PLOTLY_CONFIG)
        with vc2:
            fig_mix = build_comparison_bot_type_mix_figure(risk_ordered_ids, entity_data, height=360)
            st.plotly_chart(fig_mix, width="stretch", config=PLOTLY_CONFIG)

        # Visual Side-by-Side Charts (Row 2)
        vc3, vc4 = st.columns(2)
        with vc3:
            fig_dist = build_comparison_distribution_figure(risk_ordered_ids, entity_data, height=360)
            st.plotly_chart(fig_dist, width="stretch", config=PLOTLY_CONFIG)
        with vc4:
            sub_chart_choice = st.radio(
                "Zusatzvergleich",
                options=["Herkunftsländer (Heatmap)", "24h-Aktivität (UTC)"],
                horizontal=True,
                label_visibility="collapsed",
                key="cmp_secondary_chart",
            )
            if sub_chart_choice == "Herkunftsländer (Heatmap)":
                fig_geo_cmp, has_geo_cmp = build_comparison_country_figure(
                    risk_ordered_ids, entity_data, top_n=8, height=325
                )
                if has_geo_cmp:
                    st.plotly_chart(fig_geo_cmp, width="stretch", config=PLOTLY_CONFIG)
                else:
                    render_empty_state(
                        title="Keine öffentlichen Länderangaben in den gewählten Zielen",
                        subtitle="Reddit veröffentlicht keine Länderangaben pro Profil. Wechsle oben auf «24h-Aktivität (UTC)», um die zeitlichen Aktivitätsmuster zu vergleichen.",
                    )
            else:
                fig_act = build_comparison_activity_figure(
                    risk_ordered_ids, entity_data, _parse_dt, height=325
                )
                st.plotly_chart(fig_act, width="stretch", config=PLOTLY_CONFIG)

    # =======================================================================
    # WORKSPACE 3: ERMITTLUNG (Master-Detail Accounts/Dossier + Evidence Posts)
    # =======================================================================
    elif active_view == VIEW_INVESTIGATION:
        render_header_bar(
            title="Ermittlung",
            subtitle="Accounts nach Risiko filtern, per Zeilenklick sofort im Explainable-AI-Dossier prüfen oder verdächtige Kommentare durchsuchen.",
            context_pills=active_pills,
        )

        if not all_accounts:
            render_empty_state(
                title="Keine Daten für die Ermittlung vorhanden",
                subtitle="Wechsle zu «Scans & Watchlist», um YouTube-Kanäle, X-Hashtags oder Reddit-Subreddits zu analysieren.",
            )
            return

        default_mode = st.session_state.get("investigation_mode", "Verdächtige Accounts & Dossier")
        mode_options = ["Verdächtige Accounts & Dossier", "Verdächtige Kommentare & Posts"]
        inv_mode = st.radio(
            "Ansicht",
            options=mode_options,
            index=mode_options.index(default_mode) if default_mode in mode_options else 0,
            horizontal=True,
            label_visibility="collapsed",
        )
        st.session_state["investigation_mode"] = inv_mode

        # --- MODE A: Verdächtige Accounts & Master-Detail Dossier ---
        if inv_mode == "Verdächtige Accounts & Dossier":
            tb1, tb2, tb3, tb4, tb5 = st.columns([2.0, 2.0, 1.8, 1.1, 1.1])
            with tb1:
                acc_threshold = st.slider(
                    "Schwellenwert (Bot-Score)",
                    min_value=0,
                    max_value=100,
                    value=0 if min_score > 0 else 50,
                    step=5,
                    key="inv_acc_threshold",
                    help="Setze auf 0, um auch unauffällige Accounts im Dossier zu prüfen.",
                )
            with tb2:
                acc_sort = st.selectbox(
                    "Sortierung",
                    options=[
                        "Bot-Score (absteigend)",
                        "Anzahl verdächtiger Kommentare",
                        "Quelle / Ziel",
                        "Neueste Aktivität",
                    ],
                    key="inv_acc_sort",
                )
            with tb3:
                acc_group = st.selectbox(
                    "Gruppierung",
                    options=["Keine", "Bot-Typ", "Quelle / Ziel", "Land", "Plattform"],
                    key="inv_acc_group",
                )

            view_df = (
                filtered_df[filtered_df["Bot-Score"] >= float(acc_threshold)].copy()
                if not filtered_df.empty and "Bot-Score" in filtered_df.columns
                else filtered_df.copy()
            )
            view_df = sort_accounts_dataframe(view_df, sort_mode=acc_sort).reset_index(drop=True)
            view_accounts = [accounts_by_id[aid] for aid in view_df["account_id"].tolist() if aid in accounts_by_id]

            with tb4:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                st.download_button(
                    label="CSV",
                    data=build_export_csv(view_df),
                    file_name=f"botdetec_accounts_{timestamp_tag}.csv",
                    mime="text/csv",
                    width="stretch",
                    disabled=view_df.empty,
                )
            with tb5:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                st.download_button(
                    label="JSON",
                    data=build_export_json(view_accounts),
                    file_name=f"botdetec_accounts_{timestamp_tag}.json",
                    mime="application/json",
                    width="stretch",
                    disabled=not view_accounts,
                )

            if view_df.empty:
                st.info(
                    f"Keine Accounts mit Bot-Score >= {acc_threshold} in der aktuellen Auswahl. "
                    "Regle den Schwellenwert links herunter, um alle Accounts anzuzeigen."
                )
            else:
                compact_cols = [
                    "Handle",
                    "Plattform",
                    "Land",
                    "Bot-Score",
                    "Bot-Typ",
                    "Verdächtige Posts",
                    "Quellen / Ziele",
                    "Alter (Tage)",
                    "Top-3-Indikatoren",
                ]
                col_cfg = {
                    "Bot-Score": st.column_config.ProgressColumn(
                        "Bot-Score", min_value=0, max_value=100, format="%.1f"
                    ),
                    "Alter (Tage)": st.column_config.NumberColumn(format="%.1f"),
                }

                if acc_group == "Keine":
                    st.caption("Tipp: Klicke links auf eine Zeile, um direkt darunter das vollständige Explainable-AI-Dossier zu laden.")
                    event = st.dataframe(
                        view_df[compact_cols],
                        width="stretch",
                        hide_index=True,
                        column_config=col_cfg,
                        on_select="rerun",
                        selection_mode="single-row",
                        key="inv_accounts_table",
                    )
                    selected_rows = event.selection.rows if event and hasattr(event, "selection") else []
                    if selected_rows:
                        chosen_aid = str(view_df.iloc[selected_rows[0]]["account_id"])
                        st.session_state["dossier_account_id"] = chosen_aid
                else:
                    group_col = {
                        "Bot-Typ": "Bot-Typ",
                        "Quelle / Ziel": "Quellen / Ziele",
                        "Land": "Land",
                        "Plattform": "Plattform",
                    }[acc_group]
                    for g_val, g_df in view_df.groupby(group_col, sort=False):
                        with st.expander(
                            f"{g_val} — {len(g_df)} Accounts · Ø Score {g_df['Bot-Score'].mean():.1f}",
                            expanded=True,
                        ):
                            st.dataframe(
                                g_df[compact_cols],
                                width="stretch",
                                hide_index=True,
                                column_config=col_cfg,
                            )

                # Master-Detail Dossier section compactly connected right below the table
                selectable_aids = view_df["account_id"].tolist()
                preselected = st.session_state.get("dossier_account_id")
                if preselected and preselected in accounts_by_id and preselected not in selectable_aids:
                    selectable_aids = [preselected, *selectable_aids]
                default_idx = selectable_aids.index(preselected) if preselected in selectable_aids else 0

                st.markdown("<div style='height: 6px;'></div>", unsafe_allow_html=True)
                d_lbl, d_sel, d_lnk = st.columns([1.6, 3.2, 1.5])
                with d_lbl:
                    st.markdown(
                        "<div style='padding-top: 0.42rem; font-weight: 600; color: #F8FAFC; font-size: 0.96rem;'>"
                        "Aktives Account-Dossier</div>",
                        unsafe_allow_html=True,
                    )
                with d_sel:
                    chosen_dossier_aid = st.selectbox(
                        "Aktives Account-Dossier",
                        options=selectable_aids,
                        index=default_idx,
                        format_func=lambda aid: (
                            f"[{accounts_by_id[aid]['platform'].upper()}] "
                            f"{accounts_by_id[aid].get('handle') or aid} — "
                            f"Score {float(accounts_by_id[aid].get('bot_score') or 0):.1f} "
                            f"({accounts_by_id[aid].get('bot_type')})"
                        ),
                        label_visibility="collapsed",
                        key="inv_dossier_select",
                    )
                    st.session_state["dossier_account_id"] = chosen_dossier_aid
                with d_lnk:
                    st.markdown(
                        f"<div style='padding-top: 0.48rem; text-align: right; font-size: 0.76rem; color: #94A3B8;' class='mono'>"
                        f"Link: <code>?dossier={html.escape(quote(chosen_dossier_aid, safe=''))}</code></div>",
                        unsafe_allow_html=True,
                    )

                _render_account_dossier(
                    acc=accounts_by_id[chosen_dossier_aid],
                    account_posts=posts_by_account_all.get(chosen_dossier_aid, []),
                    context_labels=context_labels,
                    account_labels=account_labels,
                )

        # --- MODE B: Verdächtige Kommentare & Posts (Evidence Cards + Table) ---
        else:
            p1, p2, p3, p4, p5 = st.columns([1.8, 2.8, 1.8, 1.4, 1.2])
            with p1:
                post_thresh = st.slider(
                    "Min. Account-Score",
                    min_value=0,
                    max_value=100,
                    value=50,
                    step=5,
                    key="ev_post_thresh",
                )
            with p2:
                search_q = st.text_input(
                    "Volltextsuche",
                    placeholder="Text, Handle, Land, Quelle, Signal...",
                    key="ev_post_search",
                ).strip()
            with p3:
                post_sort = st.selectbox(
                    "Sortierung",
                    options=[
                        "Bot-Score (absteigend)",
                        "Neueste zuerst",
                        "Likes (absteigend)",
                        "Quelle",
                    ],
                    key="ev_post_sort",
                )
            with p4:
                post_layout = st.selectbox(
                    "Darstellung",
                    options=["Evidence Cards", "Kompakte Tabelle"],
                    key="ev_post_layout",
                )

            susp_posts_df = build_suspicious_posts_dataframe(
                posts=filtered_posts_by_selected_accounts,
                accounts_by_id=accounts_by_id,
                context_labels=context_labels,
                score_threshold=float(post_thresh),
            )

            if search_q and not susp_posts_df.empty:
                ql = search_q.lower()
                mask = (
                    susp_posts_df["Text"].str.lower().str.contains(ql, regex=False)
                    | susp_posts_df["Autor"].str.lower().str.contains(ql, regex=False)
                    | susp_posts_df["Land"].str.lower().str.contains(ql, regex=False)
                    | susp_posts_df["Quelle"].str.lower().str.contains(ql, regex=False)
                    | susp_posts_df["Verdachtsgrund"].str.lower().str.contains(ql, regex=False)
                )
                susp_posts_df = susp_posts_df[mask]

            if not susp_posts_df.empty:
                if post_sort == "Neueste zuerst":
                    susp_posts_df = susp_posts_df.sort_values(by=["_published_ts", "Bot-Score"], ascending=[False, False])
                elif post_sort == "Likes (absteigend)":
                    susp_posts_df = susp_posts_df.sort_values(by=["Likes", "Bot-Score"], ascending=[False, False])
                elif post_sort == "Quelle":
                    susp_posts_df = susp_posts_df.sort_values(by=["Quelle", "Bot-Score"], ascending=[True, False])
                else:
                    susp_posts_df = susp_posts_df.sort_values(by=["Bot-Score", "_published_ts"], ascending=[False, False])

            with p5:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                st.download_button(
                    label=f"CSV ({len(susp_posts_df)})",
                    data=build_export_csv(susp_posts_df) if not susp_posts_df.empty else b"",
                    file_name=f"botdetec_suspicious_posts_{timestamp_tag}.csv",
                    mime="text/csv",
                    width="stretch",
                    disabled=susp_posts_df.empty,
                )

            if susp_posts_df.empty:
                st.info("Keine verdächtigen Kommentare oder Posts für die aktuellen Filter gefunden.")
            elif post_layout == "Kompakte Tabelle":
                st.dataframe(
                    susp_posts_df[
                        ["Plattform", "Autor", "Land", "Bot-Score", "Quelle", "Verdachtsgrund", "Text", "Veröffentlicht", "Likes", "Link"]
                    ],
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "Bot-Score": st.column_config.ProgressColumn("Bot-Score", min_value=0, max_value=100, format="%.1f"),
                        "Link": st.column_config.LinkColumn("Quelle", display_text="Öffnen ↗"),
                    },
                )
            else:
                st.caption(f"Zeige {min(len(susp_posts_df), 40)} von {len(susp_posts_df)} verdächtigen Posts")
                for _, row in susp_posts_df.head(40).iterrows():
                    render_evidence_card(
                        author=str(row["Autor"]),
                        platform=str(row["Plattform"]),
                        score=float(row["Bot-Score"]),
                        bot_type=str(row["Bot-Typ"]),
                        source=str(row["Quelle"]),
                        published_at=str(row["Veröffentlicht"]),
                        likes=int(row["Likes"]),
                        text=str(row["Text"]),
                        reasons_chips=list(row["_chips"]) if isinstance(row["_chips"], list) else [str(row["Verdachtsgrund"])],
                        url=str(row["Link"]) or None,
                        country_label=str(row.get("Land") or ""),
                    )

    # =======================================================================
    # WORKSPACE 4: KAMPAGNEN & NETZWERK
    # =======================================================================
    elif active_view == VIEW_CAMPAIGNS:
        render_header_bar(
            title="Kampagnen & Netzwerk",
            subtitle="Koordinierte Bot-Cluster aus NetworkX inkl. Patient-Zero-Bestimmung und interaktivem Beziehungsgraphen.",
            context_pills=active_pills,
        )

        if not filtered_campaigns:
            render_empty_state(
                title="Keine koordinierten Kampagnen erkannt",
                subtitle="Für die aktuell gewählten Filter wurden keine verbundenen Bot-Cluster in Neon gefunden.",
            )
            return

        camp_by_id = {str(c["campaign_id"]): c for c in filtered_campaigns}
        left_col, right_col = st.columns([1.25, 2.35])

        with left_col:
            campaign_ids = list(camp_by_id.keys())
            selected_cid = st.selectbox(
                "Kampagne auswählen",
                options=campaign_ids,
                format_func=lambda cid: _format_campaign_label(
                    camp_by_id[cid], context_labels, include_count=True
                ),
            )
            selected_camp = camp_by_id[selected_cid]
            pz_id = str(selected_camp.get("patient_zero_account_id") or "")
            pz_acc = accounts_by_id.get(pz_id) or {}
            coord_sig = selected_camp.get("coordination_signals") or {}
            burst_s = coord_sig.get("burst_span_seconds")
            ctx = str(selected_camp.get("target_context") or "")
            camp_plat = str(selected_camp.get("platform") or "")
            avg_camp_score = float(selected_camp.get("avg_bot_score") or 0.0)
            density_val = float(coord_sig.get("graph_density") or 0.0)
            if ctx.startswith("cross_target:"):
                shared_t_list = coord_sig.get("shared_targets") or []
                clean_ctx = f"Zielübergreifend ({camp_plat.upper()}) · {len(shared_t_list)} geteilte Ziele"
            else:
                clean_ctx = re.sub(r"\s*\([A-Za-z0-9_-]{11}\)\s*$", "", context_labels.get(ctx, ctx)).strip()

            render_html(
                f"""
                <div class="bd-panel">
                    <div class="bd-kpi-label">Kampagnentyp</div>
                    <div style="font-size:1.05rem; font-weight:700; color:#F8FAFC; margin:0.22rem 0 0.65rem 0;">
                        {html.escape(str(selected_camp.get('campaign_type') or '-'))}
                    </div>
                    <div class="bd-kpi-label">Patient Zero (Frühester Account)</div>
                    <div class="mono" style="font-size:0.96rem; font-weight:600; color:#FACC15; margin:0.18rem 0 0.65rem 0;">
                        ★ {html.escape(str(pz_acc.get('handle') or pz_id))}
                    </div>
                    <div class="bd-mini-grid">
                        <div class="bd-mini-cell">
                            <div class="bd-mini-k">Accounts / Posts</div>
                            <div class="bd-mini-v">{int(selected_camp.get('account_count') or 0)} / {int(selected_camp.get('post_count') or 0)}</div>
                        </div>
                        <div class="bd-mini-cell">
                            <div class="bd-mini-k">Ø Bot-Score</div>
                            <div class="bd-mini-v" style="color:{risk_color(avg_camp_score)};">{avg_camp_score:.1f}</div>
                        </div>
                        <div class="bd-mini-cell">
                            <div class="bd-mini-k">Graph-Dichte</div>
                            <div class="bd-mini-v">{density_val:.2f}</div>
                        </div>
                        <div class="bd-mini-cell">
                            <div class="bd-mini-k">Burst-Spanne</div>
                            <div class="bd-mini-v">{f'{float(burst_s):.1f}s' if burst_s is not None else '-'}</div>
                        </div>
                    </div>
                    <div class="bd-ev-meta" style="margin-top: 0.7rem; line-height: 1.55;">
                        Kontext: <span style="color:#CBD5E1;">{html.escape(clean_ctx)}</span><br>
                        Erster Post: <span style="color:#CBD5E1;">{html.escape(_format_dt_short(selected_camp.get('first_post_at'), empty='-'))}</span>
                    </div>
                </div>
                """
            )

            if pz_id in accounts_by_id:
                if st.button("Patient Zero im Dossier öffnen →", type="primary", width="stretch"):
                    st.session_state["dossier_account_id"] = pz_id
                    st.session_state["active_view"] = VIEW_INVESTIGATION
                    st.session_state["investigation_mode"] = "Verdächtige Accounts & Dossier"
                    st.rerun()

        with right_col:
            member_id_set = {str(aid) for aid in (selected_camp.get("account_ids") or [])}
            camp_ctx = str(selected_camp.get("target_context") or "")
            is_cross_target = camp_ctx.startswith("cross_target:")
            if is_cross_target:
                camp_posts = [
                    p
                    for p in all_posts
                    if str(p["account_id"]) in member_id_set and str(p.get("platform")) == camp_plat
                ]
            else:
                camp_posts = [
                    p
                    for p in all_posts
                    if str(p["account_id"]) in member_id_set and str(p.get("target_context")) == camp_ctx
                ]

            stored_edge_types = coord_sig.get("edge_type_counts") or coord_sig.get("edge_counts") or {}
            edge_filter_opts = ["Alle", "Text-Cluster", "Sync-Burst"]
            if is_cross_target or stored_edge_types.get("narrative_cluster"):
                edge_filter_opts.append("Narrativ-Cluster")
            if is_cross_target or stored_edge_types.get("cross_target_coactivity"):
                edge_filter_opts.append("Ko-Aktivität")
            if camp_plat == "youtube":
                edge_filter_opts.append("YouTube-Antwortkette")
            elif camp_plat == "reddit":
                edge_filter_opts.append("Reddit-Antwortkette")

            ef_lbl, ef_ctrl = st.columns([1.2, 3.2])
            with ef_lbl:
                st.markdown(
                    "<div style='padding-top: 0.35rem; font-size: 0.78rem; color: #94A3B8; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em;'>Kanten-Filter</div>",
                    unsafe_allow_html=True,
                )
            with ef_ctrl:
                edge_filter_choice = st.radio(
                    "Kanten-Filter",
                    options=edge_filter_opts,
                    horizontal=True,
                    label_visibility="collapsed",
                    key="camp_edge_filter",
                )

            readable_graph_title = (
                f"Koordinations-Netzwerk · "
                f"{_format_campaign_label(selected_camp, context_labels, include_count=False)}"
            )
            fig_net, edge_counts = build_campaign_network_figure(
                campaign=selected_camp,
                accounts_by_id=accounts_by_id,
                campaign_posts=camp_posts,
                edge_filter=edge_filter_choice,
                graph_title=readable_graph_title,
            )
            st.plotly_chart(fig_net, width="stretch", config=PLOTLY_CONFIG)

        with left_col:
            # Compact 2-column summary of coordination signals before raw JSON expander
            edge_breakdown = coord_sig.get("edge_type_counts") or edge_counts or {}
            total_edges = int(coord_sig.get("edge_count") or sum(edge_counts.values()))
            cluster_edges = int(edge_breakdown.get("shared_text_cluster", edge_counts.get("shared_text_cluster", 0)))
            narr_edges = int(edge_breakdown.get("narrative_cluster", edge_counts.get("narrative_cluster", 0)))
            coact_edges = int(edge_breakdown.get("cross_target_coactivity", edge_counts.get("cross_target_coactivity", 0)))
            burst_edges = int(edge_breakdown.get("sync_burst", edge_counts.get("sync_burst", 0)))
            reply_edges = int(edge_breakdown.get("youtube_reply_chain", edge_counts.get("youtube_reply_chain", 0))) + int(edge_breakdown.get("reddit_reply_chain", edge_counts.get("reddit_reply_chain", 0)))
            summary_rows = [
                ("Kanten gesamt", str(total_edges)),
                ("Text-Cluster-Kanten", str(cluster_edges)),
                ("Narrativ-Cluster-Kanten", str(narr_edges)),
                ("Ko-Aktivitäts-Kanten", str(coact_edges)),
                ("Sync-Burst-Kanten", str(burst_edges)),
                ("Antwortketten-Kanten", str(reply_edges)),
            ]
            rows_html = "".join(
                f'<div style="display:flex; justify-content:space-between; padding:0.24rem 0; border-bottom:1px solid rgba(148,163,184,0.09); font-size:0.80rem;">'
                f'<span style="color:#94A3B8;">{html.escape(k)}</span>'
                f'<span class="mono" style="color:#F8FAFC; font-weight:600;">{html.escape(v)}</span></div>'
                for k, v in summary_rows
            )
            render_html(
                f"""
                <div class="bd-panel" style="padding: 0.72rem 1rem; margin-top: 0.65rem;">
                    <div class="bd-kpi-label" style="margin-bottom: 0.35rem;">Koordinations-Kennzahlen</div>
                    {rows_html}
                </div>
                """
            )
            with st.expander("Koordinations-Signale (Roh-JSON)", expanded=False):
                st.json(coord_sig)

    # =======================================================================
    # WORKSPACE 5: SCANS, WATCHLIST & DATENBANK-RESET
    # =======================================================================
    else:
        render_header_bar(
            title="Scans & Watchlist",
            subtitle="YouTube-Kanäle, X-Hashtags oder Reddit-Subreddits scannen, gespeicherte Watchlist steuern und Neon-Datenbank verwalten.",
            context_pills=[
                f"Watchlist: {len(watchlist_items)} ({active_wl_count} aktiv)",
                f"Neon: {len(all_accounts)} Acc / {len(all_posts)} Posts",
            ],
        )

        render_section_header(
            "Neuer Scan — YouTube, X & Reddit",
            subtitle="Neue Ziele prüfen, sofort analysieren oder dauerhaft in der Watchlist hinterlegen (Duplikate werden automatisch per Upsert verhindert).",
            badge="Dedupliziert",
        )

        col_yt, col_x, col_rd = st.columns(3)

        with col_yt:
            with st.container(border=True):
                st.markdown("#### YouTube-Kanal & Video-Auswahl")
                yt_target_input = st.text_input(
                    "Kanal-Handle, Kanal-URL, Channel-ID oder Video-URL",
                    placeholder="z. B. @Kanalname, youtube.com/@Kanalname, UC... oder Video-ID",
                    key="yt_target_input",
                )
                yt_c1, yt_c2 = st.columns(2)
                with yt_c1:
                    yt_max_videos = int(
                        st.number_input("Max. Videos prüfen", min_value=1, max_value=15, value=5, step=1, key="yt_max_videos")
                    )
                with yt_c2:
                    yt_max_comments = int(
                        st.number_input("Max. Kommentare / Video", min_value=10, max_value=200, value=100, step=10, key="yt_max_comments")
                    )

                yt_exclude_shorts = st.checkbox(
                    "Shorts ausblenden (nur reguläre Videos > 3 Min.)",
                    value=True,
                    key="yt_exclude_shorts",
                )

                yt_b1, yt_b2 = st.columns(2)
                with yt_b1:
                    check_yt_clicked = st.button("Kanal / Videos prüfen", width="stretch", type="primary")
                with yt_b2:
                    save_yt_watchlist = st.button("Zur Watchlist speichern", width="stretch", key="save_yt_wl")

                if check_yt_clicked:
                    if not yt_target_input.strip():
                        st.warning("Bitte gib ein YouTube-Handle, eine Kanal-URL, Channel-ID oder Video-URL ein.")
                    else:
                        try:
                            with st.spinner("Löse YouTube-Ziel über YouTube Data API v3 auf..."):
                                resolved = resolve_youtube_target(
                                    target=yt_target_input.strip(),
                                    max_videos=yt_max_videos,
                                    exclude_shorts=yt_exclude_shorts,
                                )
                            st.session_state["yt_resolved_videos"] = resolved
                            st.session_state["yt_resolved_target"] = yt_target_input.strip()
                            for v in resolved:
                                st.session_state[f"yt_vid_cb_{v['video_id']}"] = True
                            if not resolved:
                                st.warning("Keine passenden Videos für dieses Ziel gefunden.")
                        except Exception as exc:
                            st.error(f"Auflösung fehlgeschlagen: {exc}")

                if save_yt_watchlist:
                    raw_yt = yt_target_input.strip()
                    if not raw_yt:
                        st.warning("Bitte gib zuerst einen YouTube-Kanal oder ein Ziel ein.")
                    else:
                        try:
                            parse_youtube_target(raw_yt)
                            resolved_cache = st.session_state.get("yt_resolved_videos") or []
                            clean_lbl, _ = _clean_watchlist_display("youtube", raw_yt)
                            display_label = (
                                resolved_cache[0].get("channel_title")
                                if resolved_cache and st.session_state.get("yt_resolved_target") == raw_yt
                                else clean_lbl
                            )
                            with DatabaseClient() as db:
                                db.add_watchlist_item(
                                    platform="youtube",
                                    target_value=raw_yt,
                                    display_label=display_label or clean_lbl,
                                    config={
                                        "max_videos": yt_max_videos,
                                        "max_items": yt_max_comments,
                                        "exclude_shorts": yt_exclude_shorts,
                                    },
                                    is_active=True,
                                )
                            st.cache_data.clear()
                            st.success(f"YouTube-Ziel `{clean_lbl}` wurde zur Watchlist hinzugefügt.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Watchlist-Speicherung fehlgeschlagen: {exc}")

                resolved_videos: list[dict[str, Any]] = st.session_state.get("yt_resolved_videos") or []
                if resolved_videos:
                    ch_name = resolved_videos[0].get("channel_title") or st.session_state.get("yt_resolved_target")
                    st.markdown(f"**Gefundene Videos für `{ch_name}` ({len(resolved_videos)}):**")

                    s1, s2 = st.columns(2)
                    with s1:
                        if st.button("Alle auswählen", width="stretch", key="yt_select_all"):
                            for v in resolved_videos:
                                st.session_state[f"yt_vid_cb_{v['video_id']}"] = True
                            st.rerun()
                    with s2:
                        if st.button("Auswahl aufheben", width="stretch", key="yt_deselect_all"):
                            for v in resolved_videos:
                                st.session_state[f"yt_vid_cb_{v['video_id']}"] = False
                            st.rerun()

                    selected_vids: list[dict[str, Any]] = []
                    for v in resolved_videos:
                        vid = str(v["video_id"])
                        pub_short = _format_dt_short(v.get("published_at"), empty="-")
                        kind_badge = "[Short]" if v.get("is_short") else "[Video]"
                        dur_txt = v.get("duration_label") or "-"
                        cmt_cnt = v.get("comment_count")
                        cmt_txt = f" · {cmt_cnt} Komm." if cmt_cnt is not None else ""
                        label = f"{kind_badge} `{dur_txt}`{cmt_txt} · {v.get('title') or vid} · `{pub_short}`"
                        if st.checkbox(label, value=True, key=f"yt_vid_cb_{vid}"):
                            selected_vids.append(v)

                    if st.button(
                        f"Ausgewählte Videos abrufen & analysieren ({len(selected_vids)})",
                        type="primary",
                        width="stretch",
                        disabled=not selected_vids,
                    ):
                        progress = st.progress(0.0, text="Starte YouTube-Scan...")
                        logs: list[str] = []
                        success_cnt = 0
                        for idx, v in enumerate(selected_vids, start=1):
                            vid = str(v["video_id"])
                            progress.progress((idx - 1) / len(selected_vids), text=f"Analysiere Video {idx}/{len(selected_vids)}: {vid}...")
                            ok, log_out = run_live_pipeline(platform="youtube", target=vid, max_items=yt_max_comments)
                            logs.append(f"=== YouTube {vid} ({'OK' if ok else 'FEHLER'}) ===\n{log_out}")
                            if ok:
                                success_cnt += 1
                            progress.progress(idx / len(selected_vids))

                        st.cache_data.clear()
                        if success_cnt == len(selected_vids):
                            st.success(f"{success_cnt}/{len(selected_vids)} Video(s) erfolgreich analysiert & in Neon gespeichert.")
                        else:
                            st.warning(f"{success_cnt}/{len(selected_vids)} Video(s) erfolgreich analysiert.")
                        with st.expander("Ausgabeprotokoll anzeigen"):
                            st.code("\n\n".join(logs), language="text")

        with col_x:
            with st.container(border=True):
                st.markdown("#### X-Hashtag-Auswahl")
                x_tags_input = st.text_input(
                    "Ein oder mehrere kommagetrennte Hashtags",
                    placeholder="z. B. #Thema1, #Thema2",
                    key="x_tags_input",
                )
                x_max_tweets = int(
                    st.number_input("Max. Tweets pro Hashtag", min_value=10, max_value=200, value=50, step=10, key="x_max_tweets")
                )
                # X data source status (same height as the YouTube Shorts checkbox row so both primary buttons align)
                render_html(_render_x_source_status())

                x_b1, x_b2 = st.columns(2)
                with x_b1:
                    run_x_now = st.button("Sofort analysieren", width="stretch", type="primary")
                with x_b2:
                    save_x_watchlist = st.button("Zur Watchlist hinzufügen", width="stretch", key="save_x_wl")

                if run_x_now:
                    tags = _parse_hashtag_list(x_tags_input)
                    if not tags:
                        st.warning("Bitte gib mindestens einen gültigen Hashtag ein.")
                    else:
                        progress = st.progress(0.0, text="Starte X-Hashtag-Analyse...")
                        logs = []
                        success_cnt = 0
                        for idx, tag in enumerate(tags, start=1):
                            progress.progress((idx - 1) / len(tags), text=f"Analysiere #{tag} ({idx}/{len(tags)})...")
                            ok, log_out = run_live_pipeline(platform="x", target=tag, max_items=x_max_tweets)
                            logs.append(f"=== X #{tag} ({'OK' if ok else 'FEHLER'}) ===\n{log_out}")
                            if ok:
                                success_cnt += 1
                            progress.progress(idx / len(tags))

                        st.cache_data.clear()
                        if success_cnt == len(tags):
                            st.success(f"{success_cnt}/{len(tags)} Hashtag(s) erfolgreich analysiert & in Neon gespeichert.")
                        else:
                            st.warning(f"{success_cnt}/{len(tags)} Hashtag(s) erfolgreich analysiert.")
                        with st.expander("Ausgabeprotokoll anzeigen"):
                            st.code("\n\n".join(logs), language="text")

                if save_x_watchlist:
                    tags = _parse_hashtag_list(x_tags_input)
                    if not tags:
                        st.warning("Bitte gib mindestens einen Hashtag ein.")
                    else:
                        try:
                            with DatabaseClient() as db:
                                for tag in tags:
                                    db.add_watchlist_item(
                                        platform="x",
                                        target_value=f"#{tag}",
                                        display_label=f"#{tag}",
                                        config={"max_items": x_max_tweets},
                                        is_active=True,
                                    )
                            st.cache_data.clear()
                            st.success(f"{len(tags)} Hashtag(s) zur Watchlist hinzugefügt.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Watchlist-Speicherung fehlgeschlagen: {exc}")

        with col_rd:
            with st.container(border=True):
                st.markdown("#### Reddit-Subreddit & Thread")
                rd_target_input = st.text_input(
                    "Subreddit(s) oder Thread-URL (kommagetrennt)",
                    placeholder="z. B. r/Subreddit oder Thread-URL",
                    key="rd_target_input",
                )
                rd_c1, rd_c2 = st.columns(2)
                with rd_c1:
                    rd_max_comments = int(
                        st.number_input("Max. Kommentare", min_value=10, max_value=200, value=50, step=10, key="rd_max_comments")
                    )
                with rd_c2:
                    rd_max_posts = int(
                        st.number_input("Threads/Subreddit", min_value=1, max_value=10, value=3, step=1, key="rd_max_posts")
                    )
                render_html(_render_reddit_source_status())

                rd_b1, rd_b2 = st.columns(2)
                with rd_b1:
                    run_rd_now = st.button("Sofort analysieren", width="stretch", type="primary", key="run_rd_now")
                with rd_b2:
                    save_rd_watchlist = st.button("Zur Watchlist hinzufügen", width="stretch", key="save_rd_wl")

                if run_rd_now:
                    targets = [t.strip() for t in rd_target_input.split(",") if t.strip()]
                    if not targets:
                        st.warning("Bitte gib mindestens ein Subreddit (z. B. r/Subreddit) oder eine Thread-URL ein.")
                    else:
                        progress = st.progress(0.0, text="Starte Reddit-Analyse...")
                        logs = []
                        success_cnt = 0
                        for idx, tgt in enumerate(targets, start=1):
                            progress.progress((idx - 1) / len(targets), text=f"Analysiere {tgt} ({idx}/{len(targets)})...")
                            ok, log_out = run_live_pipeline(
                                platform="reddit",
                                target=tgt,
                                max_items=rd_max_comments,
                                max_videos=rd_max_posts,
                            )
                            logs.append(f"=== Reddit {tgt} ({'OK' if ok else 'FEHLER'}) ===\n{log_out}")
                            if ok:
                                success_cnt += 1
                            progress.progress(idx / len(targets))

                        st.cache_data.clear()
                        if success_cnt == len(targets):
                            st.success(f"{success_cnt}/{len(targets)} Reddit-Ziel(e) erfolgreich analysiert & in Neon gespeichert.")
                        else:
                            st.warning(f"{success_cnt}/{len(targets)} Reddit-Ziel(e) erfolgreich analysiert.")
                        with st.expander("Ausgabeprotokoll anzeigen"):
                            st.code("\n\n".join(logs), language="text")

                if save_rd_watchlist:
                    targets = [t.strip() for t in rd_target_input.split(",") if t.strip()]
                    if not targets:
                        st.warning("Bitte gib mindestens ein Subreddit oder eine Thread-URL ein.")
                    else:
                        try:
                            with DatabaseClient() as db:
                                for tgt in targets:
                                    kind, val = parse_reddit_target(tgt)
                                    canon = f"r/{val}" if kind == "subreddit" else f"reddit_post:{val}"
                                    db.add_watchlist_item(
                                        platform="reddit",
                                        target_value=canon,
                                        display_label=canon,
                                        config={"max_items": rd_max_comments, "max_posts": rd_max_posts},
                                        is_active=True,
                                    )
                            st.cache_data.clear()
                            st.success(f"{len(targets)} Reddit-Ziel(e) zur Watchlist hinzugefügt.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Watchlist-Speicherung fehlgeschlagen: {exc}")

        # --- Gespeicherte Watchlist ---
        active_items = [w for w in watchlist_items if w.get("is_active")]
        render_section_header(
            "Gespeicherte Watchlist",
            subtitle="Dauerhaft gespeicherte YouTube-Kanäle, X-Hashtags und Reddit-Subreddits für wiederkehrende oder gezielte Einzel-Scans.",
            badge=f"{len(active_items)} aktiv / {len(watchlist_items)} gesamt",
        )
        wl_h1, wl_h2 = st.columns([3.5, 2.0])
        with wl_h2:
            scan_all_clicked = st.button(
                f"Alle aktiven Ziele jetzt scannen ({len(active_items)})",
                type="primary",
                width="stretch",
                disabled=not active_items,
            )

        if scan_all_clicked and active_items:
            progress = st.progress(0.0, text="Starte Watchlist-Durchlauf...")
            scan_logs: list[str] = []
            ok_count = 0
            for idx, item in enumerate(active_items, start=1):
                item_id = int(item["id"])
                plat = str(item["platform"])
                target_val = str(item["target_value"])
                cfg = item.get("config") or {}
                progress.progress((idx - 1) / len(active_items), text=f"Scanne {idx}/{len(active_items)}: [{plat}] {target_val}...")
                ok, log_out = run_live_pipeline(
                    platform=plat,
                    target=target_val,
                    max_items=int(cfg.get("max_items", 100)),
                    max_videos=int(cfg.get("max_posts" if plat == "reddit" else "max_videos", 3)),
                    exclude_shorts=bool(cfg.get("exclude_shorts", False)),
                )
                scan_logs.append(f"=== [{plat}] {target_val} ({'OK' if ok else 'FEHLER'}) ===\n{log_out}")
                if ok:
                    ok_count += 1
                    with DatabaseClient() as db:
                        db.update_watchlist_last_scanned(item_id)
                progress.progress(idx / len(active_items))

            st.cache_data.clear()
            if ok_count == len(active_items):
                st.success(f"Alle {ok_count} aktiven Watchlist-Ziele erfolgreich gescannt.")
            else:
                st.warning(f"{ok_count}/{len(active_items)} Watchlist-Ziele erfolgreich gescannt.")
            with st.expander("Watchlist-Scan-Protokoll anzeigen"):
                st.code("\n\n".join(scan_logs), language="text")

        if not watchlist_items:
            render_empty_state(
                title="Watchlist ist leer",
                subtitle="Füge oben einen YouTube-Kanal, ein Reddit-Subreddit oder einen X-Hashtag zur dauerhaften Watchlist hinzu.",
            )
        else:
            h1, h2, h3, h4, h5, h6 = st.columns([0.9, 2.3, 2.0, 1.9, 1.35, 1.45])
            h1.markdown("**Plattform**")
            h2.markdown("**Ziel**")
            h3.markdown("**Konfiguration**")
            h4.markdown("**Letzter Scan**")
            h5.markdown("**Status**")
            h6.markdown("**Aktionen**")

            for item in watchlist_items:
                item_id = int(item["id"])
                plat = str(item["platform"])
                is_active = bool(item.get("is_active", True))
                cfg = item.get("config") or {}
                cfg_parts = []
                if plat == "youtube":
                    cfg_parts.append(f"Videos: {cfg.get('max_videos', 3)}")
                    if cfg.get("exclude_shorts"):
                        cfg_parts.append("Ohne Shorts")
                elif plat == "reddit":
                    cfg_parts.append(f"Threads: {cfg.get('max_posts', 3)}")
                cfg_parts.append(f"Max: {cfg.get('max_items', 100)}")

                clean_target_lbl, target_url = _clean_watchlist_display(
                    plat, str(item.get("target_value") or ""), item.get("display_label")
                )

                r1, r2, r3, r4, r5, r6 = st.columns([0.9, 2.3, 2.0, 1.9, 1.35, 1.45])
                with r1:
                    render_html(render_platform_tag(plat))
                with r2:
                    if target_url and plat in ("youtube", "reddit"):
                        render_html(
                            f'<a class="bd-ev-link mono" style="font-size:0.86rem;" href="{html.escape(target_url, quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(clean_target_lbl)} ↗</a>'
                        )
                    else:
                        render_html(f'<span class="mono" style="font-weight:600; color:#F8FAFC;">{html.escape(clean_target_lbl)}</span>')
                with r3:
                    st.caption(" · ".join(cfg_parts))
                with r4:
                    scanned_val = item.get("last_scanned_at")
                    if scanned_val:
                        st.markdown(f"<span class='mono' style='font-size:0.80rem; color:#CBD5E1;'>{_format_dt_short(scanned_val)}</span>", unsafe_allow_html=True)
                    else:
                        render_html('<span class="bd-muted-ts">Noch nie</span>')
                with r5:
                    new_active = st.toggle(
                        "Aktiv" if is_active else "Pausiert",
                        value=is_active,
                        key=f"wl_toggle_sw_{item_id}",
                    )
                    if new_active != is_active:
                        with DatabaseClient() as db:
                            db.toggle_watchlist_item(item_id, is_active=new_active)
                        st.cache_data.clear()
                        st.rerun()
                with r6:
                    a_run, a_del = st.columns([1.0, 1.35])
                    with a_run:
                        if st.button("▶", key=f"wl_scan_one_{item_id}", help=f"{clean_target_lbl} jetzt einzeln scannen", width="stretch"):
                            with st.spinner(f"Scanne {clean_target_lbl}..."):
                                ok, log_out = run_live_pipeline(
                                    platform=plat,
                                    target=str(item["target_value"]),
                                    max_items=int(cfg.get("max_items", 100)),
                                    max_videos=int(cfg.get("max_posts" if plat == "reddit" else "max_videos", 3)),
                                    exclude_shorts=bool(cfg.get("exclude_shorts", False)),
                                )
                            if ok:
                                with DatabaseClient() as db:
                                    db.update_watchlist_last_scanned(item_id)
                                st.cache_data.clear()
                                st.success(f"`{clean_target_lbl}` erfolgreich gescannt.")
                            else:
                                st.error(f"Scan für `{clean_target_lbl}` fehlgeschlagen.")
                            with st.expander("Scan-Protokoll"):
                                st.code(log_out, language="text")
                    with a_del:
                        if st.button("🗑", key=f"wl_del_{item_id}", help=f"{clean_target_lbl} aus Watchlist löschen", width="stretch"):
                            with DatabaseClient() as db:
                                db.delete_watchlist_item(item_id)
                            st.cache_data.clear()
                            st.rerun()

        # --- ML-Kalibrierung & Active Learning ---
        n_bot_lbl = sum(1 for v in account_labels.values() if str(v.get("label") or "").lower() == "bot")
        n_hum_lbl = sum(1 for v in account_labels.values() if str(v.get("label") or "").lower() == "human")
        al_ready = n_bot_lbl >= 6 and n_hum_lbl >= 6
        calibrated_cnt = sum(
            1
            for a in all_accounts
            if ((a.get("indicators") or {}).get("ml_calibrator") or {}).get("anomaly_score") is not None
        )
        anomaly_cnt = sum(
            1
            for a in all_accounts
            if ((a.get("indicators") or {}).get("ml_calibrator") or {}).get("is_anomaly")
        )
        render_section_header(
            "ML-Kalibrierung & Active Learning",
            subtitle="Rekalibriert Entropie, 24h-Schlafphasen, zielübergreifende Ko-Aktivität, IsolationForest-Anomalien und Active-Learning-Gewichte direkt über den Neon-Bestand (ohne MiniLM-Neuladen).",
            badge="Active Learning AKTIV" if al_ready else f"Labels: {n_bot_lbl}/6 Bot · {n_hum_lbl}/6 Mensch",
        )
        with st.container(border=True):
            mc1, mc2, mc3 = st.columns([2.4, 1.5, 2.0])
            with mc1:
                status_pill = (
                    '<span class="bd-sev bd-sev-safe">ACTIVE LEARNING AKTIV</span>'
                    if al_ready
                    else '<span class="bd-sev bd-sev-warn">SAMMELT LABELS (AB 6/6)</span>'
                )
                render_html(
                    f"""
                    <div style="display:flex; flex-direction:column; gap:0.3rem;">
                        <div>{status_pill}</div>
                        <div style="font-size:0.82rem; color:#CBD5E1;">
                            Verifizierte Analyst-Labels: <b>{n_bot_lbl} Bot</b> · <b>{n_hum_lbl} Mensch</b><br>
                            IsolationForest kalibriert: <b>{calibrated_cnt}/{len(all_accounts)}</b> Accounts ({anomaly_cnt} Ausreißer)
                        </div>
                        <div style="font-size:0.75rem; color:#94A3B8;">
                            Bewerte Accounts im Bereich <i>Ermittlung → Dossier</i> als Bot oder Mensch und starte anschließend die Rekalibrierung.
                        </div>
                    </div>
                    """
                )
            with mc2:
                recal_plat = st.selectbox(
                    "Plattform-Umfang",
                    options=["Alle Plattformen", "youtube", "x", "reddit"],
                    index=0,
                    key="ml_recal_platform",
                )
            with mc3:
                st.markdown("<div style='height: 26px;'></div>", unsafe_allow_html=True)
                if st.button(
                    "Neon-Bestand neu kalibrieren",
                    type="primary",
                    width="stretch",
                    disabled=not bool(all_accounts),
                    key="btn_run_recalibrate",
                ):
                    cli_args = ["recalibrate"]
                    if recal_plat != "Alle Plattformen":
                        cli_args.extend(["--platform", recal_plat])
                    with st.spinner("Kalibriere Entropie, Ko-Aktivität, IsolationForest & Active Learning in Neon..."):
                        ok_rec, log_rec = _run_cli(cli_args)
                    st.cache_data.clear()
                    if ok_rec:
                        st.success("Neon-Bestand erfolgreich neu kalibriert!")
                    else:
                        st.error("Rekalibrierung fehlgeschlagen — Details im Protokoll.")
                    with st.expander("Rekalibrierungs-Protokoll", expanded=not ok_rec):
                        st.code(log_rec, language="text")

        # --- Danger Zone eingeklappt in Expander ---
        st.markdown("<div style='height: 0.75rem;'></div>", unsafe_allow_html=True)
        with st.expander("Danger Zone — Neon-Datenbank zurücksetzen", expanded=False):
            render_html(
                """
                <div class="bd-danger-box">
                    <div style="font-weight:700; color:#FCA5A5; font-size:0.95rem; margin-bottom:0.28rem;">
                        Unwiderrufliche Bereinigung der Neon-Datenbank
                    </div>
                    <div style="font-size:0.83rem; color:#CBD5E1;">
                        Gelöschte Analysedaten (Accounts, Posts, Kampagnen sowie lokale JSON-Dateien unter
                        <code>data/raw/</code>) können nicht wiederhergestellt werden. Aktiviere zur Sicherheit zuerst die Bestätigung.
                    </div>
                </div>
                """
            )

            confirm_clear = st.checkbox(
                "Ja, Analysedaten unwiderruflich löschen",
                value=False,
                key="confirm_clear_db_checkbox",
            )

            d1, d2 = st.columns(2)
            with d1:
                if st.button(
                    "Datenbank-Reset (Analysedaten leeren, Watchlist behalten)",
                    width="stretch",
                    disabled=not confirm_clear,
                    key="btn_clear_analysis_keep_wl",
                ):
                    with DatabaseClient() as db:
                        res = db.clear_analysis_data(keep_watchlist=True, clear_raw_files=True)
                    st.cache_data.clear()
                    st.session_state.pop("yt_resolved_videos", None)
                    st.success(
                        f"Bereinigt: {res['accounts']} Accounts, {res['posts']} Posts, "
                        f"{res['campaigns']} Kampagnen, {res['raw_files']} Rohdateien (Watchlist behalten)."
                    )
                    st.rerun()

            with d2:
                if st.button(
                    "Kompletten Reset durchführen (inkl. Watchlist)",
                    type="primary",
                    width="stretch",
                    disabled=not confirm_clear,
                    key="btn_clear_all_incl_wl",
                ):
                    with DatabaseClient() as db:
                        res = db.clear_analysis_data(keep_watchlist=False, clear_raw_files=True)
                    st.cache_data.clear()
                    st.session_state.pop("yt_resolved_videos", None)
                    st.success(
                        f"Kompletter Reset: {res['accounts']} Accounts, {res['posts']} Posts, "
                        f"{res['campaigns']} Kampagnen, {res['watchlist']} Watchlist-Einträge gelöscht."
                    )
                    st.rerun()

            if context_labels:
                t_col1, t_col2 = st.columns([3.5, 1.5])
                with t_col1:
                    del_ctx = st.selectbox(
                        "Oder einzelnes Ziel (Video / Post / Subreddit / Hashtag) gezielt entfernen",
                        options=sorted(context_labels.keys()),
                        format_func=lambda c: context_labels.get(c, c),
                        key="delete_single_target_select",
                    )
                with t_col2:
                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                    if st.button(
                        "Ausgewähltes Ziel löschen",
                        width="stretch",
                        disabled=not confirm_clear,
                        key="btn_delete_single_target",
                    ):
                        with DatabaseClient() as db:
                            res = db.delete_target_data(del_ctx, clear_raw_file=True)
                        st.cache_data.clear()
                        st.success(
                            f"Ziel `{del_ctx}` entfernt ({res['posts']} Posts, {res['campaigns']} Kampagnen, "
                            f"{res['accounts']} verwaiste Accounts)."
                        )
                        st.rerun()


if __name__ == "__main__":
    main()
