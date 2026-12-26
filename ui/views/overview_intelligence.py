"""Automatic OSINT intelligence UI sections and cached charts for Workspace 1 (Lagebild)."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.constants import METHODOLOGY_DISCLAIMER
from core.intelligence import render_intelligence_markdown
from ui.cache import CORE_CACHE_TTL_SECONDS, register_derived_cache
from ui.sidebar import ScopedData
from ui.theme import (
    PALETTE,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    render_html,
    render_section_header,
    style_risk_cell,
)

_UTC_TICK_VALS: list[int] = list(range(0, 24, 2))
_UTC_TICK_TEXT: list[str] = [f"{h:02d}:00" for h in _UTC_TICK_VALS]


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def _build_briefing_markdown_cached(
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
def _build_utc_activity_figure_cached(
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
            line={"color": PALETTE["critical"], "width": 2.5},
            fill="tozeroy",
            fillcolor="rgba(239, 68, 68, 0.14)",
            hovertemplate="<b>%{x:02d}:00 UTC</b><br>Auffällig: %{y:.1f}%<extra></extra>",
        )
    )

    if not _tz_profile["is_24_7_pattern"] and _tz_profile["suspicious_post_count"] >= 10:
        q_start, q_end = _tz_profile["quiet_window_utc"]
        _add_quiet_window_vrects(fig, int(q_start), int(q_end))

    apply_plotly_theme(fig, height=290, title="24h-Aktivitätsprofil nach UTC-Stunde (Anteil in %)")
    fig.update_layout(
        xaxis={
            "title": "Uhrzeit (UTC)",
            "range": [-0.5, 23.5],
            "tickmode": "array",
            "tickvals": _UTC_TICK_VALS,
            "ticktext": _UTC_TICK_TEXT,
        },
        yaxis_title="Anteil Posts (%)",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 1.0, "xanchor": "right"},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def _build_cohort_figure_cached(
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
    apply_plotly_theme(fig, height=280, title="Account-Erstellungskohorten (nach Monat)")
    fig.update_layout(
        barmode="stack",
        xaxis_title="Erstellungsmonat",
        yaxis_title="Accounts",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 1.0, "xanchor": "right"},
    )
    return fig


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def _build_motives_figure_cached(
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
    apply_plotly_theme(fig, height=300, title="Vermutete Ziele & Motive (auffällige Accounts)")
    fig.update_layout(
        showlegend=False,
        xaxis_title="Auffällige Accounts",
        yaxis_title="",
        yaxis={"categoryorder": "total ascending"},
    )
    return fig


def render_executive_briefing_section(
    snapshot_version: int,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
) -> None:
    """Render the automatic Executive Intelligence Briefing card with Markdown export."""
    summary = briefing["summary"]
    geo_cov = briefing["origin"]["geo_coverage"]
    sev_cls = f"bd-sev-{summary['risk_severity']}"

    render_section_header(
        "Automatische Lage-Analyse (Executive Briefing)",
        subtitle="Datengetriebene Rückschlüsse zu Risikolage, Herkunft der Netzwerke und vermuteten Zielen für den aktiven Filter.",
        badge=f"Risiko: {summary['risk_level']} · Konfidenz: {summary['confidence_level']}",
    )
    with st.container(border=True):
        render_html(
            f"""
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.55rem;">
                <div style="display:flex; align-items:center; flex-wrap:wrap; gap:0.5rem;">
                    <span class="bd-sev {sev_cls}">LAGE: {html.escape(str(summary['risk_level']))}</span>
                    <span class="bd-context-pill">Geo-Abdeckung: {geo_cov['coverage_pct']:.1f} % ({geo_cov['countries_count']} Länder)</span>
                    <span class="bd-context-pill">Kampagnen-Vernetzung: {summary['campaign_coverage_pct']:.0f} %</span>
                    <span class="bd-context-pill">{html.escape(str(summary['infrastructure']['dominant_pattern']))}</span>
                </div>
            </div>
            """
        )
        for finding in summary["key_findings"]:
            st.markdown(f"- {finding}")

        disc_col, dl_col = st.columns([4.2, 1.4])
        with disc_col:
            st.caption(METHODOLOGY_DISCLAIMER)
        with dl_col:
            md_bytes = _build_briefing_markdown_cached(
                snapshot_version,
                scoped.scope_key,
                tuple(scoped.active_pills),
                briefing,
            )
            st.download_button(
                label="Briefing als Markdown (.md)",
                data=md_bytes,
                file_name=f"botdetec_lagebriefing_{scoped.timestamp_tag}.md",
                mime="text/markdown",
                width="stretch",
                key="ov_download_briefing_md",
            )


def _render_lift_tab(hotspots: Sequence[Mapping[str, Any]], lang: Mapping[str, Any]) -> None:
    if hotspots:
        lift_df = pd.DataFrame(
            [
                {
                    "Land": f"{h['country']} ({h['iso2']})",
                    "Accounts": h["accounts"],
                    "Verdächtig": h["suspicious"],
                    "Hochverd.": h["high_risk"],
                    "Bot-Anteil (%)": h["bot_rate_pct"],
                    "Lift vs. Ø": h["lift"],
                    "Einstufung": "Überrepräsentiert" if h["is_overrepresented"] else "Im Rahmen",
                }
                for h in hotspots[:12]
            ]
        )
        styled = lift_df.style.map(style_risk_cell, subset=["Bot-Anteil (%)"]).format(
            {"Bot-Anteil (%)": "{:.1f}%", "Lift vs. Ø": "{:.2f}×"}
        )
        st.dataframe(styled, width="stretch", height=265, hide_index=True)
    else:
        st.caption("Keine öffentlichen Länderangaben im aktuellen Filter (z. B. reine Reddit-Daten).")

    lang_parts: list[str] = []
    if lang["suspicious_top_langs"]:
        top_l = ", ".join(f"`{code}` ({pct:.0f}%)" for code, _, pct in lang["suspicious_top_langs"][:4])
        lang_parts.append(f"Sprachen auffälliger Posts: {top_l}")
    if lang["dominant_baseline_lang"] and float(lang["foreign_language_share_pct"]) > 0:
        lang_parts.append(
            f"Abweichung von Diskussionssprache `{lang['dominant_baseline_lang']}`: "
            f"**{lang['foreign_language_share_pct']:.1f} %**"
        )
    if int(lang["unicode_obfuscation_accounts"]) > 0:
        lang_parts.append(
            f"Unicode-Obfuskation / Homoglyphen: **{lang['unicode_obfuscation_accounts']} Accounts**"
        )
    if lang_parts:
        st.caption(" · ".join(lang_parts))


def _render_timezone_tab(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    tz: Mapping[str, Any],
) -> None:
    if tz["suspicious_post_count"] == 0:
        st.caption("Keine datierten Posts von auffälligen Accounts für ein 24h-UTC-Profil vorhanden.")
        return
    fig_tz = _build_utc_activity_figure_cached(snapshot_version, scope_key, tz)
    st.plotly_chart(fig_tz, width="stretch", config=PLOTLY_CONFIG)
    q_start, q_end = tz["quiet_window_utc"]
    peaks = ", ".join(f"{h:02d}:00 UTC" for h in tz["peak_hours_utc"])
    st.caption(
        f"Plausibler Korridor: **{tz['plausible_corridor']}** · "
        f"Aktivitäts-Peaks: {peaks or '-'} · "
        f"Ruhefenster: {q_start:02d}:00–{q_end:02d}:00 UTC ({tz['quiet_share_pct']:.1f} % der Posts) · "
        f"Basis: {tz['suspicious_post_count']} auffällige / {tz['baseline_post_count']} unauffällige Posts."
    )


def _render_cohorts_tab(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    cohorts: Mapping[str, Any],
    camp_geo: Mapping[str, Any],
) -> None:
    coh_col, camp_col = st.columns([1.15, 1.0])
    with coh_col:
        if cohorts["rows"]:
            fig_coh = _build_cohort_figure_cached(snapshot_version, scope_key, cohorts["rows"])
            st.plotly_chart(fig_coh, width="stretch", config=PLOTLY_CONFIG)
            if cohorts["has_creation_burst"]:
                st.warning(
                    f"Erstellungs-Häufung erkannt: **{cohorts['peak_count']}** auffällige Accounts "
                    f"wurden im Monat `{cohorts['peak_month']}` angelegt (Hinweis auf Batch-Registrierung)."
                )
        else:
            st.caption("Keine Account-Erstellungsdaten (`account_created_at`) im aktuellen Filter vorhanden.")
    with camp_col:
        render_html(
            f"""
            <div class="bd-panel" style="padding:0.75rem 1rem; margin-bottom:0.65rem;">
                <div class="bd-kpi-label">Kampagnen-Herkunftsmix</div>
                <div class="bd-mini-grid" style="margin-top:0.45rem;">
                    <div class="bd-mini-cell">
                        <div class="bd-mini-k">Konzentriert (1 Land)</div>
                        <div class="bd-mini-v">{camp_geo['single_country_campaigns']}</div>
                    </div>
                    <div class="bd-mini-cell">
                        <div class="bd-mini-k">International verteilt</div>
                        <div class="bd-mini-v">{camp_geo['multi_country_campaigns']}</div>
                    </div>
                </div>
                <div style="font-size:0.76rem; color:#94A3B8; margin-top:0.45rem;">
                    Ohne Länderangabe: <b>{camp_geo['unknown_geo_campaigns']}</b> Kampagne(n)
                </div>
            </div>
            """
        )
        if camp_geo["details"]:
            camp_df = pd.DataFrame(
                [
                    {
                        "Kampagne": c["label"][:34],
                        "Acc": c["account_count"],
                        "Geo-Muster": c["geo_pattern"],
                        "Top-Länder": c["top_countries"],
                    }
                    for c in camp_geo["details"]
                ]
            )
            st.dataframe(camp_df, width="stretch", height=185, hide_index=True)
        else:
            st.caption("Keine koordinierten Kampagnen im aktuellen Filter.")


def render_origin_deep_dive_section(
    snapshot_version: int,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
) -> None:
    """Render the multi-indicator origin deep dive (country lift, UTC timezone, cohorts)."""
    origin = briefing["origin"]
    tz = origin["timezone_profile"]

    render_section_header(
        "Herkunfts-Vertiefung — Wo kommen die Netzwerke her?",
        subtitle="Kombiniert Länder-Überrepräsentation (Lift), 24h-UTC-Schlafphasen, Sprachmuster sowie Erstellungskohorten & Kampagnen-Geo-Mix.",
        badge=f"Herkunfts-Konfidenz: {origin['origin_confidence']}",
    )
    st.info(origin["origin_summary"])
    for disc in tz["geo_time_discrepancies"]:
        st.warning(disc)

    tab_lift, tab_tz, tab_cohorts = st.tabs(
        [
            "Länder-Hotspots & Lift",
            "Zeitzonen- & 24h-UTC-Profil",
            "Kohorten & Kampagnen-Herkunft",
        ]
    )
    with tab_lift:
        _render_lift_tab(origin["country_hotspots"], origin["language_signals"])
    with tab_tz:
        _render_timezone_tab(snapshot_version, scoped.scope_key, tz)
    with tab_cohorts:
        _render_cohorts_tab(
            snapshot_version, scoped.scope_key, origin["creation_cohorts"], origin["campaign_geo_profiles"]
        )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def _build_trend_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _daily_rows: Sequence[Mapping[str, Any]],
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
            marker_color="rgba(239, 68, 68, 0.45)",
            yaxis="y",
        )
    )
    fig.add_trace(
        go.Scatter(
            name="Auffälligkeits-Anteil (%)",
            x=dates,
            y=[float(r["suspicious_share_pct"]) for r in _daily_rows],
            mode="lines+markers",
            line={"color": PALETTE["warning"], "width": 2.4},
            yaxis="y2",
            hovertemplate="<b>%{x}</b><br>Anteil: %{y:.1f}%<extra></extra>",
        )
    )
    apply_plotly_theme(fig, height=280, title="Tagesverlauf: Auffällige Posts & Risiko-Anteil (%)")
    fig.update_layout(
        xaxis_title="Datum (UTC)",
        yaxis={"title": "Auffällige Posts"},
        yaxis2={
            "title": "Anteil (%)",
            "overlaying": "y",
            "side": "right",
            "range": [0, 100],
            "showgrid": False,
        },
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 1.0, "xanchor": "right"},
    )
    return fig


def render_goals_and_motives_section(
    snapshot_version: int,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
) -> None:
    """Render suspected botnet goals/motives, conflict topics, active narratives, and daily trends."""
    goals = briefing["goals"]
    narratives = briefing.get("narratives") or {}
    trends = briefing.get("trends") or {}
    dom = goals["dominant_motive"]
    badge = f"Hauptmotiv: {dom['label']}" if dom else "Keine auffälligen Ziele"

    render_section_header(
        "Ziele, Narrative & Verlauf — Was verfolgen die Botnetzwerke?",
        subtitle="Motiv-Zuordnung, Themen-/Konfliktfelder, PII-freie aktive Narrative und zeitliche Entwicklung im aktiven Filter.",
        badge=badge,
    )
    if not dom:
        st.caption(goals["goals_summary"])
        return

    st.info(goals["goals_summary"])
    tab_motives, tab_narratives, tab_trends = st.tabs(
        [
            "Motive & betroffene Ziele",
            "Konfliktfelder & aktive Narrative",
            "Tagesverlauf & Trend",
        ]
    )

    with tab_motives:
        motive_col, target_col = st.columns([1.05, 1.15])
        with motive_col:
            fig_motives = _build_motives_figure_cached(snapshot_version, scoped.scope_key, goals["motives"])
            st.plotly_chart(fig_motives, width="stretch", config=PLOTLY_CONFIG)
        with target_col:
            _render_targets_and_artifacts(goals)

    with tab_narratives:
        _render_conflicts_and_narratives_tab(narratives)

    with tab_trends:
        _render_trends_tab(snapshot_version, scoped.scope_key, trends)


def _render_conflicts_and_narratives_tab(narratives: Mapping[str, Any]) -> None:
    conf_col, narr_col = st.columns([1.0, 1.15])
    conflicts = narratives.get("conflict_breakdown") or []
    active_narrs = narratives.get("active_narratives") or []

    with conf_col:
        st.markdown("**Belastung nach Themen-/Konfliktfeld**")
        if conflicts:
            cdf = pd.DataFrame(
                [
                    {
                        "Themenfeld": c["topic"],
                        "Accounts": c["accounts"],
                        "Verd.": c["suspicious"],
                        "Posts": c["posts"],
                        "Bot %": c["bot_rate_pct"],
                    }
                    for c in conflicts[:8]
                ]
            )
            styled = cdf.style.map(style_risk_cell, subset=["Bot %"]).format({"Bot %": "{:.1f}%"})
            st.dataframe(styled, width="stretch", height=235, hide_index=True)
        else:
            st.caption("Keine Themenzuordnung im aktuellen Filter verfügbar.")

    with narr_col:
        st.markdown("**Aktive Narrative & Schlüsselbegriffe (PII-frei)**")
        if active_narrs:
            ndf = pd.DataFrame(
                [
                    {
                        "Schlüsselbegriffe / Narrativ": n["label"][:46],
                        "Thema": n["conflict_topic"],
                        "Plattf.": n["platform"].upper(),
                        "Acc": n["accounts"],
                        "Posts": n["posts"],
                        "Quelle": n["source"],
                    }
                    for n in active_narrs[:8]
                ]
            )
            st.dataframe(ndf, width="stretch", height=235, hide_index=True)
        else:
            st.caption("Noch keine aktiven Kampagnen- oder Narrativ-Cluster mit Schlüsselbegriffen im aktuellen Filter.")


def _render_trends_tab(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    trends: Mapping[str, Any],
) -> None:
    rows = trends.get("daily_rows") or []
    if not rows:
        st.caption("Keine datierten Posts im aktuellen Filter für einen Tagesverlauf vorhanden.")
        return
    fig_trend = _build_trend_figure_cached(snapshot_version, scope_key, rows)
    st.plotly_chart(fig_trend, width="stretch", config=PLOTLY_CONFIG)
    delta = float(trends.get("delta_pp") or 0.0)
    st.caption(
        f"Trend ({trends.get('days_covered', 0)} Tage): **{trends.get('direction', '-')}** "
        f"({delta:+.1f} Pp. vs. Vorperiode) · "
        f"Peak-Tag: `{trends.get('peak_day') or '-'}` ({trends.get('peak_suspicious_posts', 0)} auffällige Posts)."
    )


def _render_targets_and_artifacts(goals: Mapping[str, Any]) -> None:
    if goals["top_targets"]:
        tgt_df = pd.DataFrame(
            [
                {
                    "Angegriffenes Ziel": t["label"][:40],
                    "Plattf.": t["platform"].upper(),
                    "Verd.": t["suspicious"],
                    "Acc": t["accounts"],
                    "Bot %": t["bot_rate_pct"],
                    "Kamp.": t["campaigns"],
                }
                for t in goals["top_targets"]
            ]
        )
        styled_tgt = tgt_df.style.map(style_risk_cell, subset=["Bot %"]).format({"Bot %": "{:.1f}%"})
        st.markdown("**Meistbetroffene Ziele (Kanäle, Videos, Hashtags, Subreddits)**")
        st.dataframe(styled_tgt, width="stretch", height=215, hide_index=True)

    if goals["top_hashtags"]:
        tags_txt = " · ".join(f"`{tag}` ({cnt})" for tag, cnt in goals["top_hashtags"][:6])
        st.caption(f"**Häufigste Hashtags (auffällig):** {tags_txt}")
    if goals["top_domains"]:
        dom_txt = " · ".join(
            f"`{d['domain']}` ({d['count']}{' ⚠' if d['is_suspicious_tld'] else ''})"
            for d in goals["top_domains"][:6]
        )
        st.caption(f"**Verlinkte Domains (defanged):** {dom_txt}")
