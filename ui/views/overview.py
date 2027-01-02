"""Workspace 1: Focused 2-tier Executive Lagebild (Above-the-Fold Hero + 4 flat detail tabs)."""

from __future__ import annotations

import heapq
import html
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core.constants import (
    BOT_TYPE_BENIGN,
    METHODOLOGY_DISCLAIMER,
    RISK_CRITICAL_THRESHOLD,
    RISK_WARNING_THRESHOLD,
)
from core.text_signals import is_geopolitical_conflict
from ui.access import format_public_handle, is_privacy_mode
from ui.cache import (
    CORE_CACHE_TTL_SECONDS,
    get_country_stats_cached,
    get_export_csv_cached,
    get_intelligence_briefing_cached,
    get_world_map_figure_cached,
    register_derived_cache,
)
from ui.dashboard_data import (
    FILTER_ALL_CONTEXTS,
    FILTER_ALL_PLATFORMS,
    FILTER_ALL_TOPICS,
    FILTER_ALL_YT_CHANNELS,
    VIEW_INVESTIGATION,
    VIEW_NETWORKS,
    VIEW_OVERVIEW,
    VIEW_SYSTEM,
    build_accounts_dataframe,
    format_campaign_label,
    sort_accounts_dataframe,
)
from ui.geo import WORLD_MAP_REGION_PRESETS, extract_selected_country_iso2
from ui.globe_stage import build_globe_stage_payload, render_globe_command_component
from ui.sidebar import (
    DashboardData,
    FilterState,
    ScopedData,
    open_account_dossier,
    select_conflict_topic,
)
from ui.theme import (
    BOT_TYPE_COLORS,
    PALETTE,
    PLATFORM_COLORS,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    get_logo_data_uri,
    render_empty_state,
    render_footer_disclaimer,
    render_html,
    render_kpi_cards,
    render_platform_tag,
    render_section_header,
    render_severity_pill,
    risk_color,
    segmented_selector,
)
from ui.views.overview_intelligence import (
    build_briefing_markdown_cached,
    build_conflict_platform_heatmap_cached,
    build_conflicts_figure_cached,
    build_trend_figure_cached,
    insight_cache_signature,
    render_cohorts_and_campaigns_geo_panel,
    render_conflict_dossier_body,
    render_content_insight_panel,
    render_goals_detail_panel,
    render_hero_insights_column,
    render_origin_detail_panel,
    resolve_scoped_content_insight,
)
from ui.visuals import (
    build_conflict_card_html,
    build_narrative_pulse_cards_html,
    build_orientation_strip_html,
    build_theater_hero_banner_html,
)

_GEO_SCOPE_MAP: dict[str, str] = {
    preset_name: str(cfg.get("scope") or "world")
    for preset_name, cfg in WORLD_MAP_REGION_PRESETS.items()
}

_GEO_FOCUS_OPTIONS: list[str] = [
    "Alle Accounts (>= 0)",
    "Auffällig & Bots (>= 40)",
    "Hochverdächtig (>= 70)",
]

_HIST_BIN_COUNT = 20
_HIST_BIN_WIDTH = 100.0 / _HIST_BIN_COUNT
_HIST_BIN_CENTERS: list[float] = [(idx + 0.5) * _HIST_BIN_WIDTH for idx in range(_HIST_BIN_COUNT)]
_HIST_BIN_LABELS: list[str] = [
    f"{int(idx * _HIST_BIN_WIDTH)}–{int((idx + 1) * _HIST_BIN_WIDTH)}" for idx in range(_HIST_BIN_COUNT)
]


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=12, show_spinner=False)
def _build_risk_charts_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    hide_zero_score: bool,
    use_log_axis: bool,
    _accounts: Sequence[Mapping[str, Any]],
) -> tuple[go.Figure | None, go.Figure | None]:
    """Build and cache bot-type bar chart and pre-binned 20-bin platform score histogram."""
    del snapshot_version, scope_key
    type_counter: Counter[str] = Counter()
    hist_by_plat: dict[str, list[int]] = defaultdict(lambda: [0] * _HIST_BIN_COUNT)
    total_matched = 0

    for acc in _accounts:
        score = float(acc.get("bot_score") or 0.0)
        if hide_zero_score and score <= 0.0:
            continue
        total_matched += 1
        type_counter[str(acc.get("bot_type") or BOT_TYPE_BENIGN)] += 1
        plat = str(acc.get("platform") or "unknown")
        bin_idx = min(_HIST_BIN_COUNT - 1, max(0, int(score / _HIST_BIN_WIDTH)))
        hist_by_plat[plat][bin_idx] += 1

    if total_matched == 0:
        return None, None

    type_counts = pd.DataFrame(type_counter.most_common(), columns=["Bot-Typ", "Anzahl"])
    fig_types = px.bar(
        type_counts,
        y="Bot-Typ",
        x="Anzahl",
        color="Bot-Typ",
        orientation="h",
        color_discrete_map=BOT_TYPE_COLORS,
        text="Anzahl",
    )
    apply_plotly_theme(fig_types, height=290, title="Verteilung der Bot-Typen")
    fig_types.update_layout(
        showlegend=False,
        xaxis_title="Accounts (log)" if use_log_axis else "Accounts",
        xaxis_type="log" if use_log_axis else "linear",
        yaxis_title="",
        yaxis={"categoryorder": "total ascending"},
    )

    fig_hist = go.Figure()
    ordered_plats = [p for p in PLATFORM_COLORS if p in hist_by_plat] + [
        p for p in sorted(hist_by_plat) if p not in PLATFORM_COLORS
    ]
    for plat in ordered_plats:
        fig_hist.add_trace(
            go.Bar(
                name=plat,
                x=_HIST_BIN_CENTERS,
                y=hist_by_plat[plat],
                width=_HIST_BIN_WIDTH * 0.92,
                marker_color=PLATFORM_COLORS.get(plat, PALETTE["primary"]),
                customdata=_HIST_BIN_LABELS,
                hovertemplate=f"<b>{plat}</b><br>Score %{{customdata}}: <b>%{{y}}</b> Accounts<extra></extra>",
            )
        )
    fig_hist.add_vline(x=70, line_dash="dash", line_color=PALETTE["critical"], annotation_text="70")
    fig_hist.add_vline(x=40, line_dash="dot", line_color=PALETTE["warning"], annotation_text="40")
    apply_plotly_theme(fig_hist, height=290, title="Score-Verteilung nach Plattform")
    fig_hist.update_layout(
        barmode="stack",
        bargap=0.05,
        xaxis={"title": "Bot-Score", "range": [0, 100]},
        yaxis_title="Accounts (log)" if use_log_axis else "Accounts",
        yaxis_type="log" if use_log_axis else "linear",
        legend_title="",
    )
    return fig_types, fig_hist


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def _build_top5_suspects_df_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    privacy_mode: bool,
    _accounts: Sequence[Mapping[str, Any]],
    _posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]],
    _context_labels: Mapping[str, str],
) -> pd.DataFrame:
    """Build only the Top-5 suspects DataFrame instead of flattening all accounts."""
    del snapshot_version, scope_key
    if not _accounts:
        return build_accounts_dataframe([], {}, _context_labels, privacy_mode=privacy_mode)
    top_candidates = heapq.nlargest(50, _accounts, key=lambda a: float(a.get("bot_score") or 0.0))
    cand_df = build_accounts_dataframe(
        top_candidates,
        posts_by_account=_posts_by_account,
        context_labels=_context_labels,
        privacy_mode=privacy_mode,
    )
    return sort_accounts_dataframe(cand_df, "Bot-Score (absteigend)").head(5)


def _render_compact_top_bar(
    data: DashboardData,
    filters: FilterState,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
    *,
    content_insight: Mapping[str, Any] | None = None,
) -> None:
    """Render the obsidian-glass Theater Command header bar with live threat pulse and briefing export."""
    summary = briefing["summary"]
    sev = str(summary["risk_severity"])
    sev_cls = f"bd-sev-{sev}"
    dot_col = PALETTE["critical"] if sev == "crit" else (PALETTE["warning"] if sev == "warn" else PALETTE["safe"])
    pills_html = "".join(
        f'<span class="bd-context-pill">{html.escape(p)}</span>' for p in scoped.active_pills if p
    )
    logo_uri = get_logo_data_uri()
    logo_html = f'<img src="{logo_uri}" class="bd-header-logo" alt="Bot Detector" />' if logo_uri else ""
    if filters.selected_conflict_topic == FILTER_ALL_TOPICS:
        heading = "Konflikt-Lagebild"
    elif is_geopolitical_conflict(filters.selected_conflict_topic):
        heading = f"Konflikt-Dossier · {filters.selected_conflict_topic}"
    else:
        heading = f"Themen-Dossier · {filters.selected_conflict_topic}"

    head_col, btn_col = st.columns([4.8, 1.2])
    with head_col:
        render_html(
            f"""
            <div class="bd-header" style="margin-bottom:0.65rem;">
                <div class="bd-header-lead" style="flex-wrap:wrap;">
                    {logo_html}
                    <div style="display:flex; align-items:center; flex-wrap:wrap; gap:0.6rem;">
                        <span class="bd-header-title">{html.escape(heading)}</span>
                        <span class="bd-sev {sev_cls}">
                            <span class="bd-pulse-dot" style="--dot:{dot_col};"></span>
                            LAGE: {html.escape(str(summary['risk_level']))}
                        </span>
                        <span class="bd-context-pill">Konfidenz: {html.escape(str(summary['confidence_level']))}</span>
                    </div>
                </div>
                <div class="bd-pill-row">{pills_html}</div>
            </div>
            """
        )
    with btn_col:
        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
        md_bytes = build_briefing_markdown_cached(
            data.snapshot_version,
            scoped.scope_key,
            tuple(scoped.active_pills),
            briefing,
            content_insight,
            insight_sig=insight_cache_signature(content_insight),
        )
        st.download_button(
            label="Briefing (.md)",
            data=md_bytes,
            file_name=f"botdetec_lagebriefing_{scoped.timestamp_tag}.md",
            mime="text/markdown",
            width="stretch",
            key="ov_download_briefing_md",
        )


def _render_topic_command_strip(data: DashboardData, filters: FilterState) -> None:
    """Render a prominent top conflict-topic filter strip synchronized with the sidebar."""
    if not data.available_conflict_topics:
        return
    options = [FILTER_ALL_TOPICS, *data.available_conflict_topics]
    active_topic = filters.selected_conflict_topic if filters.selected_conflict_topic in options else FILTER_ALL_TOPICS

    if st.session_state.get("_ov_last_synced_topic") != active_topic:
        st.session_state["ov_topic_strip"] = active_topic
        st.session_state["_ov_last_synced_topic"] = active_topic

    chosen = segmented_selector(
        "Konflikt- & Themenfokus",
        options=options,
        default=active_topic,
        key="ov_topic_strip",
    )
    if chosen != active_topic:
        select_conflict_topic(chosen)


_VALID_GLOBE_VIEWS: frozenset[str] = frozenset({VIEW_OVERVIEW, VIEW_NETWORKS, VIEW_INVESTIGATION, VIEW_SYSTEM})


def _handle_globe_component_event(
    event: Mapping[str, Any] | None,
    available_topics: Sequence[str],
) -> None:
    """Process one-shot click events returned from the bidirectional 3D Globe component."""
    if not isinstance(event, Mapping):
        return
    seq = event.get("seq")
    if seq is None or seq == st.session_state.get("_globe_last_event_seq"):
        return
    st.session_state["_globe_last_event_seq"] = seq
    action = str(event.get("action") or "")
    value = str(event.get("value") or "")
    if action == "topic" and (value == FILTER_ALL_TOPICS or value in available_topics):
        select_conflict_topic(value)
    elif action == "view" and value in _VALID_GLOBE_VIEWS:
        st.session_state["active_view"] = value
        st.rerun()


def _render_3d_globe_command_hero(
    data: DashboardData,
    filters: FilterState,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
) -> str:
    """Render the orientation strip, 3D/2D view switcher, and active hero map stage."""
    strip_col, mode_col = st.columns([3.8, 1.4])
    with strip_col:
        render_html(build_orientation_strip_html())
    with mode_col:
        hero_mode = segmented_selector(
            "Kartenansicht",
            options=["3D-Globus", "2D-Weltkarte"],
            default="3D-Globus",
            key="ov_hero_map_mode",
        )

    if hero_mode == "2D-Weltkarte":
        _render_world_map_tab(
            data,
            filters,
            scoped,
            briefing,
            key_prefix="hero_",
            map_height=460,
            include_origin_details=False,
        )
        return hero_mode

    payload = build_globe_stage_payload(
        briefing=briefing,
        total_accounts_all=len(data.accounts),
        total_posts_all=len(data.posts),
        available_topics=data.available_conflict_topics,
        active_topic=filters.selected_conflict_topic,
        active_view=VIEW_OVERVIEW,
        logo_uri=get_logo_data_uri(),
    )
    globe_event = render_globe_command_component(payload, height=580, key="ov_globe_command")
    _handle_globe_component_event(globe_event, data.available_conflict_topics)
    return hero_mode


def _render_executive_kpis(scoped: ScopedData, briefing: Mapping[str, Any]) -> None:
    """Render 4 luminous glassmorphic KPI cards with plain-German explanations."""
    summary = briefing["summary"]
    trends = briefing.get("trends") or {}
    dom_conflict = (briefing.get("narratives") or {}).get("dominant_conflict")

    direction = str(trends.get("direction") or "Stabil")
    delta_pp = float(trends.get("delta_pp") or 0.0)
    trend_accent = (
        PALETTE["critical"] if direction == "Steigend" else (PALETTE["safe"] if direction == "Fallend" else PALETTE["cyan"])
    )
    trend_sub = (
        f"{delta_pp:+.1f} Pp. vs. Vorperiode ({trends.get('days_covered', 0)} T.)"
        if direction != "Unzureichende Historie"
        else f"Ø Bot-Score: {summary['avg_score']:.1f}"
    )

    topic_val = str(dom_conflict["topic"]) if dom_conflict else "Kein Hotspot"
    topic_sub = (
        f"{dom_conflict['suspicious']} auffällig · Anteil {dom_conflict['bot_rate_pct']:.1f} %"
        if dom_conflict
        else f"{len(scoped.accounts)} Accounts im Filter"
    )
    posts_fmt = f"{int(summary['total_posts']):,}".replace(",", ".")

    render_kpi_cards(
        [
            {
                "label": "Auffällige Accounts (Score ≥ 40)",
                "value": f"{summary['suspicious_count']}",
                "sub": f"{summary['suspicious_rate_pct']:.1f} % aller Accounts · Hochverd. (≥ 70): {summary['high_risk_count']}",
                "hint": "Heuristik-Schwellenwert: Accounts mit mehreren Bot-Indikatoren (kein Beweis).",
                "accent": risk_color(float(summary["suspicious_rate_pct"]) * 1.5),
            },
            {
                "label": "Aktivitätstrend",
                "value": direction if direction != "Unzureichende Historie" else f"Ø {summary['avg_score']:.1f}",
                "sub": trend_sub,
                "hint": "Veränderung des Anteils verdächtiger Posts gegenüber der Vorperiode.",
                "accent": trend_accent,
            },
            {
                "label": "Aktive Kampagnen",
                "value": f"{summary['campaigns_count']}",
                "sub": f"Vernetzung: {summary['campaign_coverage_pct']:.0f} % · {posts_fmt} Posts",
                "hint": "Account-Gruppen mit zeitlicher (Sync-Burst) oder textlicher Koordination.",
                "accent": PALETTE["warning"] if summary["campaigns_count"] else PALETTE["safe"],
            },
            {
                "label": "Top-Konfliktfeld",
                "value": topic_val,
                "sub": topic_sub,
                "hint": "Themenfeld mit den meisten auffälligen Accounts im aktiven Filter.",
                "accent": PALETTE["critical"] if dom_conflict and float(dom_conflict["bot_rate_pct"]) >= 30.0 else PALETTE["violet"],
            },
        ]
    )


def _render_conflict_brennpunkt_deck(
    conflicts: Sequence[Mapping[str, Any]],
    available_topics: Sequence[str],
    briefing: Mapping[str, Any],
) -> None:
    """Render geopolitical Conflict Brennpunkte and a separated section for non-conflict themes."""
    geo_conflicts = [c for c in conflicts if is_geopolitical_conflict(str(c.get("topic") or ""))][:4]
    other_topics = [c for c in conflicts if not is_geopolitical_conflict(str(c.get("topic") or ""))][:4]
    if not geo_conflicts and not other_topics:
        render_hero_insights_column(briefing)
        return

    avail_set = set(available_topics)
    if geo_conflicts:
        st.caption("KONFLIKT-BRENNPUNKTE")
        for idx, row in enumerate(geo_conflicts):
            topic = str(row.get("topic") or "")
            card_col, btn_col = st.columns([4.6, 1.05])
            with card_col:
                render_html(build_conflict_card_html(row, card_idx=idx))
            with btn_col:
                st.markdown("<div style='height:20px;'></div>", unsafe_allow_html=True)
                if topic in avail_set and st.button("Fokus →", key=f"ov_focus_topic_{idx}", width="stretch"):
                    select_conflict_topic(topic)

    if other_topics:
        if geo_conflicts:
            st.markdown("<div style='height:6px;'></div>", unsafe_allow_html=True)
        st.caption("WEITERE THEMEN (KEIN KONFLIKT)")
        for idx, row in enumerate(other_topics):
            topic = str(row.get("topic") or "")
            card_col, btn_col = st.columns([4.6, 1.05])
            with card_col:
                render_html(build_conflict_card_html(row, card_idx=100 + idx))
            with btn_col:
                st.markdown("<div style='height:20px;'></div>", unsafe_allow_html=True)
                if topic in avail_set and st.button("Fokus →", key=f"ov_focus_other_{idx}", width="stretch"):
                    select_conflict_topic(topic)


def _render_conflicts_and_trends_tab(
    data: DashboardData,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
    *,
    is_dossier_mode: bool = False,
    title_overrides: Mapping[str, str] | None = None,
) -> None:
    """Render Tab 1: Trends, Conflict Ranking, Conflict x Platform Matrix, and Brennpunkt Deck."""
    narr = briefing.get("narratives") or {}
    conflicts = narr.get("conflict_breakdown") or []

    left_col, right_col = st.columns([1.38, 1.0])
    with left_col:
        chart_mode = segmented_selector(
            "Konflikt-Ansicht",
            options=["Tagesverlauf", "Konflikt-Ranking", "Matrix"],
            default="Tagesverlauf",
            key="ov_hero_mode",
        )
        if chart_mode == "Tagesverlauf":
            rows = (briefing.get("trends") or {}).get("daily_rows") or []
            if rows:
                fig = build_trend_figure_cached(data.snapshot_version, scoped.scope_key, rows, height=345)
                st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
            else:
                st.caption("Keine datierten Posts für einen Tagesverlauf vorhanden.")
        elif chart_mode == "Konflikt-Ranking":
            if conflicts:
                fig = build_conflicts_figure_cached(data.snapshot_version, scoped.scope_key, conflicts, height=345)
                st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
            else:
                st.caption("Keine Themenzuordnung im aktuellen Filter verfügbar.")
        else:
            fig_mat = build_conflict_platform_heatmap_cached(
                data.snapshot_version, scoped.scope_key, narr.get("conflict_platform_matrix") or {}, height=345
            )
            if fig_mat is not None:
                st.plotly_chart(fig_mat, width="stretch", config=PLOTLY_CONFIG)
            else:
                st.caption("Keine Plattform-Matrix im aktuellen Filter verfügbar.")

    with right_col:
        if is_dossier_mode:
            render_hero_insights_column(briefing)
        else:
            _render_conflict_brennpunkt_deck(conflicts, data.available_conflict_topics, briefing)

    if not is_dossier_mode:
        _render_narrative_pulse_section(briefing, title_overrides=title_overrides)


def _render_narrative_pulse_section(
    briefing: Mapping[str, Any],
    *,
    heading: str = "Aktive Narrative",
    title_overrides: Mapping[str, str] | None = None,
) -> None:
    """Render the 3-column PII-free Narrative Pulse Cards strip with Ø Bot-Score & German summaries."""
    narratives = (briefing.get("narratives") or {}).get("active_narratives") or []
    findings = (briefing.get("summary") or {}).get("key_findings") or []

    if narratives:
        shown_cnt = min(len(narratives), 6)
        badge_txt = f"{shown_cnt} von {len(narratives)} aktiv" if len(narratives) > 6 else f"{len(narratives)} aktiv"
        render_section_header(
            heading,
            subtitle="PII-freie Begriffs-Cluster — Ø Score (0–100) zeigt die mittlere Bot-Auffälligkeit der beteiligten Accounts",
            badge=badge_txt,
        )
        render_html(build_narrative_pulse_cards_html(narratives, limit=6, title_overrides=title_overrides))

    if findings:
        with st.expander("Executive Kernaussagen (Zusammenfassung)", expanded=not narratives):
            for finding in findings[:5]:
                st.markdown(f"- {finding}")


def _render_conflict_theater_dossier(
    data: DashboardData,
    filters: FilterState,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
    content_insight: Mapping[str, Any] | None = None,
) -> None:
    """Render Mode B: Dedicated immersive Conflict & Topic Theater Deep-Dive."""
    topic = filters.selected_conflict_topic
    conflicts = (briefing.get("narratives") or {}).get("conflict_breakdown") or []
    matched_row = next((c for c in conflicts if c.get("topic") == topic), conflicts[0] if conflicts else None)

    back_col, _ = st.columns([1.35, 4.65])
    with back_col:
        if st.button("← Zurück zum Lagebild", key="ov_back_all_topics", width="stretch"):
            select_conflict_topic(FILTER_ALL_TOPICS)

    render_html(
        build_theater_hero_banner_html(
            topic,
            briefing["summary"],
            matched_row,
            briefing.get("trends") or {},
        )
    )
    render_content_insight_panel(data.snapshot_version, scoped.scope_key, content_insight)
    render_conflict_dossier_body(data.snapshot_version, scoped.scope_key, briefing)
    title_overrides = (content_insight or {}).get("narrative_titles") if isinstance(content_insight, Mapping) else None
    field_lbl = "Konfliktfeld" if is_geopolitical_conflict(topic) else "Themenfeld"
    _render_narrative_pulse_section(
        briefing,
        heading=f"Top-Narrative im {field_lbl}: {topic}",
        title_overrides=title_overrides if isinstance(title_overrides, Mapping) else None,
    )


def _render_focused_country_banner(
    focus_iso2: str,
    country_df: pd.DataFrame,
    origin_hotspots: Sequence[Mapping[str, Any]],
    *,
    key_prefix: str = "",
    in_expander: bool = False,
) -> None:
    """Render an obsidian-glass OSINT inspection card for a country clicked on the 2D world map."""
    matched_rows = country_df[country_df["ISO2"] == focus_iso2] if not country_df.empty else pd.DataFrame()
    hotspot_match = next(
        (h for h in origin_hotspots if str(h.get("iso2") or "").upper() == focus_iso2),
        None,
    )
    if matched_rows.empty and hotspot_match is None:
        return

    if not matched_rows.empty:
        row = matched_rows.iloc[0]
        land = str(row["Land"])
        accounts = int(row["Accounts"])
        suspicious = int(row["Verdächtig (>= 40)"])
        high_risk = int(row["Hochverdächtig (>= 70)"])
        bot_rate = float(row["Bot-Anteil (%)"])
        avg_score = float(row["Ø Bot-Score"])
        top_type = str(row["Top Bot-Typ"])
    elif hotspot_match is not None:
        land = str(hotspot_match.get("country") or focus_iso2)
        accounts = int(hotspot_match.get("accounts") or 0)
        suspicious = int(hotspot_match.get("suspicious") or 0)
        high_risk = int(hotspot_match.get("high_risk") or 0)
        bot_rate = float(hotspot_match.get("bot_rate_pct") or 0.0)
        avg_score = float(hotspot_match.get("avg_score") or 0.0)
        top_type = "-"
    else:
        return

    lift = float(hotspot_match.get("lift") or 0.0) if hotspot_match else 0.0
    is_over = bool(hotspot_match.get("is_overrepresented")) if hotspot_match else False
    accent = risk_color(bot_rate)
    lift_pill = (
        f'<span class="bd-context-pill" style="border-color:rgba(245,158,11,0.5); color:#FBBF24;">⚠ Lift {lift:.2f}×</span>'
        if is_over
        else (f'<span class="bd-context-pill">Lift {lift:.2f}×</span>' if lift > 0 else "")
    )

    focus_key = f"{key_prefix}geo_map_focus_iso2"
    last_click_key = f"_{key_prefix}geo_map_last_click_iso2"
    nonce_key = f"{key_prefix}geo_map_chart_nonce"

    info_col, reset_col = st.columns([4.8, 1.2])
    with info_col:
        render_html(
            f"""
            <div class="bd-panel" style="padding:0.7rem 1rem; margin:0.25rem 0 0.75rem 0; border-left:3px solid {accent};">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem;">
                    <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
                        <span class="mono" style="font-size:0.74rem; color:#7DD3FC; font-weight:700;">⌖ LÄNDER-ZOOM</span>
                        <span style="font-size:0.98rem; font-weight:800; color:#F8FAFC;">{html.escape(land)} ({html.escape(focus_iso2)})</span>
                        {lift_pill}
                    </div>
                    <div class="mono" style="font-size:0.78rem; color:#CBD5E1;">
                        Accounts: <b>{accounts}</b> · Verdächtig: <b style="color:{accent};">{suspicious}</b> ({bot_rate:.1f}%) ·
                        Hochverd.: <b>{high_risk}</b> · Ø Score: <b>{avg_score:.1f}</b>
                    </div>
                </div>
                <div style="font-size:0.76rem; color:#94A3B8; margin-top:0.25rem;">
                    Dominanter Bot-Typ: <span style="color:#E2E8F0;">{html.escape(top_type)}</span>
                </div>
            </div>
            """
        )
    with reset_col:
        st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
        if st.button("× Zoom zurück", key=f"ov_{key_prefix}geo_reset_country_zoom", width="stretch"):
            st.session_state[focus_key] = None
            st.session_state[last_click_key] = None
            st.session_state[nonce_key] = int(st.session_state.get(nonce_key) or 0) + 1
            if in_expander:
                st.session_state["ov_detail_expander_open"] = True
            st.rerun()


def _render_world_map_tab(
    data: DashboardData,
    filters: FilterState,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
    *,
    key_prefix: str = "",
    map_height: int = 380,
    include_origin_details: bool = True,
    in_expander: bool = False,
) -> None:
    """Render interactive choropleth world map with click-zoom, regional presets, lift & 24h UTC radar."""
    c1, c2, c3, c4 = st.columns([1.75, 1.65, 1.55, 1.05])
    with c1:
        geo_focus = str(
            st.selectbox("Fokus", options=_GEO_FOCUS_OPTIONS, index=0, key=f"{key_prefix}geo_map_focus")
            or _GEO_FOCUS_OPTIONS[0]
        )
    with c2:
        geo_metric = str(
            st.selectbox(
                "Metrik",
                options=["Verdächtig (>= 40)", "Accounts", "Ø Bot-Score", "Bot-Anteil (%)"],
                index=0,
                key=f"{key_prefix}geo_map_metric",
            )
            or "Verdächtig (>= 40)"
        )
    with c3:
        geo_region = str(
            st.selectbox(
                "Region",
                options=list(_GEO_SCOPE_MAP.keys()),
                index=0,
                key=f"{key_prefix}geo_map_scope",
            )
            or next(iter(_GEO_SCOPE_MAP))
        )

    last_region_key = f"_{key_prefix}geo_map_last_region"
    focus_key = f"{key_prefix}geo_map_focus_iso2"
    last_click_key = f"_{key_prefix}geo_map_last_click_iso2"
    nonce_key = f"{key_prefix}geo_map_chart_nonce"

    if st.session_state.get(last_region_key) != geo_region:
        st.session_state[last_region_key] = geo_region
        st.session_state[focus_key] = None
        st.session_state[last_click_key] = None
        st.session_state[nonce_key] = int(st.session_state.get(nonce_key) or 0) + 1

    min_s = (
        RISK_CRITICAL_THRESHOLD
        if geo_focus.startswith("Hochverdächtig")
        else (RISK_WARNING_THRESHOLD if geo_focus.startswith("Auffällig") else 0.0)
    )
    country_df, active_cov = get_country_stats_cached(data.snapshot_version, scoped.scope_key, min_s, scoped.accounts)

    with c4:
        st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
        country_csv = get_export_csv_cached(("ov_countries", data.snapshot_version, scoped.scope_key, min_s), country_df)
        st.download_button(
            label="CSV",
            data=country_csv,
            file_name=f"botdetec_countries_{scoped.timestamp_tag}.csv",
            mime="text/csv",
            width="stretch",
            disabled=country_df.empty,
            key=f"{key_prefix}geo_map_csv_dl",
        )

    opt_left, opt_right = st.columns([2.2, 3.8])
    with opt_left:
        show_conflicts = st.toggle("Konflikt-Hotspots anzeigen", value=True, key=f"{key_prefix}geo_map_show_conflicts")
    with opt_right:
        st.caption("Tipp: Klicke direkt auf ein Land in der Karte, um in diese Region hineinzuzoomen.")

    focus_iso2 = st.session_state.get(focus_key)
    origin_hotspots = (briefing.get("origin") or {}).get("country_hotspots") or []
    conflict_hotspots = (briefing.get("narratives") or {}).get("conflict_breakdown") or []
    chart_nonce = int(st.session_state.get(nonce_key) or 0)

    if country_df.empty and filters.platform_choice == "reddit":
        st.caption(f"Reddit stellt kein öffentliches Länderfeld bereit ({active_cov['without_country']} Accounts).")
    else:
        fig_map = get_world_map_figure_cached(
            data.snapshot_version,
            scoped.scope_key,
            min_s,
            geo_metric,
            _GEO_SCOPE_MAP[geo_region],
            map_height,
            country_df,
            region_preset=geo_region,
            focus_iso2=focus_iso2,
            show_conflicts=show_conflicts,
            _conflict_hotspots=conflict_hotspots,
            _origin_hotspots=origin_hotspots,
        )
        chart_event = st.plotly_chart(
            fig_map,
            width="stretch",
            config=PLOTLY_CONFIG,
            on_select="rerun",
            selection_mode="points",
            key=f"ov_{key_prefix}world_map_chart_{chart_nonce}",
        )
        clicked_iso2 = extract_selected_country_iso2(chart_event)
        if clicked_iso2 and clicked_iso2 != st.session_state.get(last_click_key):
            st.session_state[last_click_key] = clicked_iso2
            st.session_state[focus_key] = clicked_iso2
            if in_expander:
                st.session_state["ov_detail_expander_open"] = True
            st.rerun()
        elif not clicked_iso2:
            st.session_state[last_click_key] = None

        if focus_iso2:
            _render_focused_country_banner(
                str(focus_iso2),
                country_df,
                origin_hotspots,
                key_prefix=key_prefix,
                in_expander=in_expander,
            )

    if include_origin_details:
        render_origin_detail_panel(data.snapshot_version, scoped.scope_key, briefing)


def _render_risk_and_cohorts_tab(data: DashboardData, scoped: ScopedData, briefing: Mapping[str, Any]) -> None:
    """Render Tab 4: Bot-type bar chart, platform score histogram, and creation cohorts."""
    t1, t2, _ = st.columns([2.2, 1.8, 3.0])
    with t1:
        hide_zero = st.toggle("Score 0 ausblenden", value=False, key="ov_hide_zero_score")
    with t2:
        use_log = st.toggle("Log-Achse", value=False, key="ov_log_axis")

    fig_types, fig_hist = _build_risk_charts_cached(
        data.snapshot_version, scoped.scope_key, hide_zero, use_log, scoped.accounts
    )
    if fig_types is None or fig_hist is None:
        st.info("Alle gefilterten Accounts haben Score 0. Deaktiviere den Toggle zum Anzeigen.")
    else:
        c_left, c_right = st.columns([1.1, 1.0])
        with c_left:
            st.plotly_chart(fig_types, width="stretch", config=PLOTLY_CONFIG)
        with c_right:
            st.plotly_chart(fig_hist, width="stretch", config=PLOTLY_CONFIG)

    render_cohorts_and_campaigns_geo_panel(data.snapshot_version, scoped.scope_key, briefing)


def _render_top_suspects_tab(data: DashboardData, scoped: ScopedData) -> None:
    """Render Tab 5: Top-5 highest-risk suspects with 1-click Dossier jump + top campaign banner."""
    posts_by_acc = scoped.posts_by_account or data.posts_by_account_all
    top5 = _build_top5_suspects_df_cached(
        data.snapshot_version,
        scoped.scope_key,
        is_privacy_mode(),
        scoped.accounts,
        posts_by_acc,
        data.context_labels,
    )
    for _, row in top5.iterrows():
        aid = str(row["account_id"])
        info_col, action_col = st.columns([5.2, 1.0])
        country_txt = str(row.get("Land") or "Unbekannt")
        country_pill = f'<span class="bd-geo-badge">{html.escape(country_txt)}</span>' if country_txt != "Unbekannt" else ""
        with info_col:
            render_html(
                f"""
                <div class="bd-panel" style="padding:0.65rem 0.95rem; margin-bottom:0.4rem;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.4rem;">
                        <div style="display:flex; align-items:center; flex-wrap:wrap; gap:0.4rem;">
                            {render_platform_tag(str(row['Plattform']))}
                            <span class="mono" style="font-weight:700; color:#F8FAFC;">{html.escape(str(row['Handle']))}</span>
                            {render_severity_pill(float(row['Bot-Score']))}
                            {country_pill}
                            <span style="color:#CBD5E1; font-size:0.81rem;">{html.escape(str(row['Bot-Typ']))}</span>
                        </div>
                        <div class="mono" style="font-size:0.73rem; color:#94A3B8;">
                            {int(row['Verdächtige Posts'])} auffällige Posts · {html.escape(str(row['Quellen / Ziele'])[:44])}
                        </div>
                    </div>
                    <div style="font-size:0.77rem; color:#94A3B8; margin-top:0.25rem;">
                        {html.escape(str(row['Top-3-Indikatoren']))}
                    </div>
                </div>
                """
            )
        with action_col:
            st.markdown("<div style='height:9px;'></div>", unsafe_allow_html=True)
            if st.button("Dossier →", key=f"ov_jump_{aid}", width="stretch"):
                open_account_dossier(aid)

    if scoped.campaigns:
        camp_top = scoped.campaigns[0]
        pz_id = str(camp_top.get("patient_zero_account_id") or "")
        pz_acc = data.accounts_by_id.get(pz_id) or {}
        pz_handle = format_public_handle(
            pz_id, pz_acc.get("handle"), str(camp_top.get("platform") or ""), privacy_mode=is_privacy_mode()
        )
        camp_title = format_campaign_label(camp_top, data.context_labels, include_count=False)
        s_col, b_col = st.columns([4.6, 1.3])
        with s_col:
            st.info(
                f"Stärkste Kampagne: **{camp_title}** · {camp_top['account_count']} Acc / {camp_top['post_count']} Posts · "
                f"Ø Score {float(camp_top['avg_bot_score']):.1f} · Frühester Account: `{pz_handle}`"
            )
        with b_col:
            if st.button("Netzwerk öffnen →", type="primary", width="stretch"):
                st.session_state["active_view"] = VIEW_NETWORKS
                st.rerun()


def _render_detail_analysis_expander(
    data: DashboardData,
    filters: FilterState,
    scoped: ScopedData,
    briefing: Mapping[str, Any],
    *,
    is_dossier_mode: bool,
    content_insight: Mapping[str, Any] | None,
    title_overrides: Mapping[str, str] | None,
    hero_map_mode: str = "3D-Globus",
) -> None:
    """Render the 5-tab deep-dive analysis and Markdown export section."""
    with st.expander(
        "Detail-Analyse & Export öffnen (5 Tabs: Verlauf, Narrative, Herkunft, Motive, Accounts)",
        expanded=bool(st.session_state.get("ov_detail_expander_open", False)),
    ):
        if not is_dossier_mode:
            if content_insight:
                render_content_insight_panel(data.snapshot_version, scoped.scope_key, content_insight)
            _, dl_col = st.columns([4.8, 1.2])
            with dl_col:
                md_bytes = build_briefing_markdown_cached(
                    data.snapshot_version,
                    scoped.scope_key,
                    tuple(scoped.active_pills),
                    briefing,
                    content_insight,
                    insight_sig=insight_cache_signature(content_insight),
                )
                st.download_button(
                    label="Briefing (.md)",
                    data=md_bytes,
                    file_name=f"botdetec_lagebriefing_{scoped.timestamp_tag}.md",
                    mime="text/markdown",
                    width="stretch",
                    key="ov_download_briefing_md",
                )
        tab_conflicts, tab_origin, tab_goals, tab_risk, tab_action = st.tabs(
            [
                "Konflikte & Verlauf",
                "Herkunft & Zeitzonen",
                "Ziele & Motive",
                "Risiko & Kohorten",
                "Top-Auffälligkeiten",
            ]
        )
        with tab_conflicts:
            _render_conflicts_and_trends_tab(
                data,
                scoped,
                briefing,
                is_dossier_mode=is_dossier_mode,
                title_overrides=title_overrides,
            )
        with tab_origin:
            if hero_map_mode == "2D-Weltkarte" and not is_dossier_mode:
                st.caption("Die interaktive 2D-Weltkarte ist oben im Lagebild aktiv. Hier folgen Länder-Lift & 24h-UTC-Radar:")
                render_origin_detail_panel(data.snapshot_version, scoped.scope_key, briefing)
            else:
                _render_world_map_tab(
                    data,
                    filters,
                    scoped,
                    briefing,
                    key_prefix="tab_",
                    map_height=380,
                    include_origin_details=True,
                    in_expander=True,
                )
        with tab_goals:
            render_goals_detail_panel(data.snapshot_version, scoped.scope_key, briefing)
        with tab_risk:
            _render_risk_and_cohorts_tab(data, scoped, briefing)
        with tab_action:
            _render_top_suspects_tab(data, scoped)


def render_overview_workspace(data: DashboardData, filters: FilterState, scoped: ScopedData) -> None:
    """Render Workspace 1: 3D Globe / 2D World Map Command Center + integrated Konflikt-Dossier & Detail Tabs."""
    if not data.accounts:
        render_empty_state(
            title="Noch keine Analysedaten in Neon vorhanden",
            subtitle="Starte deinen ersten YouTube-, X- oder Reddit-Scan unter «System & Methodik».",
            show_banner=True,
        )
        _, center_col, _ = st.columns([2, 2, 2])
        with center_col:
            if st.button("Ersten Scan starten →", type="primary", width="stretch"):
                st.session_state["active_view"] = VIEW_SYSTEM
                st.rerun()
        return

    if not scoped.accounts:
        _render_topic_command_strip(data, filters)
        st.info("Keine Accounts entsprechen den aktuellen Filtern.")
        return

    briefing = get_intelligence_briefing_cached(
        data.snapshot_version,
        scoped.scope_key,
        scoped.accounts,
        scoped.posts_by_selected_accounts,
        scoped.campaigns,
        data.context_labels,
    )

    is_dossier_mode = filters.selected_conflict_topic != FILTER_ALL_TOPICS
    has_extra_filters = (
        filters.platform_choice != FILTER_ALL_PLATFORMS
        or filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS
        or filters.selected_context != FILTER_ALL_CONTEXTS
        or filters.min_score > 0
        or bool(filters.selected_bot_types)
    )
    content_insight = resolve_scoped_content_insight(
        stored_insights=data.content_insights,
        snapshot_version=data.snapshot_version,
        scope_type="topic" if is_dossier_mode else "global",
        scope_key=filters.selected_conflict_topic if is_dossier_mode else "all",
        scope_label=filters.selected_conflict_topic if is_dossier_mode else "Gesamtlagebild",
        posts=scoped.posts_by_selected_accounts,
        accounts_by_id=data.accounts_by_id,
        campaigns_count=len(scoped.campaigns),
        narratives=(briefing.get("narratives") or {}).get("active_narratives") or (),
        filter_scope_key=scoped.scope_key,
        use_stored=not has_extra_filters,
    )
    raw_overrides = (content_insight or {}).get("narrative_titles") if isinstance(content_insight, Mapping) else None
    title_overrides = raw_overrides if isinstance(raw_overrides, Mapping) else None

    hero_map_mode = "3D-Globus"
    if is_dossier_mode:
        _render_compact_top_bar(data, filters, scoped, briefing, content_insight=content_insight)
        _render_topic_command_strip(data, filters)
        _render_conflict_theater_dossier(data, filters, scoped, briefing, content_insight=content_insight)
    else:
        hero_map_mode = _render_3d_globe_command_hero(data, filters, scoped, briefing)
        _render_executive_kpis(scoped, briefing)

    _render_detail_analysis_expander(
        data,
        filters,
        scoped,
        briefing,
        is_dossier_mode=is_dossier_mode,
        content_insight=content_insight,
        title_overrides=title_overrides,
        hero_map_mode=hero_map_mode,
    )
    render_footer_disclaimer(METHODOLOGY_DISCLAIMER)
