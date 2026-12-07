"""Side-by-side comparison engine for channels, videos, hashtags, and platforms."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pandas as pd
import plotly.graph_objects as go

from core.constants import BOT_TYPE_BENIGN, RISK_CRITICAL_THRESHOLD, RISK_WARNING_THRESHOLD
from core.text import strip_trailing_video_id as _strip_trailing_video_id

from .geo import extract_account_country
from .theme import BOT_TYPE_COLORS, PALETTE, apply_plotly_theme, risk_color

COMPARISON_SERIES_COLORS: list[str] = [
    "#38BDF8",
    "#A78BFA",
    "#14B8A6",
    "#F59E0B",
    "#3B82F6",
    "#EC4899",
    "#94A3B8",
    "#FB923C",
]

MODE_CONTAINERS = "Kanäle, Subreddits & Hashtags"
MODE_ITEMS = "Videos & Reddit-Posts"
MODE_PLATFORMS = "Plattformen"

_LEGACY_MODE_MAP: dict[str, str] = {
    "YouTube-Kanäle": MODE_CONTAINERS,
    "Videos & Hashtags": MODE_ITEMS,
}
_PLATFORM_LONG_NAMES: dict[str, str] = {"youtube": "YouTube", "x": "X (Twitter)", "reddit": "Reddit"}
_PLATFORM_SHORT_NAMES: dict[str, str] = {"youtube": "YouTube", "x": "X", "reddit": "Reddit"}


def _make_short_label(label: str, max_len: int = 22) -> str:
    """Shorten a cleaned target label cleanly to <= max_len chars for chart axes."""
    clean = _strip_trailing_video_id(label)
    if len(clean) <= max_len:
        return clean
    return f"{clean[: max_len - 1].rstrip()}…"


def _extract_reddit_subreddit(post: Mapping[str, Any]) -> str:
    """Return canonical subreddit name (without leading 'r/') for a Reddit post/comment."""
    meta = post.get("raw_metadata") or {}
    sub = str(meta.get("subreddit") or "").strip()
    if sub:
        return sub.lstrip("/").removeprefix("r/").strip("/")
    ctx = str(post.get("target_context") or "")
    if ctx.startswith("subreddit:"):
        return ctx.split(":", 1)[1].strip().lstrip("/").removeprefix("r/").strip("/")
    return "unbekannt"


def _extract_reddit_post_entity(post: Mapping[str, Any]) -> tuple[str, str]:
    """Return ``(entity_id, display_label)`` for an individual Reddit post/thread."""
    meta = post.get("raw_metadata") or {}
    ctx = str(post.get("target_context") or "")
    pid = str(meta.get("post_id") or "").strip()
    if not pid and ctx.startswith("reddit_post:"):
        pid = ctx.split(":", 1)[1].strip()
    if not pid:
        pid = ctx or "unknown"
    title = str(meta.get("post_title") or "").strip()
    sub = _extract_reddit_subreddit(post)
    if title:
        short_t = title if len(title) <= 52 else f"{title[:49].rstrip()}…"
        label = f"RD · {short_t}"
    else:
        label = f"RD · r/{sub} ({pid})" if sub != "unbekannt" else f"RD · Thread {pid}"
    return f"reddit_post:{pid}", label


def _classify_post_entity(
    post: Mapping[str, Any],
    mode: str,
    context_labels: Mapping[str, str],
    extract_yt_channel_label: Callable[[Mapping[str, Any]], str | None],
) -> tuple[str, str, str, str] | None:
    """Map one post to ``(entity_id, label, full_label, platform_display)`` for the given mode."""
    ctx = str(post.get("target_context") or "")
    plat = str(post.get("platform") or "")
    if not ctx:
        return None

    if mode == MODE_CONTAINERS:
        if plat == "youtube":
            ch_label = extract_yt_channel_label(post) or "Unbekannter YouTube-Kanal"
            lbl = f"YT · {ch_label}" if not ch_label.startswith("YT ·") else ch_label
            return f"channel:{ch_label}", lbl, lbl, "YouTube"
        if plat == "reddit":
            sub = _extract_reddit_subreddit(post)
            lbl = f"RD · r/{sub}"
            return f"subreddit:{sub.lower()}", lbl, lbl, "Reddit"
        if plat == "x":
            raw_lbl = context_labels.get(ctx, f"X · #{ctx.removeprefix('hashtag:')}")
            return ctx, raw_lbl, raw_lbl, "X"
        return None

    if mode == MODE_ITEMS:
        if plat == "youtube":
            raw_lbl = context_labels.get(ctx, ctx)
            return ctx, _strip_trailing_video_id(raw_lbl), raw_lbl, "YouTube"
        if plat == "reddit":
            ent_id, lbl = _extract_reddit_post_entity(post)
            return ent_id, lbl, lbl, "Reddit"
        # X hashtags belong to 'Kanäle, Subreddits & Hashtags'
        return None

    if mode == MODE_PLATFORMS:
        lbl = _PLATFORM_LONG_NAMES.get(plat, plat.title())
        return f"platform:{plat}", lbl, lbl, _PLATFORM_SHORT_NAMES.get(plat, plat.title())

    return None


def _attach_campaigns_to_entities(
    campaigns: Sequence[Mapping[str, Any]],
    mode: str,
    posts_by_ent: Mapping[str, Sequence[Mapping[str, Any]]],
    ctx_to_entities: Mapping[str, set[str]],
) -> dict[str, list[Mapping[str, Any]]]:
    """Associate campaigns with comparison entity IDs according to the active grouping mode."""
    camps_by_ent: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for camp in campaigns:
        ctx = str(camp.get("target_context") or "")
        plat = str(camp.get("platform") or "")
        if mode == MODE_PLATFORMS:
            ent_id = f"platform:{plat}"
            if ent_id in posts_by_ent:
                camps_by_ent[ent_id].append(camp)
        else:
            for ent_id in ctx_to_entities.get(ctx, ()):
                camps_by_ent[ent_id].append(camp)
    return camps_by_ent


def build_comparison_entities(
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaigns: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
    extract_yt_channel_label: Callable[[Mapping[str, Any]], str | None],
    entity_mode: str = MODE_CONTAINERS,
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Group posts, unique accounts, and campaigns into comparable cross-platform entities.

    Supported ``entity_mode`` values:
    - ``"Kanäle, Subreddits & Hashtags"``: YouTube channels vs. Reddit subreddits vs. X hashtags
    - ``"Videos & Reddit-Posts"``: individual YouTube videos vs. individual Reddit posts/threads
    - ``"Plattformen"``: ``YouTube`` vs. ``X (Twitter)`` vs. ``Reddit``
    """
    mode = _LEGACY_MODE_MAP.get(entity_mode, entity_mode)
    posts_by_ent: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    ent_labels: dict[str, str] = {}
    ent_full_labels: dict[str, str] = {}
    ent_platform: dict[str, str] = {}
    ctx_to_entities: dict[str, set[str]] = defaultdict(set)

    for post in posts:
        classified = _classify_post_entity(post, mode, context_labels, extract_yt_channel_label)
        if classified is None:
            continue
        ent_id, label, full_label, plat_name = classified
        ent_labels[ent_id] = label
        ent_full_labels[ent_id] = full_label
        ent_platform[ent_id] = plat_name
        ctx_to_entities[str(post.get("target_context") or "")].add(ent_id)
        posts_by_ent[ent_id].append(post)

    camps_by_ent = _attach_campaigns_to_entities(campaigns, mode, posts_by_ent, ctx_to_entities)

    entity_data: dict[str, dict[str, Any]] = {}
    used_shorts: Counter[str] = Counter()

    # Order entities by post count descending, then label ascending
    ordered_ids = sorted(
        posts_by_ent.keys(),
        key=lambda eid: (-len(posts_by_ent[eid]), ent_labels[eid].lower()),
    )

    for eid in ordered_ids:
        ent_posts = posts_by_ent[eid]
        seen_aids: set[str] = set()
        ent_accounts: list[Mapping[str, Any]] = []
        for p in ent_posts:
            aid = str(p.get("account_id") or "")
            if aid and aid not in seen_aids and aid in accounts_by_id:
                seen_aids.add(aid)
                ent_accounts.append(accounts_by_id[aid])

        base_short = _make_short_label(ent_labels[eid], max_len=22)
        used_shorts[base_short] += 1
        short_label = (
            base_short
            if used_shorts[base_short] == 1
            else f"{base_short} ({used_shorts[base_short]})"
        )

        entity_data[eid] = {
            "entity_id": eid,
            "label": ent_labels[eid],
            "full_label": ent_full_labels[eid],
            "short_label": short_label,
            "platform": ent_platform[eid],
            "posts": ent_posts,
            "accounts": ent_accounts,
            "campaigns": camps_by_ent.get(eid, []),
        }

    return ordered_ids, entity_data


def build_comparison_summary_df(
    selected_ids: Sequence[str],
    entity_data: Mapping[str, Mapping[str, Any]],
    *,
    suspicious_threshold: float = RISK_WARNING_THRESHOLD,
    high_risk_threshold: float = RISK_CRITICAL_THRESHOLD,
) -> pd.DataFrame:
    """Build a side-by-side KPI comparison DataFrame ordered by highest risk first."""
    rows: list[dict[str, Any]] = []

    for eid in selected_ids:
        ent = entity_data.get(eid)
        if not ent:
            continue
        accs = list(ent["accounts"])
        posts = list(ent["posts"])
        camps = list(ent["campaigns"])
        scores = sorted(float(a.get("bot_score") or 0.0) for a in accs)
        n_acc = len(accs)
        susp_cnt = sum(1 for s in scores if s >= suspicious_threshold)
        high_cnt = sum(1 for s in scores if s >= high_risk_threshold)
        bot_rate = (susp_cnt / n_acc * 100.0) if n_acc else 0.0
        avg_score = (sum(scores) / n_acc) if n_acc else 0.0
        median_score = (
            scores[n_acc // 2]
            if n_acc % 2 == 1
            else ((scores[n_acc // 2 - 1] + scores[n_acc // 2]) / 2.0 if n_acc else 0.0)
        )
        max_score = max(scores) if scores else 0.0

        susp_types = Counter(
            str(a.get("bot_type") or BOT_TYPE_BENIGN)
            for a in accs
            if float(a.get("bot_score") or 0.0) >= suspicious_threshold
        )
        top_bot_type = susp_types.most_common(1)[0][0] if susp_types else BOT_TYPE_BENIGN

        country_counts = Counter(
            de_name
            for a in accs
            for iso2, _, de_name in [extract_account_country(a)]
            if iso2
        )
        if country_counts:
            top_c, top_n = country_counts.most_common(1)[0]
            top_country = f"{top_c} ({top_n})"
        elif ent["platform"] == "Reddit":
            top_country = "k. A. (Reddit)"
        else:
            top_country = "Unbekannt"

        rows.append(
            {
                "entity_id": eid,
                "_short_label": ent["short_label"],
                "Ziel": ent["label"],
                "Plattform": ent["platform"],
                "Accounts": n_acc,
                "Posts": len(posts),
                "Verdächtig": susp_cnt,
                "Hochverdächtig": high_cnt,
                "Bot-Rate (%)": round(bot_rate, 1),
                "Ø Bot-Score": round(avg_score, 1),
                "Median Score": round(median_score, 1),
                "Max Score": round(max_score, 1),
                "Kampagnen": len(camps),
                "Top Bot-Typ": top_bot_type,
                "Top Herkunftsland": top_country,
            }
        )

    columns = [
        "entity_id",
        "_short_label",
        "Ziel",
        "Plattform",
        "Accounts",
        "Posts",
        "Verdächtig",
        "Hochverdächtig",
        "Bot-Rate (%)",
        "Ø Bot-Score",
        "Median Score",
        "Max Score",
        "Kampagnen",
        "Top Bot-Typ",
        "Top Herkunftsland",
    ]
    df = pd.DataFrame(rows, columns=columns)
    if not df.empty:
        df = df.sort_values(
            by=["Bot-Rate (%)", "Ø Bot-Score", "Posts", "Ziel"],
            ascending=[False, False, False, True],
        ).reset_index(drop=True)
    return df


def build_comparison_score_rate_figure(summary_df: pd.DataFrame, *, height: int = 360) -> go.Figure:
    """Horizontal grouped bar chart comparing Ø Bot-Score and Bot-Rate (%) without rotated labels."""
    fig = go.Figure()
    if not summary_df.empty:
        labels = summary_df["_short_label"].tolist()
        full_labels = summary_df["Ziel"].tolist()
        fig.add_trace(
            go.Bar(
                name="Bot-Rate (%)",
                y=labels,
                x=summary_df["Bot-Rate (%)"].tolist(),
                orientation="h",
                text=[f"{v:.1f}%" for v in summary_df["Bot-Rate (%)"]],
                textposition="outside",
                marker_color=PALETTE["critical"],
                marker_line_width=0,
                customdata=full_labels,
                hovertemplate="<b>%{customdata}</b><br>Bot-Rate: <b>%{x:.1f}%</b><extra></extra>",
            )
        )
        fig.add_trace(
            go.Bar(
                name="Ø Bot-Score",
                y=labels,
                x=summary_df["Ø Bot-Score"].tolist(),
                orientation="h",
                text=[f"{v:.1f}" for v in summary_df["Ø Bot-Score"]],
                textposition="outside",
                marker_color=PALETTE["primary"],
                marker_line_width=0,
                customdata=full_labels,
                hovertemplate="<b>%{customdata}</b><br>Ø Bot-Score: <b>%{x:.1f}</b><extra></extra>",
            )
        )

    dyn_height = max(height, 44 * len(summary_df) + 110) if not summary_df.empty else height
    apply_plotly_theme(fig, height=dyn_height, title="Ø Bot-Score & Bot-Rate (%) im Vergleich")
    fig.update_layout(
        barmode="group",
        xaxis_title="Score / Anteil (%)",
        yaxis_title="",
        xaxis={"range": [0, 114]},
        yaxis={"autorange": "reversed"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1.0},
    )
    return fig


def build_comparison_bot_type_mix_figure(
    ordered_ids: Sequence[str],
    entity_data: Mapping[str, Mapping[str, Any]],
    *,
    height: int = 360,
) -> go.Figure:
    """100% stacked horizontal bar chart with highest-risk targets consistently at the top."""
    ordered_types = list(BOT_TYPE_COLORS.keys())
    short_labels: list[str] = []
    full_labels: list[str] = []
    pct_by_type: dict[str, list[float]] = {bt: [] for bt in ordered_types}
    cnt_by_type: dict[str, list[int]] = {bt: [] for bt in ordered_types}

    for eid in ordered_ids:
        ent = entity_data.get(eid)
        if not ent:
            continue
        accs = ent["accounts"]
        n = len(accs) or 1
        counts = Counter(str(a.get("bot_type") or "Unauffällig") for a in accs)
        short_labels.append(ent["short_label"])
        full_labels.append(ent["label"])
        for bt in ordered_types:
            c = counts.get(bt, 0)
            cnt_by_type[bt].append(c)
            pct_by_type[bt].append(round(c / n * 100.0, 1))

    fig = go.Figure()
    for bt in ordered_types:
        if sum(cnt_by_type[bt]) == 0:
            continue
        fig.add_trace(
            go.Bar(
                name=bt,
                y=short_labels,
                x=pct_by_type[bt],
                orientation="h",
                marker_color=BOT_TYPE_COLORS[bt],
                customdata=list(zip(full_labels, cnt_by_type[bt], strict=True)),
                hovertemplate="<b>%{customdata[0]}</b><br>" + bt + ": %{x:.1f}% (%{customdata[1]} Acc)<extra></extra>",
            )
        )

    dyn_height = max(height, 44 * len(short_labels) + 110) if short_labels else height
    apply_plotly_theme(fig, height=dyn_height, title="Zusammensetzung nach Bot-Typ (%)")
    fig.update_layout(
        barmode="stack",
        xaxis_title="Anteil an Accounts (%)",
        yaxis_title="",
        xaxis={"range": [0, 100]},
        yaxis={"autorange": "reversed"},
        legend={"orientation": "h", "yanchor": "top", "y": -0.18, "xanchor": "left", "x": 0.0},
        margin={"t": 44, "b": 72, "l": 12, "r": 12},
    )
    return fig


def _sorted_percentile(sorted_vals: Sequence[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0–100) on a non-empty sorted float sequence."""
    n = len(sorted_vals)
    if n == 1:
        return float(sorted_vals[0])
    pos = (n - 1) * (pct / 100.0)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return float(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]))


def build_comparison_distribution_figure(
    ordered_ids: Sequence[str],
    entity_data: Mapping[str, Mapping[str, Any]],
    *,
    height: int = 360,
) -> go.Figure:
    """Horizontal Box Plot using precomputed quartiles (avoids huge raw-array Plotly payloads)."""
    fig = go.Figure()
    plotted = 0
    for eid in ordered_ids:
        ent = entity_data.get(eid)
        if not ent:
            continue
        scores = sorted(float(a.get("bot_score") or 0.0) for a in ent["accounts"])
        if not scores:
            continue
        avg_s = sum(scores) / len(scores)
        q1 = _sorted_percentile(scores, 25.0)
        med = _sorted_percentile(scores, 50.0)
        q3 = _sorted_percentile(scores, 75.0)
        iqr = q3 - q1
        lo_bound = q1 - 1.5 * iqr
        hi_bound = q3 + 1.5 * iqr
        lower_fence = next((s for s in scores if s >= lo_bound), scores[0])
        upper_fence = next((s for s in reversed(scores) if s <= hi_bound), scores[-1])
        box_color = risk_color(avg_s)
        plotted += 1
        fig.add_trace(
            go.Box(
                y=[ent["short_label"]],
                q1=[round(q1, 1)],
                median=[round(med, 1)],
                q3=[round(q3, 1)],
                lowerfence=[round(lower_fence, 1)],
                upperfence=[round(upper_fence, 1)],
                mean=[round(avg_s, 1)],
                name=ent["short_label"],
                orientation="h",
                marker_color=box_color,
                line={"width": 1.6, "color": box_color},
            )
        )

    fig.add_vline(
        x=70,
        line_dash="dash",
        line_color=PALETTE["critical"],
        annotation_text="Kritisch (70)",
        annotation_position="top right",
    )
    fig.add_vline(
        x=40,
        line_dash="dot",
        line_color=PALETTE["warning"],
        annotation_text="40",
        annotation_position="top right",
    )
    dyn_height = max(height, 42 * plotted + 110) if plotted else height
    apply_plotly_theme(fig, height=dyn_height, title="Bot-Score-Verteilung pro Ziel (nach Ø-Risiko gefärbt)")
    fig.update_layout(
        showlegend=False,
        xaxis_title="Bot-Score",
        yaxis_title="",
        xaxis={"range": [-3, 105]},
        yaxis={"autorange": "reversed"},
    )
    return fig


def build_comparison_country_figure(
    ordered_ids: Sequence[str],
    entity_data: Mapping[str, Mapping[str, Any]],
    *,
    top_n: int = 8,
    height: int = 360,
) -> tuple[go.Figure, bool]:
    """Heatmap (Ziele × Top-Länder) comparing geographic origins cleanly even with 10+ targets."""
    total_country_counts: Counter[str] = Counter()
    per_ent_counts: dict[str, Counter[str]] = {}

    for eid in ordered_ids:
        ent = entity_data.get(eid)
        if not ent:
            continue
        c_cnt: Counter[str] = Counter()
        for acc in ent["accounts"]:
            iso2, _, de_name = extract_account_country(acc)
            if iso2:
                c_cnt[de_name] += 1
                total_country_counts[de_name] += 1
        per_ent_counts[eid] = c_cnt

    if not total_country_counts:
        fig = go.Figure()
        apply_plotly_theme(fig, height=height, title="Herkunftsländer-Heatmap (Ziele × Top-Länder)")
        return fig, False

    top_countries = [name for name, _ in total_country_counts.most_common(top_n)]
    y_labels: list[str] = []
    z_matrix: list[list[int]] = []
    text_matrix: list[list[str]] = []
    hover_matrix: list[list[str]] = []

    for eid in ordered_ids:
        ent = entity_data.get(eid)
        if not ent:
            continue
        c_cnt = per_ent_counts.get(eid, Counter())
        y_labels.append(ent["short_label"])
        row_vals = [int(c_cnt.get(country, 0)) for country in top_countries]
        z_matrix.append(row_vals)
        text_matrix.append([str(v) if v > 0 else "" for v in row_vals])
        hover_matrix.append(
            [
                f"<b>{ent['label']}</b><br>Land: <b>{country}</b><br>Accounts: <b>{v}</b>"
                for country, v in zip(top_countries, row_vals, strict=True)
            ]
        )

    max_cell = max((max(row) for row in z_matrix if row), default=1)
    cb_dtick = 1 if max_cell <= 10 else max(1, round(max_cell / 5))

    fig = go.Figure(
        data=[
            go.Heatmap(
                z=z_matrix,
                x=top_countries,
                y=y_labels,
                text=text_matrix,
                texttemplate="%{text}",
                textfont={"size": 11, "color": "#F8FAFC"},
                customdata=hover_matrix,
                hovertemplate="%{customdata}<extra></extra>",
                colorscale=[
                    [0.0, "#0F172A"],
                    [0.25, "#134E4A"],
                    [0.60, "#14B8A6"],
                    [0.85, "#38BDF8"],
                    [1.0, "#3B82F6"],
                ],
                zmin=0,
                zmax=max(1, max_cell),
                xgap=2,
                ygap=2,
                colorbar={
                    "title": {"text": "Accounts", "font": {"size": 11, "color": "#CBD5E1"}},
                    "tickfont": {"size": 10, "color": "#94A3B8"},
                    "tickformat": "d",
                    "dtick": cb_dtick,
                    "thickness": 11,
                    "outlinewidth": 0,
                },
            )
        ]
    )

    dyn_height = max(height, 38 * len(y_labels) + 120) if y_labels else height
    apply_plotly_theme(fig, height=dyn_height, title=f"Herkunftsländer-Heatmap (Top {len(top_countries)} Länder)")
    fig.update_layout(
        xaxis_title="",
        yaxis_title="",
        xaxis_tickangle=-25,
        yaxis={"autorange": "reversed"},
    )
    return fig, True


def build_comparison_activity_figure(
    ordered_ids: Sequence[str],
    entity_data: Mapping[str, Mapping[str, Any]],
    parse_dt_fn: Callable[[Any], Any],
    *,
    height: int = 340,
) -> go.Figure:
    """Compare normalized 24h UTC posting activity (%) across selected targets."""
    hours = [f"{h:02d}" for h in range(24)]
    fig = go.Figure()

    for idx, eid in enumerate(ordered_ids):
        ent = entity_data.get(eid)
        if not ent:
            continue
        hour_counts = Counter(
            dt.hour for p in ent["posts"] if (dt := parse_dt_fn(p.get("published_at"))) is not None
        )
        total = sum(hour_counts.values()) or 1
        y_pct = [round(hour_counts.get(h, 0) / total * 100.0, 1) for h in range(24)]
        color = COMPARISON_SERIES_COLORS[idx % len(COMPARISON_SERIES_COLORS)]
        fig.add_trace(
            go.Scatter(
                x=hours,
                y=y_pct,
                mode="lines+markers",
                name=ent["short_label"],
                line={"width": 2.2, "color": color},
                marker={"size": 5},
                hovertemplate="<b>" + ent["label"] + "</b><br>%{x}:00 UTC: %{y:.1f}% der Posts<extra></extra>",
            )
        )

    apply_plotly_theme(fig, height=height, title="24h-Aktivitätsprofil im Vergleich (% der Posts, UTC)")
    fig.update_layout(
        xaxis_title="Stunde (UTC)",
        yaxis_title="Anteil Posts (%)",
        xaxis={"type": "category", "categoryorder": "array", "categoryarray": hours, "dtick": 2},
        legend={"orientation": "h", "yanchor": "top", "y": -0.24, "xanchor": "left", "x": 0.0},
        margin={"t": 44, "b": 82, "l": 12, "r": 12},
    )
    return fig
