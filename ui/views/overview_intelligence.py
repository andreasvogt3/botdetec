"""Focused OSINT charts and detail-tab renderers for Workspace 1 (Lagebild)."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.intelligence import render_intelligence_markdown
from ui.cache import CORE_CACHE_TTL_SECONDS, register_derived_cache
from ui.theme import (
    PALETTE,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    render_html,
    style_risk_cell,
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
) -> bytes:
    """Render and cache UTF-8 Markdown briefing bytes for the active filter scope."""
    del snapshot_version, scope_key
    return render_intelligence_markdown(_briefing, active_pills=active_pills).encode("utf-8")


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
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 1.0, "xanchor": "right"},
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
                marker_color=[
                    PALETTE["critical"]
                    if float(r["bot_rate_pct"]) >= 30.0
                    else (PALETTE["warning"] if float(r["bot_rate_pct"]) >= 12.0 else PALETTE["cyan"])
                    for r in top_rows
                ],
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


def render_hero_insights_column(briefing: Mapping[str, Any]) -> None:
    """Render concise key findings and top-3 active PII-free narratives in the right Hero column."""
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


def render_origin_detail_panel(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    briefing: Mapping[str, Any],
) -> None:
    """Render country lift table, language signals, and 24h UTC timezone chart inside Tab 1."""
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
            fig_tz = build_utc_activity_figure_cached(snapshot_version, scope_key, tz)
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
    """Render motives chart, top targeted contexts, hashtags, and defanged domains inside Tab 2."""
    goals = briefing["goals"]
    if not goals["dominant_motive"]:
        st.caption(goals["goals_summary"])
        return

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
