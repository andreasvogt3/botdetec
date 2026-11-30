"""Interactive Streamlit dashboard for botdetec backed directly by Neon PostgreSQL.

Designed for fast UI startup: reads precomputed results directly from Neon via
database/db_client.py without importing sentence-transformers or PyTorch on load.
"""

from __future__ import annotations

import itertools
import json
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
from database import DatabaseClient

PROJECT_ROOT = Path(__file__).resolve().parent
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

BOT_TYPE_COLORS: dict[str, str] = {
    "Krypto/Phishing-Spam": "#ef4444",
    "Koordinierte Kampagne / Astroturfing": "#f97316",
    "Klick-Bait/Malware": "#eab308",
    "Engagement-Farming": "#a855f7",
    "Unauffällig": "#10b981",
}

EDGE_TYPE_STYLE: dict[str, tuple[str, str]] = {
    "shared_text_cluster": ("#ef4444", "Gemeinsamer Text-Cluster (DBSCAN)"),
    "sync_burst": ("#f59e0b", "Synchroner Zeit-Burst (<= 60s)"),
    "youtube_reply_chain": ("#38bdf8", "YouTube-Antwortkette"),
}


# ---------------------------------------------------------------------------
# Lightweight helpers (no heavy ML imports)
# ---------------------------------------------------------------------------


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


def _format_dt_short(value: Any) -> str:
    """Format timestamp compactly for UI display."""
    dt = _parse_dt(value)
    return dt.strftime("%Y-%m-%d %H:%M UTC") if dt is not None else "Noch nie"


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


def _score_badge(score: float) -> str:
    """Return a colored emoji + score badge for compact Markdown/card headers."""
    if score >= 70.0:
        return f"🔴 **{score:.1f}**"
    if score >= 50.0:
        return f"🟠 **{score:.1f}**"
    if score >= 30.0:
        return f"🟡 **{score:.1f}**"
    return f"🟢 **{score:.1f}**"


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
        short_title = title if len(title) <= 60 else f"{title[:57]}..."
        return f"📺 {short_title} ({vid})"
    tag = str(meta.get("hashtag") or f"#{ctx.removeprefix('hashtag:')}")
    return f"𝕏 {tag}"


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

    # Multi-account Spintax/text cluster combined with elevated suspicion
    if post.get("cluster_id") and acc_score >= 30.0:
        return True

    return False


def _build_post_suspicion_reason(
    post: Mapping[str, Any],
    account: Optional[Mapping[str, Any]],
) -> str:
    """Build a crisp, concrete suspicion rationale string for a comment/post."""
    parts: list[str] = []
    beh = post.get("behavior_metrics") or {}
    nlp = post.get("nlp_metrics") or {}
    acc = account or {}
    acc_ind = acc.get("indicators") or {}
    acc_beh = acc_ind.get("behavior_summary") or {}

    if beh.get("has_suspicious_url") or beh.get("has_scam_cta"):
        parts.append("Krypto-/Phishing-URL bzw. Scam-CTA")
    if post.get("cluster_id"):
        short_cluster = str(post["cluster_id"]).split(":")[-1]
        parts.append(f"Spintax-/Text-Cluster {short_cluster}")
    hijack = float(nlp.get("hashtag_hijacking_score") or 0.0)
    if hijack >= 0.45:
        parts.append(f"Hashtag-Hijacking ({hijack:.2f})")
    if beh.get("in_sync_burst"):
        peers = beh.get("burst_peer_count") or 0
        parts.append(f"Sync-Burst ({peers} Peers <= 60s)")
    if beh.get("has_unicode_obfuscation"):
        parts.append("Unicode-/Homoglyphen-Obfuskation")
    if beh.get("in_scam_reply_chain"):
        parts.append("Scam-Antwortkette")

    age = acc.get("account_age_days")
    if age is not None and float(age) < 14.0:
        parts.append(f"{float(age):.1f} Tage alter Account")
    if acc_beh.get("is_default_avatar"):
        parts.append("Default-Avatar")
    if acc_beh.get("has_numeric_handle"):
        parts.append("Numerisches Handle")

    if not parts:
        reasons = acc_ind.get("reasons") or []
        return reasons[0] if reasons else f"Account-Score {float(acc.get('bot_score') or 0.0):.1f}"
    return " + ".join(parts)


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


# ---------------------------------------------------------------------------
# Enrichment, Filtering, Sorting & Export builders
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
    """Flatten account records with post/channel summaries for display, sorting, and export."""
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
            {context_labels.get(str(p.get("target_context")), str(p.get("target_context"))) for p in acc_posts if p.get("target_context")}
        )
        ch_names = sorted(
            {ch for p in acc_posts if (ch := _extract_yt_channel_label(p))}
        )
        latest_dt = max(
            (dt for p in acc_posts if (dt := _parse_dt(p.get("published_at"))) is not None),
            default=None,
        )
        top_3_indicators = " | ".join(
            f"{s.get('name')} (+{s.get('weight')})" for s in sorted(signals, key=lambda x: -float(x.get("weight") or 0))[:3]
        ) or "Keine"

        rows.append(
            {
                "account_id": aid,
                "Plattform": acc.get("platform"),
                "Handle": acc.get("handle") or aid,
                "Anzeigename": acc.get("display_name") or "-",
                "Bot-Score": round(float(acc.get("bot_score") or 0.0), 1),
                "Bot-Typ": acc.get("bot_type") or "Unauffällig",
                "Starke Signale": int(ind.get("strong_signal_count") or 0),
                "Verdächtige Posts": susp_post_cnt,
                "Posts gesamt": len(acc_posts),
                "Kanäle / Videos / Hashtags": ", ".join(ctx_names) if ctx_names else "-",
                "YouTube-Kanäle": ", ".join(ch_names) if ch_names else "-",
                "Alter (Tage)": (
                    round(float(acc["account_age_days"]), 1)
                    if acc.get("account_age_days") is not None
                    else None
                ),
                "Neueste Aktivität": latest_dt.strftime("%Y-%m-%d %H:%M UTC") if latest_dt else "-",
                "_latest_ts": latest_dt.timestamp() if latest_dt else 0.0,
                "Follower / Abos": acc.get("followers_count"),
                "Following": acc.get("following_count"),
                "Videos / Tweets": acc.get("media_count"),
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
        "Bot-Score",
        "Bot-Typ",
        "Starke Signale",
        "Verdächtige Posts",
        "Posts gesamt",
        "Kanäle / Videos / Hashtags",
        "YouTube-Kanäle",
        "Alter (Tage)",
        "Neueste Aktivität",
        "_latest_ts",
        "Follower / Abos",
        "Following",
        "Videos / Tweets",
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
    """Sort the accounts DataFrame according to the selected sidebar sort mode."""
    if df.empty:
        return df
    if sort_mode == "Anzahl verdächtiger Kommentare":
        return df.sort_values(
            by=["Verdächtige Posts", "Bot-Score", "Handle"],
            ascending=[False, False, True],
        )
    if sort_mode == "Kanal / Video":
        return df.sort_values(
            by=["Kanäle / Videos / Hashtags", "Bot-Score", "Handle"],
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

        rows.append(
            {
                "post_id": str(post.get("post_id") or ""),
                "account_id": aid,
                "Plattform": post.get("platform"),
                "Autor": acc.get("handle") or aid,
                "Bot-Score": round(float(acc.get("bot_score") or 0.0), 1),
                "Bot-Typ": acc.get("bot_type") or "Unauffällig",
                "Quelle": source_display,
                "YouTube-Kanal": ch_label or "-",
                "Kontext": ctx_label,
                "Link": _extract_post_url(post) or "",
                "Text": str(post.get("text") or ""),
                "Verdachtsgrund": _build_post_suspicion_reason(post, acc),
                "Veröffentlicht": pub_dt.strftime("%Y-%m-%d %H:%M UTC") if pub_dt else "-",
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
        "Bot-Score",
        "Bot-Typ",
        "Quelle",
        "YouTube-Kanal",
        "Kontext",
        "Link",
        "Text",
        "Verdachtsgrund",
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
# Interactive NetworkX + Plotly Graph Builder (Tab 5)
# ---------------------------------------------------------------------------


def build_campaign_network_figure(
    campaign: Mapping[str, Any],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaign_posts: Sequence[Mapping[str, Any]],
    burst_window_seconds: float = 60.0,
) -> tuple[go.Figure, dict[str, int]]:
    """Construct an interactive Plotly network graph from NetworkX coordination edges."""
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
    for post in campaign_posts:
        cid = post.get("cluster_id")
        if cid:
            by_cluster[str(cid)].add(str(post["account_id"]))
    for members in by_cluster.values():
        for u, v in itertools.combinations(sorted(members), 2):
            add_edge(u, v, "shared_text_cluster")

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

    if platform == "youtube":
        by_parent: dict[str, set[str]] = defaultdict(set)
        for post in campaign_posts:
            parent_id = post.get("parent_post_id")
            if post.get("is_reply") and parent_id:
                by_parent[str(parent_id)].add(str(post["account_id"]))
        for members in by_parent.values():
            for u, v in itertools.combinations(sorted(members), 2):
                add_edge(u, v, "youtube_reply_chain")

    pos = (
        nx.spring_layout(graph, seed=42, k=1.1)
        if graph.number_of_nodes() > 1
        else {aid: (0.0, 0.0) for aid in graph.nodes()}
    )

    edge_traces: list[go.Scatter] = []
    edge_counts: Counter[str] = Counter()

    for sig_type, (color, label) in EDGE_TYPE_STYLE.items():
        edge_x: list[Optional[float]] = []
        edge_y: list[Optional[float]] = []
        for u, v, edata in graph.edges(data=True):
            if sig_type in edata.get("signals", ()):
                edge_counts[sig_type] += 1
                x0, y0 = pos[u]
                x1, y1 = pos[v]
                edge_x.extend([x0, x1, None])
                edge_y.extend([y0, y1, None])
        if edge_x:
            edge_traces.append(
                go.Scatter(
                    x=edge_x,
                    y=edge_y,
                    mode="lines",
                    name=label,
                    line={"width": 2.2, "color": color},
                    opacity=0.65,
                    hoverinfo="none",
                )
            )

    regular_x, regular_y, regular_text, regular_hover, regular_size, regular_color = [], [], [], [], [], []
    pz_x, pz_y, pz_text, pz_hover = [], [], [], []

    for aid, ndata in graph.nodes(data=True):
        x, y = pos[aid]
        earliest = min(
            (_parse_dt(p.get("published_at")) for p in posts_by_acc.get(aid, []) if _parse_dt(p.get("published_at"))),
            default=None,
        )
        earliest_str = earliest.strftime("%Y-%m-%d %H:%M:%S UTC") if earliest else "-"
        degree = graph.degree(aid)
        hover_html = (
            f"<b>{ndata['handle']}</b>"
            f"{' ⭐ (PATIENT ZERO)' if ndata['is_patient_zero'] else ''}<br>"
            f"Account-ID: {aid}<br>"
            f"Bot-Score: <b>{ndata['bot_score']:.1f}</b> ({ndata['bot_type']})<br>"
            f"Posts in Kampagne: {ndata['post_count']} | Verbindungen: {degree}<br>"
            f"Erster Post: {earliest_str}"
        )

        if ndata["is_patient_zero"]:
            pz_x.append(x)
            pz_y.append(y)
            pz_text.append(f"⭐ {ndata['handle']}")
            pz_hover.append(hover_html)
        else:
            regular_x.append(x)
            regular_y.append(y)
            regular_text.append(ndata["handle"])
            regular_hover.append(hover_html)
            regular_size.append(22 + min(18, ndata["post_count"] * 4))
            regular_color.append(ndata["bot_score"])

    traces: list[go.Scatter] = list(edge_traces)

    if regular_x:
        traces.append(
            go.Scatter(
                x=regular_x,
                y=regular_y,
                mode="markers+text",
                name="Kampagnen-Accounts",
                text=regular_text,
                textposition="top center",
                hovertext=regular_hover,
                hoverinfo="text",
                marker={
                    "size": regular_size,
                    "color": regular_color,
                    "colorscale": "YlOrRd",
                    "cmin": 0,
                    "cmax": 100,
                    "showscale": True,
                    "colorbar": {"title": "Bot-Score", "thickness": 14},
                    "line": {"width": 2, "color": "#ffffff"},
                },
            )
        )

    if pz_x:
        traces.append(
            go.Scatter(
                x=pz_x,
                y=pz_y,
                mode="markers+text",
                name="Patient Zero (Erster Account)",
                text=pz_text,
                textposition="bottom center",
                hovertext=pz_hover,
                hoverinfo="text",
                marker={
                    "symbol": "star",
                    "size": 34,
                    "color": "#facc15",
                    "line": {"width": 2.5, "color": "#111827"},
                },
            )
        )

    fig = go.Figure(
        data=traces,
        layout=go.Layout(
            title=f"Koordinations-Netzwerk: {campaign.get('campaign_id')}",
            showlegend=True,
            hovermode="closest",
            margin={"b": 20, "l": 10, "r": 10, "t": 50},
            height=500,
            xaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
            yaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
            legend={"orientation": "h", "yanchor": "bottom", "y": -0.12, "xanchor": "left", "x": 0},
        ),
    )
    return fig, dict(edge_counts)


# ---------------------------------------------------------------------------
# Live Collector + Analyzer Subprocess Runners
# ---------------------------------------------------------------------------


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
# Main Streamlit Application
# ---------------------------------------------------------------------------


def main() -> None:
    """Render the interactive botdetec Streamlit dashboard."""
    st.set_page_config(
        page_title="botdetec – Bot-Erkennungs-Dashboard",
        page_icon="🛡️",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.markdown(
        """
        <style>
        div[data-testid="stMetric"] {
            background: rgba(148, 163, 184, 0.08);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 12px;
            padding: 14px 18px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title("🛡️ botdetec – Bot-Erkennungs-Dashboard")
    st.caption(
        "Live-Auswertung aus Neon PostgreSQL (YouTube & X) · Explainable AI · NetworkX-Kampagnen · Watchlist"
    )

    try:
        all_accounts = load_all_accounts()
        all_posts = load_all_posts()
        all_campaigns = load_all_campaigns()
        watchlist_items = load_watchlist_items()
    except Exception as exc:
        st.error(
            f"Verbindung zur Neon-Datenbank fehlgeschlagen: {exc}\n\n"
            "Prüfe `DATABASE_URL` in `.env` und führe bei Bedarf `python3 main.py analyze --input data/raw/` aus."
        )
        return

    accounts_by_id: dict[str, dict[str, Any]] = {
        str(a["account_id"]): a for a in all_accounts
    }
    posts_by_account_all: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in all_posts:
        posts_by_account_all[str(p["account_id"])].append(p)

    context_labels, channel_to_contexts, yt_channel_options = build_context_catalog(all_posts)

    # Sync ?dossier=<account_id> query parameter into session state
    qp_dossier = st.query_params.get("dossier")
    if qp_dossier and qp_dossier in accounts_by_id:
        st.session_state["dossier_account_id"] = qp_dossier

    # --- Sidebar: Filter, Sortierung, Export & Datenverwaltung ---
    with st.sidebar:
        st.header("🔍 Filter & Sortierung")

        if st.button("🔄 Daten aus Neon neu laden", width="stretch"):
            st.cache_data.clear()
            st.rerun()

        platform_choice = st.selectbox(
            "Plattform",
            options=["Alle", "youtube", "x"],
            index=0,
        )

        # YouTube channel dropdown
        selected_yt_channel = st.selectbox(
            "YouTube-Kanal",
            options=["Alle Kanäle", *yt_channel_options],
            index=0,
            disabled=(platform_choice == "x" or not yt_channel_options),
        )

        # Target context (Video / Hashtag) dropdown constrained by platform & YT channel
        available_contexts = sorted(
            ctx
            for ctx in context_labels
            if (platform_choice == "Alle" or (platform_choice == "youtube" and ctx.startswith("video:")) or (platform_choice == "x" and ctx.startswith("hashtag:")))
            and (selected_yt_channel == "Alle Kanäle" or ctx in channel_to_contexts.get(selected_yt_channel, set()))
        )
        selected_context = st.selectbox(
            "Video / Hashtag",
            options=["Alle Videos / Hashtags", *available_contexts],
            format_func=lambda c: c if c == "Alle Videos / Hashtags" else context_labels.get(c, c),
            index=0,
        )

        min_score = st.slider(
            "Mindest-Bot-Score",
            min_value=0,
            max_value=100,
            value=0,
            step=1,
        )

        available_bot_types = sorted(
            {str(a.get("bot_type") or "Unauffällig") for a in all_accounts}
            | set(BOT_TYPE_COLORS.keys())
        )
        selected_bot_types = st.multiselect(
            "Bot-Typ",
            options=available_bot_types,
            default=available_bot_types,
        )

        sort_mode = st.selectbox(
            "Sortierung (Accounts)",
            options=[
                "Bot-Score (absteigend)",
                "Anzahl verdächtiger Kommentare",
                "Kanal / Video",
                "Neueste Aktivität",
            ],
            index=0,
        )

        # Apply filters to posts first so channel & video/hashtag filters propagate cleanly
        filtered_posts = [
            p
            for p in all_posts
            if (platform_choice == "Alle" or p.get("platform") == platform_choice)
            and (
                selected_yt_channel == "Alle Kanäle"
                or _extract_yt_channel_label(p) == selected_yt_channel
            )
            and (
                selected_context == "Alle Videos / Hashtags"
                or str(p.get("target_context")) == selected_context
            )
        ]

        posts_by_account_filtered: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for p in filtered_posts:
            posts_by_account_filtered[str(p["account_id"])].append(p)

        context_filter_active = (
            selected_yt_channel != "Alle Kanäle" or selected_context != "Alle Videos / Hashtags"
        )
        eligible_aids = set(posts_by_account_filtered.keys())

        filtered_accounts = [
            acc
            for acc in all_accounts
            if (platform_choice == "Alle" or acc.get("platform") == platform_choice)
            and (not context_filter_active or str(acc["account_id"]) in eligible_aids)
            and float(acc.get("bot_score") or 0.0) >= float(min_score)
            and str(acc.get("bot_type") or "Unauffällig") in selected_bot_types
        ]

        filtered_account_ids = {str(a["account_id"]) for a in filtered_accounts}
        filtered_posts_by_selected_accounts = [
            p for p in filtered_posts if str(p["account_id"]) in filtered_account_ids
        ]

        filtered_campaigns = [
            camp
            for camp in all_campaigns
            if (platform_choice == "Alle" or camp.get("platform") == platform_choice)
            and (
                selected_yt_channel == "Alle Kanäle"
                or str(camp.get("target_context")) in channel_to_contexts.get(selected_yt_channel, set())
            )
            and (
                selected_context == "Alle Videos / Hashtags"
                or str(camp.get("target_context")) == selected_context
            )
        ]

        filtered_df = build_accounts_dataframe(
            filtered_accounts,
            posts_by_account=posts_by_account_filtered if context_filter_active else posts_by_account_all,
            context_labels=context_labels,
        )
        filtered_df = sort_accounts_dataframe(filtered_df, sort_mode=sort_mode)

        # --- Export ---
        st.divider()
        st.subheader("📦 Export (Gefilterte Daten)")
        st.caption(f"{len(filtered_accounts)} von {len(all_accounts)} Accounts ausgewählt")

        timestamp_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        st.download_button(
            label="📥 CSV-Export (Accounts)",
            data=build_export_csv(filtered_df),
            file_name=f"botdetec_accounts_{timestamp_tag}.csv",
            mime="text/csv",
            width="stretch",
            disabled=filtered_df.empty,
        )
        st.download_button(
            label="📥 JSON-Export (inkl. Indikatoren)",
            data=build_export_json(filtered_accounts),
            file_name=f"botdetec_accounts_{timestamp_tag}.json",
            mime="application/json",
            width="stretch",
            disabled=not filtered_accounts,
        )

        # --- Datenverwaltung / Clear-Funktion ---
        st.divider()
        st.subheader("🗄️ Datenverwaltung")
        with st.expander("🗑️ Datenbank bereinigen", expanded=False):
            st.warning(
                "Achtung: Gelöschte Analysedaten (Accounts, Posts, Kampagnen & lokale `data/raw/*.json`) "
                "können nicht wiederhergestellt werden."
            )
            confirm_clear = st.checkbox(
                "Ja, Analysedaten unwiderruflich löschen",
                value=False,
                key="confirm_clear_db_checkbox",
            )

            if st.button(
                "Alle Analysedaten leeren (Watchlist behalten)",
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
                st.markdown("---")
                st.caption("Einzelnes Ziel gezielt entfernen:")
                del_ctx = st.selectbox(
                    "Ziel zum Löschen",
                    options=sorted(context_labels.keys()),
                    format_func=lambda c: context_labels.get(c, c),
                    key="delete_single_target_select",
                )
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

    # --- Main Tabs ---
    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(
        [
            "📊 Übersicht & Bot-Ranking",
            "🚨 Verdächtige Kommentare & Posts",
            "🕵️ Verdächtige Accounts",
            "📋 Account-Steckbrief (Dossier)",
            "🕸️ Kampagnen & Netzwerk-Graph",
            "🎯 Ziele & Watchlist",
        ]
    )

    # =======================================================================
    # TAB 1: Übersicht & Bot-Ranking
    # =======================================================================
    with tab1:
        total_filtered = len(filtered_accounts)
        high_risk_count = sum(
            1 for a in filtered_accounts if float(a.get("bot_score") or 0.0) >= 70.0
        )
        avg_score = (
            sum(float(a.get("bot_score") or 0.0) for a in filtered_accounts) / total_filtered
            if total_filtered
            else 0.0
        )
        high_risk_pct = (high_risk_count / total_filtered * 100.0) if total_filtered else 0.0

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Analysierte Accounts", f"{total_filtered}", f"Gesamt DB: {len(all_accounts)}")
        k2.metric("Hochverdächtige Bots (≥ 70)", f"{high_risk_count}", f"{high_risk_pct:.1f}% Anteil")
        k3.metric("Erkannte Kampagnen", f"{len(filtered_campaigns)}")
        k4.metric("Ø Bot-Score", f"{avg_score:.1f} / 100")

        st.markdown("")

        if filtered_df.empty:
            st.info("Keine Accounts entsprechen den aktuellen Filterkriterien.")
        else:
            c_left, c_right = st.columns([3, 2])

            with c_left:
                type_counts = filtered_df["Bot-Typ"].value_counts().reset_index()
                type_counts.columns = ["Bot-Typ", "Anzahl"]
                fig_types = px.bar(
                    type_counts,
                    x="Bot-Typ",
                    y="Anzahl",
                    color="Bot-Typ",
                    color_discrete_map=BOT_TYPE_COLORS,
                    text="Anzahl",
                    title="Verteilung der Bot-Typen",
                )
                fig_types.update_layout(
                    showlegend=False,
                    xaxis_title="",
                    yaxis_title="Anzahl Accounts",
                    height=340,
                    margin={"t": 45, "b": 20, "l": 10, "r": 10},
                )
                st.plotly_chart(fig_types, width="stretch")

            with c_right:
                fig_hist = px.histogram(
                    filtered_df,
                    x="Bot-Score",
                    color="Plattform",
                    nbins=20,
                    title="Bot-Score-Verteilung nach Plattform",
                    color_discrete_map={"x": "#38bdf8", "youtube": "#ef4444"},
                )
                fig_hist.add_vline(x=70, line_dash="dash", line_color="#f59e0b", annotation_text="Schwelle 70")
                fig_hist.update_layout(
                    xaxis_title="Bot-Score (0–100)",
                    yaxis_title="Accounts",
                    height=340,
                    margin={"t": 45, "b": 20, "l": 10, "r": 10},
                )
                st.plotly_chart(fig_hist, width="stretch")

            st.subheader(f"Interaktives Bot-Ranking (Sortierung: {sort_mode})")
            display_cols = [
                "Plattform",
                "Handle",
                "Bot-Score",
                "Bot-Typ",
                "Verdächtige Posts",
                "Kanäle / Videos / Hashtags",
                "Alter (Tage)",
                "Neueste Aktivität",
                "Haupt-Begründung",
            ]
            st.dataframe(
                filtered_df[display_cols],
                width="stretch",
                hide_index=True,
                column_config={
                    "Bot-Score": st.column_config.ProgressColumn(
                        "Bot-Score",
                        min_value=0,
                        max_value=100,
                        format="%.1f",
                    ),
                    "Alter (Tage)": st.column_config.NumberColumn(format="%.1f"),
                },
            )

    # =======================================================================
    # TAB 2: 🚨 Verdächtige Kommentare & Posts
    # =======================================================================
    with tab2:
        st.subheader("🚨 Verdächtige Kommentare & Posts")
        st.caption(
            "Alle Posts von Accounts über dem Score-Schwellenwert oder mit konkreten Auffälligkeiten "
            "(Scam-Links, Spintax-Cluster, Hashtag-Hijacking, Sync-Bursts, Unicode-Obfuskation)."
        )

        f1, f2, f3, f4 = st.columns([2, 3, 2, 2])
        with f1:
            post_score_threshold = st.slider(
                "Min. Account-Score für Posts",
                min_value=0,
                max_value=100,
                value=50,
                step=5,
                key="susp_posts_threshold",
            )
        with f2:
            search_query = st.text_input(
                "🔍 Volltextsuche (Text, Handle, Quelle, Verdachtsgrund)",
                placeholder="z. B. Airdrop, USDT, @wallet, Cluster...",
                key="susp_posts_search",
            ).strip()
        with f3:
            post_sort = st.selectbox(
                "Sortieren nach",
                options=[
                    "Bot-Score (absteigend)",
                    "Neueste zuerst",
                    "Likes (absteigend)",
                    "Quelle (Kanal / Video / Hashtag)",
                ],
                key="susp_posts_sort",
            )

        susp_posts_df = build_suspicious_posts_dataframe(
            posts=filtered_posts_by_selected_accounts,
            accounts_by_id=accounts_by_id,
            context_labels=context_labels,
            score_threshold=float(post_score_threshold),
        )

        if search_query and not susp_posts_df.empty:
            q_lower = search_query.lower()
            mask = (
                susp_posts_df["Text"].str.lower().str.contains(q_lower, regex=False)
                | susp_posts_df["Autor"].str.lower().str.contains(q_lower, regex=False)
                | susp_posts_df["Quelle"].str.lower().str.contains(q_lower, regex=False)
                | susp_posts_df["Verdachtsgrund"].str.lower().str.contains(q_lower, regex=False)
            )
            susp_posts_df = susp_posts_df[mask]

        if not susp_posts_df.empty:
            if post_sort == "Neueste zuerst":
                susp_posts_df = susp_posts_df.sort_values(by=["_published_ts", "Bot-Score"], ascending=[False, False])
            elif post_sort == "Likes (absteigend)":
                susp_posts_df = susp_posts_df.sort_values(by=["Likes", "Bot-Score"], ascending=[False, False])
            elif post_sort == "Quelle (Kanal / Video / Hashtag)":
                susp_posts_df = susp_posts_df.sort_values(by=["Quelle", "Bot-Score"], ascending=[True, False])
            else:
                susp_posts_df = susp_posts_df.sort_values(by=["Bot-Score", "_published_ts"], ascending=[False, False])

        with f4:
            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            st.download_button(
                label=f"📥 CSV-Export ({len(susp_posts_df)} Posts)",
                data=build_export_csv(susp_posts_df) if not susp_posts_df.empty else b"",
                file_name=f"botdetec_suspicious_posts_{timestamp_tag}.csv",
                mime="text/csv",
                width="stretch",
                disabled=susp_posts_df.empty,
            )

        if susp_posts_df.empty:
            st.info("Keine verdächtigen Kommentare oder Posts für die aktuellen Filter gefunden.")
        else:
            st.dataframe(
                susp_posts_df[
                    [
                        "Plattform",
                        "Autor",
                        "Bot-Score",
                        "Quelle",
                        "Verdachtsgrund",
                        "Text",
                        "Veröffentlicht",
                        "Likes",
                        "Link",
                    ]
                ],
                width="stretch",
                hide_index=True,
                column_config={
                    "Bot-Score": st.column_config.ProgressColumn(
                        "Bot-Score",
                        min_value=0,
                        max_value=100,
                        format="%.1f",
                    ),
                    "Link": st.column_config.LinkColumn("Direkt-Link", display_text="Öffnen ↗"),
                },
            )

            st.markdown(f"#### 🔎 Detailkarten ({min(len(susp_posts_df), 30)} von {len(susp_posts_df)})")
            for idx, row in susp_posts_df.head(30).iterrows():
                badge = _score_badge(float(row["Bot-Score"]))
                snippet = row["Text"].replace("\n", " ")
                short_snippet = snippet if len(snippet) <= 90 else f"{snippet[:87]}..."
                header = (
                    f"{badge} · **{row['Autor']}** (`{row['Plattform']}`) · "
                    f"{row['Quelle']} — \"{short_snippet}\""
                )
                with st.expander(header, expanded=(idx == susp_posts_df.index[0])):
                    c_meta, c_link = st.columns([4, 1])
                    with c_meta:
                        st.markdown(
                            f"**Autor:** `{row['Autor']}` ({row['Bot-Typ']}, Score: **{row['Bot-Score']:.1f}**)  \n"
                            f"**Quelle:** {row['Quelle']}  \n"
                            f"**Veröffentlicht:** `{row['Veröffentlicht']}` · **Likes:** `{row['Likes']}` · "
                            f"**Cluster:** `{row['cluster_id']}`"
                        )
                    with c_link:
                        if row["Link"]:
                            st.link_button("Quelle öffnen ↗", url=row["Link"], width="stretch")

                    st.info(f"**Verdachtsgrund:** {row['Verdachtsgrund']}")
                    st.markdown(f"> {row['Text']}")
                    if row["URLs"] or row["Hashtags"]:
                        st.caption(
                            f"Hashtags: `{row['Hashtags'] or '-'}` · URLs: `{row['URLs'] or '-'}`"
                        )

    # =======================================================================
    # TAB 3: 🕵️ Verdächtige Accounts (kompakt & handlungsorientiert)
    # =======================================================================
    with tab3:
        st.subheader("🕵️ Verdächtige Accounts – Kompakte Übersicht")
        st.caption(
            "Handlungsorientierte Übersicht aller auffälligen Accounts inkl. Top-3-Indikatoren, "
            "betroffener Kanäle/Videos und Direktzugriff auf das vollständige Account-Dossier."
        )

        sc1, sc2, sc3 = st.columns([2, 2, 2])
        with sc1:
            acc_susp_threshold = st.slider(
                "Verdachts-Schwellenwert (Bot-Score)",
                min_value=0,
                max_value=100,
                value=50,
                step=5,
                key="susp_acc_threshold",
            )
        with sc2:
            acc_group_by = st.selectbox(
                "Gruppieren nach",
                options=[
                    "Keine Gruppierung",
                    "Bot-Typ",
                    "Kanal / Video / Hashtag",
                    "Plattform",
                ],
                key="susp_acc_group",
            )
        with sc3:
            acc_sort_by = st.selectbox(
                "Sortieren nach",
                options=[
                    "Bot-Score (absteigend)",
                    "Anzahl verdächtiger Kommentare",
                    "Kanal / Video",
                    "Neueste Aktivität",
                ],
                key="susp_acc_sort",
            )

        susp_accounts_df = (
            filtered_df[filtered_df["Bot-Score"] >= float(acc_susp_threshold)].copy()
            if not filtered_df.empty and "Bot-Score" in filtered_df.columns
            else filtered_df.copy()
        )
        susp_accounts_df = sort_accounts_dataframe(susp_accounts_df, sort_mode=acc_sort_by)

        if susp_accounts_df.empty:
            st.info(
                f"Keine Accounts mit Bot-Score >= {acc_susp_threshold} in den aktuell gefilterten Daten."
            )
        else:
            m1, m2, m3 = st.columns(3)
            m1.metric("Verdächtige Accounts", str(len(susp_accounts_df)))
            m2.metric("Verdächtige Posts gesamt", str(int(susp_accounts_df["Verdächtige Posts"].sum())))
            m3.metric("Ø Bot-Score (Verdächtige)", f"{susp_accounts_df['Bot-Score'].mean():.1f} / 100")

            # Quick jump to Account Dossier
            jump_c1, jump_c2 = st.columns([3, 1])
            with jump_c1:
                jump_aid = st.selectbox(
                    "Direkt zum Account-Steckbrief (Dossier) springen",
                    options=susp_accounts_df["account_id"].tolist(),
                    format_func=lambda aid: (
                        f"[{accounts_by_id[aid]['platform']}] {accounts_by_id[aid].get('handle') or aid} "
                        f"— Score {float(accounts_by_id[aid].get('bot_score') or 0):.1f} "
                        f"({accounts_by_id[aid].get('bot_type')})"
                    ),
                    key="jump_to_dossier_select",
                )
            with jump_c2:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                if st.button("📋 Im Dossier laden", type="primary", width="stretch"):
                    st.session_state["dossier_account_id"] = jump_aid
                    st.query_params["dossier"] = jump_aid
                    st.success(
                        f"Account `{accounts_by_id[jump_aid].get('handle') or jump_aid}` wurde im Tab "
                        "**📋 Account-Steckbrief (Dossier)** vorausgewählt."
                    )

            compact_cols = [
                "Handle",
                "Plattform",
                "Bot-Score",
                "Bot-Typ",
                "Verdächtige Posts",
                "Kanäle / Videos / Hashtags",
                "Alter (Tage)",
                "Top-3-Indikatoren",
                "Dossier-Link",
            ]
            compact_col_config = {
                "Bot-Score": st.column_config.ProgressColumn(
                    "Bot-Score",
                    min_value=0,
                    max_value=100,
                    format="%.1f",
                ),
                "Alter (Tage)": st.column_config.NumberColumn(format="%.1f"),
                "Dossier-Link": st.column_config.LinkColumn(
                    "Steckbrief",
                    display_text="Dossier ↗",
                ),
            }

            if acc_group_by == "Keine Gruppierung":
                st.dataframe(
                    susp_accounts_df[compact_cols],
                    width="stretch",
                    hide_index=True,
                    column_config=compact_col_config,
                )
            else:
                group_col = {
                    "Bot-Typ": "Bot-Typ",
                    "Kanal / Video / Hashtag": "Kanäle / Videos / Hashtags",
                    "Plattform": "Plattform",
                }[acc_group_by]
                for group_val, group_df in susp_accounts_df.groupby(group_col, sort=False):
                    with st.expander(
                        f"**{group_val}** — {len(group_df)} Accounts · Ø Score {group_df['Bot-Score'].mean():.1f}",
                        expanded=True,
                    ):
                        st.dataframe(
                            group_df[compact_cols],
                            width="stretch",
                            hide_index=True,
                            column_config=compact_col_config,
                        )

    # =======================================================================
    # TAB 4: 📋 Account-Steckbrief (Dossier)
    # =======================================================================
    with tab4:
        if not all_accounts:
            st.info("Noch keine Accounts in der Neon-Datenbank vorhanden.")
        else:
            selectable_accounts = filtered_accounts if filtered_accounts else all_accounts
            account_options = [str(a["account_id"]) for a in selectable_accounts]

            # Ensure preselected dossier account is available even if outside narrow filter
            preselected = st.session_state.get("dossier_account_id")
            if preselected and preselected in accounts_by_id and preselected not in account_options:
                account_options = [preselected, *account_options]

            default_idx = account_options.index(preselected) if preselected in account_options else 0

            def _format_account_option(aid: str) -> str:
                acc = accounts_by_id[aid]
                return (
                    f"[{acc['platform']}] {acc.get('handle') or aid} — "
                    f"Score {float(acc.get('bot_score') or 0.0):.1f} ({acc.get('bot_type')})"
                )

            selected_aid = st.selectbox(
                "Account auswählen",
                options=account_options,
                index=default_idx,
                format_func=_format_account_option,
                key="dossier_selectbox",
            )
            st.session_state["dossier_account_id"] = selected_aid

            acc = accounts_by_id[selected_aid]
            ind = acc.get("indicators") or {}
            signals = ind.get("signals") or []
            reasons = ind.get("reasons") or []
            nlp_summary = ind.get("nlp_summary") or {}
            profile_meta = acc.get("profile_metadata") or {}
            account_posts = posts_by_account_all.get(selected_aid, [])

            st.subheader(
                f"{acc.get('handle') or selected_aid}  ·  {acc.get('display_name') or '-'}"
            )
            st.caption(
                f"Account-ID: `{selected_aid}` | Plattform: `{acc['platform']}` | "
                f"Erstellt: `{acc.get('account_created_at') or '-'}`"
            )

            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Bot-Score", f"{float(acc.get('bot_score') or 0.0):.1f} / 100")
            m2.metric("Bot-Typ", str(acc.get("bot_type") or "Unauffällig"))
            age_val = acc.get("account_age_days")
            m3.metric("Account-Alter", f"{age_val:.1f} Tage" if age_val is not None else "-")
            if acc["platform"] == "x":
                m4.metric(
                    "Follower / Following",
                    f"{acc.get('followers_count') or 0} / {acc.get('following_count') or 0}",
                )
                m5.metric(
                    "Tweets / Default-Avatar",
                    f"{acc.get('media_count') or 0} / {'Ja' if acc.get('is_default_avatar') else 'Nein'}",
                )
            else:
                m4.metric(
                    "Abonnenten",
                    "Versteckt" if acc.get("hidden_subscribers") else str(acc.get("followers_count") or 0),
                )
                m5.metric("Videos", str(acc.get("media_count") if acc.get("media_count") is not None else "-"))

            st.divider()
            col_xai, col_24h = st.columns([3, 2])

            with col_xai:
                st.markdown("#### 🧠 Explainable AI – Einzel-Signale & Gewichtungen")
                fp_cap = bool(ind.get("false_positive_cap_applied"))
                organic_damp = bool(ind.get("established_organic_dampening"))
                strong_cnt = int(ind.get("strong_signal_count") or 0)
                raw_score = float(ind.get("raw_score") or acc.get("bot_score") or 0.0)

                st.caption(
                    f"Roh-Score: **{raw_score:.1f}** · Starke Signale: **{strong_cnt}** · "
                    f"FP-Deckel aktiv: **{'Ja' if fp_cap else 'Nein'}** · "
                    f"Etablierter-Account-Dämpfung: **{'Ja' if organic_damp else 'Nein'}**"
                )

                if signals:
                    sig_df = pd.DataFrame(signals)
                    sig_df["Typ"] = sig_df["strong"].map({True: "Starkes Signal", False: "Schwaches Signal"})
                    fig_sig = px.bar(
                        sig_df,
                        x="weight",
                        y="name",
                        color="Typ",
                        orientation="h",
                        text="weight",
                        color_discrete_map={
                            "Starkes Signal": "#ef4444",
                            "Schwaches Signal": "#94a3b8",
                        },
                        title="Gewichtungsbeiträge pro Indikator",
                    )
                    fig_sig.update_layout(
                        xaxis_title="Gewichtung (Punkte)",
                        yaxis_title="",
                        height=max(240, 44 * len(sig_df) + 80),
                        margin={"t": 40, "b": 15, "l": 10, "r": 10},
                        yaxis={"categoryorder": "total ascending"},
                    )
                    st.plotly_chart(fig_sig, width="stretch")

                    st.dataframe(
                        sig_df[["name", "weight", "Typ", "reason"]].rename(
                            columns={"name": "Signal", "weight": "Gewicht", "reason": "Begründung"}
                        ),
                        width="stretch",
                        hide_index=True,
                    )
                else:
                    st.success("Keine verdächtigen Bot-Signale für diesen Account ausgelöst.")

                if reasons:
                    with st.expander("Textliche Gesamtbegründung & Roh-JSON (accounts.indicators)"):
                        for r in reasons:
                            st.markdown(f"- {r}")
                        st.json({"indicators": ind, "profile_metadata": profile_meta})

            with col_24h:
                st.markdown("#### 🕒 24h-Aktivitätsverteilung (UTC)")
                hour_counts = Counter(
                    dt.hour
                    for p in account_posts
                    if (dt := _parse_dt(p.get("published_at"))) is not None
                )
                hours_df = pd.DataFrame(
                    {
                        "Stunde (UTC)": [f"{h:02d}:00" for h in range(24)],
                        "Posts": [hour_counts.get(h, 0) for h in range(24)],
                    }
                )
                fig_24h = px.bar(
                    hours_df,
                    x="Stunde (UTC)",
                    y="Posts",
                    color_discrete_sequence=["#38bdf8"],
                    title=f"Posting-Uhrzeiten ({len(account_posts)} Posts)",
                )
                fig_24h.update_layout(
                    height=320,
                    xaxis_tickangle=-45,
                    margin={"t": 40, "b": 40, "l": 10, "r": 10},
                )
                st.plotly_chart(fig_24h, width="stretch")

                if nlp_summary:
                    st.markdown("#### 📌 NLP-Zusammenfassung")
                    st.json(nlp_summary)

            st.divider()
            st.markdown(f"#### 💬 Zugehörige Posts / Kommentare ({len(account_posts)})")
            if not account_posts:
                st.info("Keine Posts für diesen Account in der Datenbank gefunden.")
            else:
                post_rows: list[dict[str, Any]] = []
                for p in account_posts:
                    nlp_m = p.get("nlp_metrics") or {}
                    beh_m = p.get("behavior_metrics") or {}
                    ctx = str(p.get("target_context") or "")
                    post_rows.append(
                        {
                            "Veröffentlicht": _format_dt_short(p.get("published_at")),
                            "Quelle": context_labels.get(ctx, _extract_context_label(p)),
                            "Antwort": bool(p.get("is_reply", False)),
                            "Text": p.get("text") or "",
                            "Hashtags": ", ".join(f"#{h}" for h in (p.get("hashtags") or [])),
                            "URLs": ", ".join(p.get("urls") or []),
                            "cluster_id": p.get("cluster_id") or "-",
                            "hashtag_similarity": nlp_m.get("target_hashtag_similarity"),
                            "hashtag_heterogeneity": nlp_m.get("hashtag_heterogeneity"),
                            "hijacking_score": nlp_m.get("hashtag_hijacking_score"),
                            "Verdächtige URL": bool(beh_m.get("has_suspicious_url", False)),
                            "Sync-Burst": bool(beh_m.get("in_sync_burst", False)),
                            "Likes": int(p.get("like_count") or 0),
                            "Link": _extract_post_url(p) or "",
                        }
                    )
                st.dataframe(
                    pd.DataFrame(post_rows),
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "Link": st.column_config.LinkColumn("Quelle", display_text="Öffnen ↗"),
                    },
                )

    # =======================================================================
    # TAB 5: 🕸️ Kampagnen & Netzwerk-Graph
    # =======================================================================
    with tab5:
        if not filtered_campaigns:
            st.info(
                "Keine koordinierten Kampagnen für den aktuellen Filter in Neon gefunden."
            )
        else:
            camp_rows = []
            for camp in filtered_campaigns:
                pz_id = str(camp.get("patient_zero_account_id") or "")
                pz_acc = accounts_by_id.get(pz_id) or {}
                sig = camp.get("coordination_signals") or {}
                ctx = str(camp.get("target_context") or "")
                camp_rows.append(
                    {
                        "Campaign-ID": camp.get("campaign_id"),
                        "Plattform": camp.get("platform"),
                        "Kontext": context_labels.get(ctx, ctx),
                        "Kampagnentyp": camp.get("campaign_type"),
                        "Accounts": camp.get("account_count"),
                        "Posts": camp.get("post_count"),
                        "Ø Bot-Score": round(float(camp.get("avg_bot_score") or 0.0), 1),
                        "Patient Zero": f"{pz_acc.get('handle') or pz_id} ({pz_id})",
                        "Graph-Dichte": sig.get("graph_density"),
                        "Burst-Spanne (s)": sig.get("burst_span_seconds"),
                        "Erster Post": _format_dt_short(camp.get("first_post_at")),
                    }
                )

            st.subheader("Erkannte Kampagnen aus Neon (`campaigns`)")
            st.dataframe(pd.DataFrame(camp_rows), width="stretch", hide_index=True)

            campaign_ids = [str(c["campaign_id"]) for c in filtered_campaigns]
            selected_cid = st.selectbox("Kampagne für Netzwerk-Graph auswählen", options=campaign_ids)
            selected_camp = next(c for c in filtered_campaigns if str(c["campaign_id"]) == selected_cid)

            pz_id = str(selected_camp.get("patient_zero_account_id") or "")
            pz_acc = accounts_by_id.get(pz_id) or {}
            coord_sig = selected_camp.get("coordination_signals") or {}

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Kampagnentyp", str(selected_camp.get("campaign_type")))
            c2.metric("Patient Zero ⭐", str(pz_acc.get("handle") or pz_id))
            c3.metric(
                "Beteiligte Accounts / Posts",
                f"{selected_camp.get('account_count')} / {selected_camp.get('post_count')}",
            )
            burst_s = coord_sig.get("burst_span_seconds")
            c4.metric(
                "Graph-Dichte / Burst",
                f"{coord_sig.get('graph_density', 0.0):.2f} / {f'{burst_s:.1f}s' if burst_s is not None else '-'}",
            )

            member_id_set = {str(aid) for aid in (selected_camp.get("account_ids") or [])}
            camp_ctx = str(selected_camp.get("target_context") or "")
            camp_posts = [
                p
                for p in all_posts
                if str(p["account_id"]) in member_id_set and str(p.get("target_context")) == camp_ctx
            ]

            fig_net, edge_counts = build_campaign_network_figure(
                campaign=selected_camp,
                accounts_by_id=accounts_by_id,
                campaign_posts=camp_posts,
            )
            st.plotly_chart(fig_net, width="stretch")

            with st.expander("Koordinations-Signale & Kampagnen-Details (JSON)"):
                st.json(
                    {
                        "campaign_id": selected_camp.get("campaign_id"),
                        "patient_zero_account_id": pz_id,
                        "patient_zero_handle": pz_acc.get("handle"),
                        "reconstructed_edges": edge_counts,
                        "coordination_signals": coord_sig,
                    }
                )

    # =======================================================================
    # TAB 6: 🎯 Ziele & Watchlist (Manuelle Auswahl + Persistente Neon-Watchlist)
    # =======================================================================
    with tab6:
        st.subheader("🎯 Manuelle Zielauswahl & Persistente Watchlist")
        st.caption(
            "Wähle YouTube-Kanäle (inkl. Video-Auswahl) oder X-Hashtags für Sofort-Scans aus "
            "und verwalte deine dauerhafte Watchlist direkt in Neon PostgreSQL."
        )

        col_yt, col_x = st.columns(2)

        with col_yt:
            st.markdown("### 📺 YouTube-Kanal & Video-Auswahl")
            yt_target_input = st.text_input(
                "Kanal-Handle, Kanal-URL, Channel-ID oder Video-URL",
                placeholder="z. B. @tagesschau, youtube.com/@RickAstleyYT, UC... oder Video-ID",
                key="yt_target_input",
            )
            yt_c1, yt_c2 = st.columns(2)
            with yt_c1:
                yt_max_videos = int(
                    st.number_input(
                        "Max. Videos prüfen",
                        min_value=1,
                        max_value=15,
                        value=5,
                        step=1,
                        key="yt_max_videos",
                    )
                )
            with yt_c2:
                yt_max_comments = int(
                    st.number_input(
                        "Max. Kommentare / Video",
                        min_value=10,
                        max_value=200,
                        value=100,
                        step=10,
                        key="yt_max_comments",
                    )
                )

            yt_exclude_shorts = st.checkbox(
                "📱 Shorts ausblenden (nur reguläre Videos > 3 Min.)",
                value=True,
                key="yt_exclude_shorts",
            )

            yt_b1, yt_b2 = st.columns(2)
            with yt_b1:
                check_yt_clicked = st.button("🔎 Kanal/Videos prüfen", width="stretch", type="primary")
            with yt_b2:
                save_yt_watchlist = st.button("⭐ Kanal zur Watchlist speichern", width="stretch")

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
                        display_label = (
                            resolved_cache[0].get("channel_title")
                            if resolved_cache and st.session_state.get("yt_resolved_target") == raw_yt
                            else raw_yt
                        )
                        with DatabaseClient() as db:
                            db.add_watchlist_item(
                                platform="youtube",
                                target_value=raw_yt,
                                display_label=display_label or raw_yt,
                                config={
                                    "max_videos": yt_max_videos,
                                    "max_items": yt_max_comments,
                                    "exclude_shorts": yt_exclude_shorts,
                                },
                                is_active=True,
                            )
                        st.cache_data.clear()
                        st.success(f"YouTube-Ziel `{raw_yt}` wurde zur Watchlist hinzugefügt.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Watchlist-Speicherung fehlgeschlagen: {exc}")

            resolved_videos: list[dict[str, Any]] = st.session_state.get("yt_resolved_videos") or []
            if resolved_videos:
                channel_name = resolved_videos[0].get("channel_title") or st.session_state.get("yt_resolved_target")
                st.markdown(f"**Gefundene Videos für `{channel_name}` ({len(resolved_videos)}):**")

                sel_all_col, desel_all_col = st.columns(2)
                with sel_all_col:
                    if st.button("☑️ Alle auswählen", width="stretch", key="yt_select_all"):
                        for v in resolved_videos:
                            st.session_state[f"yt_vid_cb_{v['video_id']}"] = True
                        st.rerun()
                with desel_all_col:
                    if st.button("⬜ Auswahl aufheben", width="stretch", key="yt_deselect_all"):
                        for v in resolved_videos:
                            st.session_state[f"yt_vid_cb_{v['video_id']}"] = False
                        st.rerun()

                selected_vids: list[dict[str, Any]] = []
                for v in resolved_videos:
                    vid = str(v["video_id"])
                    pub_short = _format_dt_short(v.get("published_at"))
                    kind_badge = "📱 Short" if v.get("is_short") else "🎬 Video"
                    dur_txt = v.get("duration_label") or "-"
                    cmt_cnt = v.get("comment_count")
                    cmt_txt = f" · 💬 {cmt_cnt}" if cmt_cnt is not None else ""
                    label = (
                        f"{kind_badge} `{dur_txt}`{cmt_txt} · "
                        f"{v.get('title') or vid} · `{pub_short}` (`{vid}`)"
                    )
                    if st.checkbox(label, value=True, key=f"yt_vid_cb_{vid}"):
                        selected_vids.append(v)

                if st.button(
                    f"🚀 Ausgewählte Videos abrufen & analysieren ({len(selected_vids)})",
                    type="primary",
                    width="stretch",
                    disabled=not selected_vids,
                ):
                    progress = st.progress(0.0, text="Starte YouTube-Scan...")
                    logs: list[str] = []
                    success_cnt = 0
                    for idx, v in enumerate(selected_vids, start=1):
                        vid = str(v["video_id"])
                        progress.progress(
                            (idx - 1) / len(selected_vids),
                            text=f"Analysiere Video {idx}/{len(selected_vids)}: {vid}...",
                        )
                        ok, log_out = run_live_pipeline(
                            platform="youtube",
                            target=vid,
                            max_items=yt_max_comments,
                        )
                        logs.append(f"=== YouTube {vid} ({'OK' if ok else 'FEHLER'}) ===\n{log_out}")
                        if ok:
                            success_cnt += 1
                        progress.progress(idx / len(selected_vids))

                    st.cache_data.clear()
                    if success_cnt == len(selected_vids):
                        st.success(f"{success_cnt}/{len(selected_vids)} Video(s) erfolgreich analysiert & in Neon gespeichert!")
                    else:
                        st.warning(f"{success_cnt}/{len(selected_vids)} Video(s) erfolgreich analysiert.")
                    with st.expander("Ausgabeprotokoll anzeigen"):
                        st.code("\n\n".join(logs), language="text")

        with col_x:
            st.markdown("### 𝕏 X-Hashtag-Auswahl")
            x_tags_input = st.text_input(
                "Ein oder mehrere kommagetrennte Hashtags",
                placeholder="z. B. #KI, #Wahl2026, #Bitcoin",
                key="x_tags_input",
            )
            x_max_tweets = int(
                st.number_input(
                    "Max. Tweets pro Hashtag",
                    min_value=10,
                    max_value=200,
                    value=50,
                    step=10,
                    key="x_max_tweets",
                )
            )

            x_b1, x_b2 = st.columns(2)
            with x_b1:
                run_x_now = st.button("🚀 Sofort analysieren", width="stretch", type="primary")
            with x_b2:
                save_x_watchlist = st.button("⭐ Zur Watchlist hinzufügen", width="stretch")

            if run_x_now:
                tags = _parse_hashtag_list(x_tags_input)
                if not tags:
                    st.warning("Bitte gib mindestens einen gültigen Hashtag ein.")
                else:
                    progress = st.progress(0.0, text="Starte X-Hashtag-Analyse...")
                    logs = []
                    success_cnt = 0
                    for idx, tag in enumerate(tags, start=1):
                        progress.progress(
                            (idx - 1) / len(tags),
                            text=f"Analysiere #{tag} ({idx}/{len(tags)})...",
                        )
                        ok, log_out = run_live_pipeline(
                            platform="x",
                            target=tag,
                            max_items=x_max_tweets,
                        )
                        logs.append(f"=== X #{tag} ({'OK' if ok else 'FEHLER'}) ===\n{log_out}")
                        if ok:
                            success_cnt += 1
                        progress.progress(idx / len(tags))

                    st.cache_data.clear()
                    if success_cnt == len(tags):
                        st.success(f"{success_cnt}/{len(tags)} Hashtag(s) erfolgreich analysiert & in Neon gespeichert!")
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

        st.divider()
        header_col, scan_col = st.columns([3, 2])
        with header_col:
            active_items = [w for w in watchlist_items if w.get("is_active")]
            st.markdown(
                f"### 📋 Gespeicherte Watchlist ({len(watchlist_items)} Einträge, {len(active_items)} aktiv)"
            )
        with scan_col:
            scan_all_clicked = st.button(
                f"▶️ Alle aktiven Watchlist-Ziele jetzt scannen ({len(active_items)})",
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
                max_vids = int(cfg.get("max_videos", 3))
                max_it = int(cfg.get("max_items", 100))
                excl_shorts = bool(cfg.get("exclude_shorts", False))

                progress.progress(
                    (idx - 1) / len(active_items),
                    text=f"Scanne {idx}/{len(active_items)}: [{plat}] {target_val}...",
                )
                ok, log_out = run_live_pipeline(
                    platform=plat,
                    target=target_val,
                    max_items=max_it,
                    max_videos=max_vids,
                    exclude_shorts=excl_shorts,
                )
                scan_logs.append(f"=== [{plat}] {target_val} ({'OK' if ok else 'FEHLER'}) ===\n{log_out}")
                if ok:
                    ok_count += 1
                    with DatabaseClient() as db:
                        db.update_watchlist_last_scanned(item_id)
                progress.progress(idx / len(active_items))

            st.cache_data.clear()
            if ok_count == len(active_items):
                st.success(f"Alle {ok_count} aktiven Watchlist-Ziele erfolgreich gescannt & in Neon aktualisiert!")
            else:
                st.warning(f"{ok_count}/{len(active_items)} Watchlist-Ziele erfolgreich gescannt.")
            with st.expander("Watchlist-Scan-Protokoll anzeigen"):
                st.code("\n\n".join(scan_logs), language="text")

        if not watchlist_items:
            st.info("Die Watchlist in Neon ist noch leer. Füge oben einen YouTube-Kanal oder X-Hashtag hinzu.")
        else:
            h1, h2, h3, h4, h5, h6 = st.columns([1.1, 2.5, 2.0, 2.0, 1.3, 1.1])
            h1.markdown("**Plattform**")
            h2.markdown("**Ziel / Label**")
            h3.markdown("**Konfiguration**")
            h4.markdown("**Letzter Scan**")
            h5.markdown("**Status**")
            h6.markdown("**Aktion**")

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
                cfg_parts.append(f"Max: {cfg.get('max_items', 100)}")

                r1, r2, r3, r4, r5, r6 = st.columns([1.1, 2.5, 2.0, 2.0, 1.3, 1.1])
                r1.write("📺 YouTube" if plat == "youtube" else "𝕏 X")
                label_txt = item.get("display_label") or item.get("target_value")
                r2.markdown(f"**{label_txt}**  \n`{item.get('target_value')}`")
                r3.write(" · ".join(cfg_parts))
                r4.write(_format_dt_short(item.get("last_scanned_at")))

                toggle_label = "🟢 Aktiv" if is_active else "⚪ Inaktiv"
                if r5.button(toggle_label, key=f"wl_toggle_{item_id}", width="stretch"):
                    with DatabaseClient() as db:
                        db.toggle_watchlist_item(item_id)
                    st.cache_data.clear()
                    st.rerun()

                if r6.button("🗑️ Löschen", key=f"wl_del_{item_id}", width="stretch"):
                    with DatabaseClient() as db:
                        db.delete_watchlist_item(item_id)
                    st.cache_data.clear()
                    st.rerun()


if __name__ == "__main__":
    main()
