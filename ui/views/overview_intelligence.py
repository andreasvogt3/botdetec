"""Focused OSINT charts and detail-tab renderers for Workspace 1 (Lagebild)."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.intelligence import (
    build_deterministic_content_insight,
    enrich_insight_with_live_context,
    render_intelligence_markdown,
)
from ui.cache import CORE_CACHE_TTL_SECONDS, register_derived_cache
from ui.theme import (
    PALETTE,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    render_html,
    style_risk_cell,
)
from ui.visuals import (
    build_argument_axes_card_html,
    build_content_insight_card_html,
    build_discussed_triggers_card_html,
    build_topic_context_brief_html,
    topic_rate_accent,
)

_UTC_TICK_VALS: list[int] = list(range(0, 24, 2))
_UTC_TICK_TEXT: list[str] = [f"{h:02d}:00" for h in _UTC_TICK_VALS]


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_briefing_markdown_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    active_pills: tuple[str, ...],
    _briefing: Mapping[str, Any],
    _content_insight: Mapping[str, Any] | None = None,
    insight_sig: str = "",
) -> bytes:
    """Render and cache UTF-8 Markdown briefing bytes for the active filter scope."""
    del snapshot_version, scope_key, insight_sig
    return render_intelligence_markdown(
        _briefing,
        active_pills=active_pills,
        content_insight=_content_insight,
    ).encode("utf-8")


def _add_quiet_window_vrects(fig: go.Figure, q_start: int, q_end: int) -> None:
    """Highlight the 6h UTC quiet window on a numeric [0, 24] x-axis, handling midnight wrap."""
    rect_style = {"fillcolor": "rgba(56, 189, 248, 0.10)", "line_width": 0}
    if q_end == 0:
        fig.add_vrect(
            x0=q_start - 0.5,
            x1=23.5,
            annotation_text="Ruhefenster",
            annotation_position="top left",
            **rect_style,
        )
    elif q_start < q_end:
        fig.add_vrect(
            x0=q_start - 0.5,
            x1=q_end - 0.5,
            annotation_text="Ruhefenster",
            annotation_position="top left",
            **rect_style,
        )
    else:
        fig.add_vrect(x0=q_start - 0.5, x1=23.5, **rect_style)
        fig.add_vrect(
            x0=-0.5,
            x1=q_end - 0.5,
            annotation_text="Ruhefenster",
            annotation_position="top left",
            **rect_style,
        )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_utc_activity_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _tz_profile: Mapping[str, Any],
) -> go.Figure:
    """Build and cache a 24h UTC normalized activity comparison chart (suspicious vs. baseline)."""
    del snapshot_version, scope_key
    hours = list(range(24))
    susp_tot = max(1, int(_tz_profile["suspicious_post_count"]))
    base_tot = max(1, int(_tz_profile["baseline_post_count"]))
    susp_pct = [round(v / susp_tot * 100.0, 2) for v in _tz_profile["suspicious_hourly_utc"]]
    base_pct = [round(v / base_tot * 100.0, 2) for v in _tz_profile["baseline_hourly_utc"]]

    fig = go.Figure()
    if _tz_profile["baseline_post_count"] > 0:
        fig.add_trace(
            go.Scatter(
                x=hours,
                y=base_pct,
                mode="lines",
                name="Baseline (< 40)",
                line={"color": PALETTE["safe"], "width": 2, "dash": "dot"},
                hovertemplate="<b>%{x:02d}:00 UTC</b><br>Baseline: %{y:.1f}%<extra></extra>",
            )
        )
    fig.add_trace(
        go.Scatter(
            x=hours,
            y=susp_pct,
            mode="lines+markers",
            name="Auffällig (>= 40)",
            line={"color": PALETTE["critical"], "width": 2.4},
            fill="tozeroy",
            fillcolor="rgba(239, 68, 68, 0.13)",
            hovertemplate="<b>%{x:02d}:00 UTC</b><br>Auffällig: %{y:.1f}%<extra></extra>",
        )
    )

    if not _tz_profile["is_24_7_pattern"] and _tz_profile["suspicious_post_count"] >= 10:
        q_start, q_end = _tz_profile["quiet_window_utc"]
        _add_quiet_window_vrects(fig, int(q_start), int(q_end))

    apply_plotly_theme(fig, height=275, title="24h-Aktivitätsprofil (UTC)")
    fig.update_layout(
        xaxis={
            "title": "Uhrzeit (UTC)",
            "range": [-0.5, 23.5],
            "tickmode": "array",
            "tickvals": _UTC_TICK_VALS,
            "ticktext": _UTC_TICK_TEXT,
        },
        yaxis_title="Anteil (%)",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 1.0, "xanchor": "right"},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_cohort_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _cohort_rows: Sequence[Mapping[str, Any]],
) -> go.Figure:
    """Build and cache a monthly account creation cohort bar chart (suspicious vs. baseline)."""
    del snapshot_version, scope_key
    months = [str(r["month"]) for r in _cohort_rows]
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Unauffällig (< 40)",
            x=months,
            y=[int(r["baseline"]) for r in _cohort_rows],
            marker_color=PALETTE["safe"],
        )
    )
    fig.add_trace(
        go.Bar(
            name="Auffällig (>= 40)",
            x=months,
            y=[int(r["suspicious"]) for r in _cohort_rows],
            marker_color=PALETTE["critical"],
        )
    )
    apply_plotly_theme(fig, height=270, title="Account-Erstellungskohorten")
    fig.update_layout(
        barmode="stack",
        xaxis_title="Monat",
        yaxis_title="Accounts",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 1.0, "xanchor": "right"},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_motives_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _motives: Sequence[Mapping[str, Any]],
) -> go.Figure:
    """Build and cache the horizontal bar chart of suspected botnet motives."""
    del snapshot_version, scope_key
    active = [m for m in _motives if m["count"] > 0]
    fig = go.Figure(
        data=[
            go.Bar(
                y=[m["label"] for m in active],
                x=[m["count"] for m in active],
                orientation="h",
                marker_color=[m["color"] for m in active],
                text=[f"{m['count']} ({m['share_pct']:.0f}%)" for m in active],
                textposition="auto",
                hovertemplate="<b>%{y}</b><br>Accounts: %{x}<extra></extra>",
            )
        ]
    )
    apply_plotly_theme(fig, height=285, title="Vermutete Motive (auffällige Accounts)")
    fig.update_layout(
        showlegend=False,
        xaxis_title="Accounts",
        yaxis_title="",
        yaxis={"categoryorder": "total ascending"},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_trend_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _daily_rows: Sequence[Mapping[str, Any]],
    height: int = 330,
) -> go.Figure:
    """Build and cache the daily suspicious post share & volume trend chart."""
    del snapshot_version, scope_key
    dates = [str(r["date"]) for r in _daily_rows]
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Auffällige Posts",
            x=dates,
            y=[int(r["suspicious_posts"]) for r in _daily_rows],
            marker_color="rgba(239, 68, 68, 0.42)",
            yaxis="y",
        )
    )
    fig.add_trace(
        go.Scatter(
            name="Risiko-Anteil (%)",
            x=dates,
            y=[float(r["suspicious_share_pct"]) for r in _daily_rows],
            mode="lines+markers",
            line={"color": PALETTE["warning"], "width": 2.3},
            yaxis="y2",
            hovertemplate="<b>%{x}</b><br>Anteil: %{y:.1f}%<extra></extra>",
        )
    )
    apply_plotly_theme(fig, height=height, title="Tagesverlauf: Auffällige Posts & Risiko-Anteil")
    fig.update_layout(
        xaxis_title="",
        yaxis={"title": "Posts"},
        yaxis2={"title": "Anteil (%)", "overlaying": "y", "side": "right", "range": [0, 100], "showgrid": False},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.03, "x": 1.0, "xanchor": "right"},
        margin={"t": 64, "b": 34, "l": 44, "r": 44},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_conflicts_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _conflicts: Sequence[Mapping[str, Any]],
    height: int = 330,
) -> go.Figure:
    """Build and cache a horizontal bar chart of suspicious accounts per geopolitical topic."""
    del snapshot_version, scope_key
    top_rows = list(_conflicts)[:8]
    fig = go.Figure(
        data=[
            go.Bar(
                y=[str(r["topic"]) for r in top_rows],
                x=[int(r["suspicious"]) for r in top_rows],
                orientation="h",
                marker_color=[topic_rate_accent(float(r["bot_rate_pct"])) for r in top_rows],
                text=[f"{r['suspicious']} ({r['bot_rate_pct']:.1f}%)" for r in top_rows],
                textposition="auto",
                hovertemplate="<b>%{y}</b><br>Auffällig: %{x}<extra></extra>",
            )
        ]
    )
    apply_plotly_theme(fig, height=height, title="Belastung nach Konflikt- & Themenfeld")
    fig.update_layout(
        showlegend=False,
        xaxis_title="Auffällige Accounts",
        yaxis_title="",
        yaxis={"categoryorder": "total ascending"},
    )
    return fig


_PLAT_DISPLAY: dict[str, str] = {"youtube": "YouTube", "x": "X", "reddit": "Reddit"}


def _quiet_window_hours(q_start: int, q_end: int) -> list[int]:
    """Expand a 6h UTC quiet window (possibly wrapping midnight) into discrete hour indices."""
    start = int(q_start) % 24
    end = int(q_end) % 24
    if start == end:
        return []
    if start < end:
        return list(range(start, end))
    return [*range(start, 24), *range(end)]


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_utc_polar_radar_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _tz_profile: Mapping[str, Any],
    height: int = 330,
) -> go.Figure:
    """Build a futuristic 24h-UTC circular polar radar clock highlighting the quiet window."""
    del snapshot_version, scope_key
    susp_tot = max(1, int(_tz_profile["suspicious_post_count"]))
    base_tot = max(1, int(_tz_profile["baseline_post_count"]))
    susp_pct = [round(v / susp_tot * 100.0, 2) for v in _tz_profile["suspicious_hourly_utc"]]
    base_pct = [round(v / base_tot * 100.0, 2) for v in _tz_profile["baseline_hourly_utc"]]

    angles = [h * 15.0 for h in range(24)]
    closed_angles = [*angles, 0.0]
    hour_labels = [f"{h:02d}:00 UTC" for h in range(24)] + ["00:00 UTC"]
    peak_val = max([*susp_pct, *base_pct, 8.0])

    fig = go.Figure()
    if not _tz_profile["is_24_7_pattern"] and _tz_profile["suspicious_post_count"] >= 10:
        q_start, q_end = _tz_profile["quiet_window_utc"]
        q_hours = _quiet_window_hours(int(q_start), int(q_end))
        if q_hours:
            fig.add_trace(
                go.Barpolar(
                    r=[peak_val * 1.08] * len(q_hours),
                    theta=[h * 15.0 + 7.5 for h in q_hours],
                    width=[15.0] * len(q_hours),
                    name=f"Ruhefenster ({int(q_start):02d}–{int(q_end):02d} UTC)",
                    marker_color="rgba(56, 189, 248, 0.16)",
                    marker_line_color="rgba(56, 189, 248, 0.32)",
                    marker_line_width=0.6,
                    hoverinfo="skip",
                )
            )

    if _tz_profile["baseline_post_count"] > 0:
        fig.add_trace(
            go.Scatterpolar(
                r=[*base_pct, base_pct[0]],
                theta=closed_angles,
                mode="lines",
                name="Baseline (< 40)",
                line={"color": PALETTE["safe"], "width": 1.8, "dash": "dot"},
                customdata=hour_labels,
                hovertemplate="<b>%{customdata}</b><br>Baseline: %{r:.1f}%<extra></extra>",
            )
        )

    fig.add_trace(
        go.Scatterpolar(
            r=[*susp_pct, susp_pct[0]],
            theta=closed_angles,
            mode="lines+markers",
            name="Auffällig (>= 40)",
            line={"color": PALETTE["critical"], "width": 2.4},
            marker={"size": 4.5, "color": "#FCA5A5"},
            fill="toself",
            fillcolor="rgba(239, 68, 68, 0.22)",
            customdata=hour_labels,
            hovertemplate="<b>%{customdata}</b><br>Auffällig: <b>%{r:.1f}%</b><extra></extra>",
        )
    )

    apply_plotly_theme(fig, height=height, title="24h-UTC Aktivitäts-Radar")
    fig.update_layout(
        polar={
            "bgcolor": "rgba(6, 11, 22, 0.55)",
            "angularaxis": {
                "rotation": 90,
                "direction": "clockwise",
                "tickmode": "array",
                "tickvals": [h * 15 for h in range(0, 24, 2)],
                "ticktext": [f"{h:02d}h" for h in range(0, 24, 2)],
                "tickfont": {"size": 10.5, "color": "#94A3B8", "family": "JetBrains Mono, monospace"},
                "gridcolor": "rgba(148, 163, 184, 0.12)",
                "linecolor": "rgba(56, 189, 248, 0.22)",
            },
            "radialaxis": {
                "visible": True,
                "showticklabels": False,
                "gridcolor": "rgba(148, 163, 184, 0.11)",
                "linecolor": "rgba(148, 163, 184, 0.08)",
                "range": [0, peak_val * 1.12],
            },
        },
        legend={"orientation": "h", "yanchor": "top", "y": -0.16, "x": 0.5, "xanchor": "center"},
        margin={"t": 44, "b": 78, "l": 28, "r": 28},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_narrative_sankey_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _sankey_flows: Mapping[str, Any],
    height: int = 330,
) -> go.Figure | None:
    """Build a luminous Platform -> Narrative/Topic -> Motive Sankey alluvial flow chart."""
    del snapshot_version, scope_key
    nodes = _sankey_flows.get("nodes") or []
    links = _sankey_flows.get("links") or []
    if len(nodes) < 2 or not links:
        return None

    fig = go.Figure(
        data=[
            go.Sankey(
                arrangement="snap",
                node={
                    "pad": 16,
                    "thickness": 16,
                    "line": {"color": "rgba(6, 11, 22, 0.85)", "width": 1},
                    "label": [str(n["label"]) for n in nodes],
                    "color": [str(n["color"]) for n in nodes],
                    "hovertemplate": "<b>%{label}</b><br>Verbindungen: %{value}<extra></extra>",
                },
                link={
                    "source": [int(lk["source"]) for lk in links],
                    "target": [int(lk["target"]) for lk in links],
                    "value": [int(lk["value"]) for lk in links],
                    "color": [str(lk["color"]) for lk in links],
                    "hovertemplate": "%{source.label} → %{target.label}<br><b>%{value}</b> Accounts<extra></extra>",
                },
            )
        ]
    )
    apply_plotly_theme(fig, height=height, title="Narrativ- & Motiv-Fluss (Plattform → Fokus → Motiv)")
    fig.update_layout(
        font={"family": "Inter, sans-serif", "color": "#F1F5F9", "size": 12},
        margin={"t": 46, "b": 14, "l": 10, "r": 10},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def build_conflict_platform_heatmap_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _matrix: Mapping[str, Any],
    height: int = 300,
) -> go.Figure | None:
    """Build a glowing Conflict x Platform Bot-Rate heatmap matrix."""
    del snapshot_version, scope_key
    topics = list(_matrix.get("topics") or ())
    platforms = list(_matrix.get("platforms") or ())
    rates = _matrix.get("rates") or []
    susp_grid = _matrix.get("suspicious") or []
    acc_grid = _matrix.get("accounts") or []
    if not topics or not platforms:
        return None

    x_labels = [_PLAT_DISPLAY.get(p, p.upper()) for p in platforms]
    text_grid: list[list[str]] = []
    hover_grid: list[list[str]] = []
    for r_idx, topic in enumerate(topics):
        t_row: list[str] = []
        h_row: list[str] = []
        for c_idx, plat_lbl in enumerate(x_labels):
            rate_val = rates[r_idx][c_idx]
            s_val = int(susp_grid[r_idx][c_idx])
            a_val = int(acc_grid[r_idx][c_idx])
            if rate_val is None or a_val == 0:
                t_row.append("–")
                h_row.append(f"<b>{topic} · {plat_lbl}</b><br>Keine Daten")
            else:
                t_row.append(f"{float(rate_val):.0f}%")
                h_row.append(
                    f"<b>{topic} · {plat_lbl}</b><br>"
                    f"Bot-Rate: <b>{float(rate_val):.1f}%</b><br>"
                    f"Auffällig: {s_val} / {a_val} Accounts"
                )
        text_grid.append(t_row)
        hover_grid.append(h_row)

    fig = go.Figure(
        data=[
            go.Heatmap(
                z=rates,
                x=x_labels,
                y=topics,
                text=text_grid,
                texttemplate="%{text}",
                textfont={"family": "JetBrains Mono, monospace", "size": 12, "color": "#F8FAFC"},
                customdata=hover_grid,
                hovertemplate="%{customdata}<extra></extra>",
                colorscale=[
                    [0.0, "#0F2933"],
                    [0.25, "#115E59"],
                    [0.50, "#B45309"],
                    [0.78, "#DC2626"],
                    [1.0, "#EF4444"],
                ],
                zmin=0.0,
                zmax=60.0,
                xgap=4,
                ygap=4,
                showscale=False,
            )
        ]
    )
    apply_plotly_theme(fig, height=height, title="Konflikt × Plattform Matrix (Bot-Rate)")
    fig.update_layout(
        xaxis={"side": "top", "showgrid": False, "tickfont": {"size": 11.5, "color": "#CBD5E1"}},
        yaxis={"autorange": "reversed", "showgrid": False, "tickfont": {"size": 11.5, "color": "#E2E8F0"}},
        margin={"t": 54, "b": 10, "l": 10, "r": 10},
    )
    return fig


def render_hero_insights_column(briefing: Mapping[str, Any]) -> None:
    """Render concise key findings and top active PII-free narratives in a compact panel."""
    summary = briefing["summary"]
    narratives = (briefing.get("narratives") or {}).get("active_narratives") or []

    st.markdown("**Kernaussagen**")
    for finding in summary["key_findings"][:4]:
        st.markdown(f"- {finding}")

    if narratives:
        st.markdown("<div style='height:0.35rem;'></div>", unsafe_allow_html=True)
        st.markdown("**Aktive Narrative (PII-frei)**")
        rows_html = "".join(
            f'<div class="bd-narr-row">'
            f'<div class="bd-narr-title" title="{html.escape(str(n["label"]))}">{html.escape(str(n["label"]))}</div>'
            f'<div class="bd-narr-meta">{html.escape(str(n["conflict_topic"]))} · {int(n["accounts"])} Acc</div>'
            f"</div>"
            for n in narratives[:4]
        )
        render_html(rows_html)


def insight_cache_signature(insight: Mapping[str, Any] | None) -> str:
    """Return a compact cache-busting signature for a resolved content insight."""
    if not insight:
        return ""
    return (
        f"{insight.get('mode') or ''}|{insight.get('generated_at') or ''}|"
        f"{insight.get('headline') or ''}|{len(insight.get('framing_profile') or ())}"
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=12, show_spinner=False)
def _compute_live_content_insight_cached(
    snapshot_version: int,
    filter_scope_key: tuple[Any, ...],
    scope_type: str,
    scope_key: str,
    scope_label: str,
    campaigns_count: int,
    _posts: Sequence[Mapping[str, Any]],
    _accounts_by_id: Mapping[str, Mapping[str, Any]],
    _narratives: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute and cache Layer 1 deterministic content insight on-the-fly when post texts exist."""
    del snapshot_version, filter_scope_key
    return build_deterministic_content_insight(
        scope_type=scope_type,
        scope_key=scope_key,
        scope_label=scope_label,
        posts=_posts,
        accounts_by_id=_accounts_by_id,
        campaigns_count=campaigns_count,
        narratives=_narratives,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=16, show_spinner=False)
def _enrich_stored_insight_cached(
    snapshot_version: int,
    filter_scope_key: tuple[Any, ...],
    scope_type: str,
    scope_key: str,
    scope_label: str,
    stored_signature: str,
    posts_count: int,
    _stored: Mapping[str, Any],
    _posts: Sequence[Mapping[str, Any]],
    _accounts_by_id: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Cache live enrichment of stored DB content insights across Streamlit reruns."""
    del snapshot_version, filter_scope_key, stored_signature, posts_count
    return enrich_insight_with_live_context(
        _stored,
        scope_type=scope_type,
        scope_key=scope_key,
        scope_label=scope_label,
        posts=_posts,
        accounts_by_id=_accounts_by_id,
    )


def resolve_scoped_content_insight(
    *,
    stored_insights: Mapping[tuple[str, str], Mapping[str, Any]],
    snapshot_version: int,
    scope_type: str,
    scope_key: str,
    scope_label: str,
    posts: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    campaigns_count: int = 0,
    narratives: Sequence[Mapping[str, Any]] = (),
    filter_scope_key: tuple[Any, ...] = (),
    use_stored: bool = True,
) -> dict[str, Any] | None:
    """Resolve stored hybrid DB insight (enriched with live context) or compute live Layer 1 insight."""
    stored = stored_insights.get((scope_type, scope_key)) if use_stored else None
    if stored and str(stored.get("summary") or "").strip():
        stored_sig = f"{stored.get('generated_at') or ''}|{len(str(stored.get('summary') or ''))}"
        return _enrich_stored_insight_cached(
            snapshot_version,
            filter_scope_key,
            scope_type,
            scope_key,
            scope_label,
            stored_sig,
            len(posts),
            stored,
            posts,
            accounts_by_id,
        )
    if not posts and scope_type != "topic":
        return None
    return _compute_live_content_insight_cached(
        snapshot_version,
        filter_scope_key,
        scope_type,
        scope_key,
        scope_label,
        campaigns_count,
        posts,
        accounts_by_id,
        narratives,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=12, show_spinner=False)
def build_framing_comparison_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _framing_profile: Sequence[Mapping[str, Any]],
    height: int = 245,
    insight_sig: str = "",
) -> go.Figure | None:
    """Build a compact horizontal grouped bar chart comparing suspicious vs. baseline framing."""
    del snapshot_version, scope_key, insight_sig
    active = [
        r
        for r in _framing_profile
        if float(r.get("suspicious_pct") or 0.0) > 0.0 or float(r.get("baseline_pct") or 0.0) > 0.0
    ]
    if not active:
        return None
    ordered = sorted(active, key=lambda r: (float(r.get("suspicious_pct") or 0.0), float(r.get("delta_pp") or 0.0)))
    labels = [str(r["label"]) for r in ordered]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Baseline (< 40)",
            y=labels,
            x=[float(r.get("baseline_pct") or 0.0) for r in ordered],
            orientation="h",
            marker_color="rgba(148, 163, 184, 0.38)",
            hovertemplate="<b>%{y}</b><br>Baseline: %{x:.1f} %<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Auffällig (≥ 40)",
            y=labels,
            x=[float(r.get("suspicious_pct") or 0.0) for r in ordered],
            orientation="h",
            marker_color=PALETTE["critical"],
            customdata=[float(r.get("delta_pp") or 0.0) for r in ordered],
            hovertemplate="<b>%{y}</b><br>Auffällig: <b>%{x:.1f} %</b> (Delta: %{customdata:+.1f} Pp.)<extra></extra>",
        )
    )
    apply_plotly_theme(fig, height=height, title="Framing & Tonalität (Auffällig vs. Baseline)")
    fig.update_layout(
        barmode="group",
        bargap=0.26,
        xaxis={"title": "Anteil Posts (%)", "range": [0, 105]},
        yaxis_title="",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.03, "x": 1.0, "xanchor": "right"},
        margin={"t": 58, "b": 30, "l": 10, "r": 14},
    )
    return fig


def render_content_insight_panel(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    insight: Mapping[str, Any] | None,
) -> None:
    """Render the substantive Content, Argumentation, Triggers & Framing evaluation inside a Dossier."""
    if not insight:
        return

    framing = insight.get("framing_profile") or []
    fig_framing = build_framing_comparison_figure_cached(
        snapshot_version,
        scope_key,
        framing,
        height=255,
        insight_sig=insight_cache_signature(insight),
    )
    brief_html = build_topic_context_brief_html(insight.get("topic_brief"))
    axes_html = build_argument_axes_card_html(insight.get("argument_profile") or ())
    triggers_html = build_discussed_triggers_card_html(insight.get("discussed_contexts") or ())

    # Row 1: Editorial Content Briefing + Framing Comparison (or Topic Context Brief when texts are omitted)
    brief_shown_in_row1 = False
    if fig_framing is not None:
        text_col, chart_col = st.columns([1.25, 1.0])
        with text_col:
            render_html(build_content_insight_card_html(insight))
        with chart_col:
            st.plotly_chart(fig_framing, width="stretch", config=PLOTLY_CONFIG)
    elif brief_html:
        brief_shown_in_row1 = True
        text_col, ctx_col = st.columns([1.22, 1.0])
        with text_col:
            render_html(build_content_insight_card_html(insight))
        with ctx_col:
            render_html(brief_html)
    else:
        render_html(build_content_insight_card_html(insight))

    # Row 2: Concrete Argumentation Axes + Most-Discussed Triggers (+ Topic Brief if not yet shown)
    right_blocks = [b for b in (triggers_html, "" if brief_shown_in_row1 else brief_html) if b]
    if axes_html and right_blocks:
        left_sub, right_sub = st.columns([1.12, 1.0])
        with left_sub:
            render_html(axes_html)
        with right_sub:
            for block in right_blocks:
                render_html(block)
    elif axes_html:
        render_html(axes_html)
    elif right_blocks:
        for block in right_blocks:
            render_html(block)


def render_conflict_dossier_body(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    briefing: Mapping[str, Any],
) -> None:
    """Render the signature Conflict Theater Deep-Dive: Sankey flow + 24h UTC Polar Radar."""
    narr = briefing.get("narratives") or {}
    tz = (briefing.get("origin") or {}).get("timezone_profile") or {}
    goals = briefing.get("goals") or {}

    flow_col, radar_col = st.columns([1.32, 1.0])
    with flow_col:
        fig_sankey = build_narrative_sankey_figure_cached(
            snapshot_version, scope_key, narr.get("sankey_flows") or {}, height=335
        )
        if fig_sankey is not None:
            st.plotly_chart(fig_sankey, width="stretch", config=PLOTLY_CONFIG)
        elif goals.get("dominant_motive"):
            fig_mot = build_motives_figure_cached(snapshot_version, scope_key, goals["motives"])
            st.plotly_chart(fig_mot, width="stretch", config=PLOTLY_CONFIG)
        else:
            st.caption("Keine auffälligen Narrativ-Flüsse im ausgewählten Themenfeld vorhanden.")

    with radar_col:
        if int(tz.get("suspicious_post_count") or 0) > 0:
            fig_radar = build_utc_polar_radar_figure_cached(snapshot_version, scope_key, tz, height=335)
            st.plotly_chart(fig_radar, width="stretch", config=PLOTLY_CONFIG)
            q_start, q_end = tz["quiet_window_utc"]
            st.caption(
                f"Korridor: **{tz['plausible_corridor']}** · Ruhefenster: {int(q_start):02d}:00–{int(q_end):02d}:00 UTC."
            )
        else:
            st.caption("Zu wenige datierte Posts auffälliger Accounts für das 24h-UTC-Radar.")


def render_origin_detail_panel(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    briefing: Mapping[str, Any],
) -> None:
    """Render country lift table, language signals, and 24h UTC polar radar inside Tab 1."""
    origin = briefing["origin"]
    tz = origin["timezone_profile"]
    lang = origin["language_signals"]

    for disc in tz["geo_time_discrepancies"]:
        st.warning(disc)

    lift_col, tz_col = st.columns([1.0, 1.15])
    with lift_col:
        st.markdown("**Länder-Hotspots & Überrepräsentation (Lift)**")
        hotspots = origin["country_hotspots"]
        if hotspots:
            lift_df = pd.DataFrame(
                [
                    {
                        "Land": f"{h['country']} ({h['iso2']})",
                        "Acc": h["accounts"],
                        "Verd.": h["suspicious"],
                        "Bot %": h["bot_rate_pct"],
                        "Lift": h["lift"],
                    }
                    for h in hotspots[:10]
                ]
            )
            styled = lift_df.style.map(style_risk_cell, subset=["Bot %"]).format(
                {"Bot %": "{:.1f}%", "Lift": "{:.2f}×"}
            )
            st.dataframe(styled, width="stretch", height=255, hide_index=True)
        else:
            st.caption("Keine öffentlichen Länderangaben im aktuellen Filter (z. B. reine Reddit-Daten).")

        if lang["suspicious_top_langs"]:
            top_l = ", ".join(f"`{code}` ({pct:.0f}%)" for code, _, pct in lang["suspicious_top_langs"][:4])
            st.caption(f"Sprachen (auffällig): {top_l}")

    with tz_col:
        if tz["suspicious_post_count"] > 0:
            fig_tz = build_utc_polar_radar_figure_cached(snapshot_version, scope_key, tz, height=300)
            st.plotly_chart(fig_tz, width="stretch", config=PLOTLY_CONFIG)
            q_start, q_end = tz["quiet_window_utc"]
            st.caption(
                f"Korridor: **{tz['plausible_corridor']}** · Ruhefenster: {q_start:02d}:00–{q_end:02d}:00 UTC."
            )
        else:
            st.caption("Zu wenige datierte Posts auffälliger Accounts für ein 24h-UTC-Profil.")


def render_goals_detail_panel(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    briefing: Mapping[str, Any],
) -> None:
    """Render Sankey narrative flow, motives chart, top targeted contexts, hashtags, and defanged domains."""
    goals = briefing["goals"]
    if not goals["dominant_motive"]:
        st.caption(goals["goals_summary"])
        return

    sankey_flows = (briefing.get("narratives") or {}).get("sankey_flows") or {}
    fig_sankey = build_narrative_sankey_figure_cached(snapshot_version, scope_key, sankey_flows, height=285)
    if fig_sankey is not None:
        st.plotly_chart(fig_sankey, width="stretch", config=PLOTLY_CONFIG)

    motive_col, target_col = st.columns([1.0, 1.15])
    with motive_col:
        fig_motives = build_motives_figure_cached(snapshot_version, scope_key, goals["motives"])
        st.plotly_chart(fig_motives, width="stretch", config=PLOTLY_CONFIG)

    with target_col:
        if goals["top_targets"]:
            tgt_df = pd.DataFrame(
                [
                    {
                        "Angegriffenes Ziel": t["label"][:38],
                        "Plattf.": t["platform"].upper(),
                        "Verd.": t["suspicious"],
                        "Bot %": t["bot_rate_pct"],
                        "Kamp.": t["campaigns"],
                    }
                    for t in goals["top_targets"]
                ]
            )
            styled = tgt_df.style.map(style_risk_cell, subset=["Bot %"]).format({"Bot %": "{:.1f}%"})
            st.markdown("**Meistbetroffene Ziele**")
            st.dataframe(styled, width="stretch", height=225, hide_index=True)

        if goals["top_hashtags"]:
            tags_txt = " · ".join(f"`{tag}` ({cnt})" for tag, cnt in goals["top_hashtags"][:6])
            st.caption(f"**Top-Hashtags:** {tags_txt}")
        if goals["top_domains"]:
            dom_txt = " · ".join(
                f"`{d['domain']}` ({d['count']}{' ⚠' if d['is_suspicious_tld'] else ''})"
                for d in goals["top_domains"][:6]
            )
            st.caption(f"**Domains (defanged):** {dom_txt}")


def render_cohorts_and_campaigns_geo_panel(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    briefing: Mapping[str, Any],
) -> None:
    """Render creation cohorts chart and campaign geographic mix inside Tab 3."""
    origin = briefing["origin"]
    cohorts = origin["creation_cohorts"]
    camp_geo = origin["campaign_geo_profiles"]

    coh_col, camp_col = st.columns([1.15, 1.0])
    with coh_col:
        if cohorts["rows"]:
            fig_coh = build_cohort_figure_cached(snapshot_version, scope_key, cohorts["rows"])
            st.plotly_chart(fig_coh, width="stretch", config=PLOTLY_CONFIG)
            if cohorts["has_creation_burst"]:
                st.warning(
                    f"Erstellungs-Häufung: **{cohorts['peak_count']}** auffällige Accounts im Monat `{cohorts['peak_month']}`."
                )
        else:
            st.caption("Keine Account-Erstellungsdaten im aktuellen Filter.")

    with camp_col:
        st.markdown("**Kampagnen-Herkunftsmix**")
        st.caption(
            f"Konzentriert (1 Land): **{camp_geo['single_country_campaigns']}** · "
            f"International: **{camp_geo['multi_country_campaigns']}** · "
            f"Ohne Land: **{camp_geo['unknown_geo_campaigns']}**"
        )
        if camp_geo["details"]:
            camp_df = pd.DataFrame(
                [
                    {
                        "Kampagne": c["label"][:32],
                        "Acc": c["account_count"],
                        "Geo-Muster": c["geo_pattern"],
                        "Top-Länder": c["top_countries"],
                    }
                    for c in camp_geo["details"]
                ]
            )
            st.dataframe(camp_df, width="stretch", height=205, hide_index=True)
        else:
            st.caption("Keine koordinierten Kampagnen im aktuellen Filter.")
