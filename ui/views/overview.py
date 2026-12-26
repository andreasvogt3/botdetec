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
    VIEW_NETWORKS,
    VIEW_SYSTEM,
    build_accounts_dataframe,
    format_campaign_label,
    sort_accounts_dataframe,
)
from ui.sidebar import DashboardData, FilterState, ScopedData, open_account_dossier
from ui.theme import (
    BOT_TYPE_COLORS,
    PALETTE,
    PLATFORM_COLORS,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    render_empty_state,
    render_footer_disclaimer,
    render_html,
    render_kpi_cards,
    render_platform_tag,
    render_severity_pill,
    risk_color,
    segmented_selector,
)
from ui.views.overview_intelligence import (
    build_briefing_markdown_cached,
    build_conflicts_figure_cached,
    build_trend_figure_cached,
    render_cohorts_and_campaigns_geo_panel,
    render_goals_detail_panel,
    render_hero_insights_column,
    render_origin_detail_panel,
)

_GEO_SCOPE_MAP: dict[str, str] = {
    "Weltweit": "world",
    "Europa": "europe",
    "Nordamerika": "north america",
    "Asien": "asia",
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
    scoped: ScopedData,
    briefing: Mapping[str, Any],
) -> None:
    """Render a slim single-row workspace header with risk pill, filter tags, and Markdown export."""
    summary = briefing["summary"]
    sev_cls = f"bd-sev-{summary['risk_severity']}"
    pills_html = "".join(
        f'<span class="bd-context-pill">{html.escape(p)}</span>' for p in scoped.active_pills if p
    )
    head_col, btn_col = st.columns([4.8, 1.2])
    with head_col:
        render_html(
            f"""
            <div class="bd-header" style="margin-bottom:0.85rem;">
                <div style="display:flex; align-items:center; flex-wrap:wrap; gap:0.65rem;">
                    <span class="bd-header-title">Lagebild</span>
                    <span class="bd-sev {sev_cls}">LAGE: {html.escape(str(summary['risk_level']))}</span>
                    <span class="bd-context-pill">Konfidenz: {html.escape(str(summary['confidence_level']))}</span>
                </div>
                <div class="bd-pill-row">{pills_html}</div>
            </div>
            """
        )
    with btn_col:
        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
        md_bytes = build_briefing_markdown_cached(
            data.snapshot_version, scoped.scope_key, tuple(scoped.active_pills), briefing
        )
        st.download_button(
            label="Briefing (.md)",
            data=md_bytes,
            file_name=f"botdetec_lagebriefing_{scoped.timestamp_tag}.md",
            mime="text/markdown",
            width="stretch",
            key="ov_download_briefing_md",
        )


def _render_executive_kpis(scoped: ScopedData, briefing: Mapping[str, Any]) -> None:
    """Render 4 calm, decision-oriented KPI cards with trend delta and dominant conflict topic."""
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
        f"{dom_conflict['suspicious']} auffällig · Bot-Rate {dom_conflict['bot_rate_pct']:.1f} %"
        if dom_conflict
        else f"{len(scoped.accounts)} Accounts im Filter"
    )

    render_kpi_cards(
        [
            {
                "label": "Auffällige Accounts (>= 40)",
                "value": f"{summary['suspicious_count']}",
                "sub": f"{summary['suspicious_rate_pct']:.1f} % · Hochverd. (>= 70): {summary['high_risk_count']}",
                "accent": risk_color(float(summary["suspicious_rate_pct"]) * 1.5),
            },
            {
                "label": "Aktivitätstrend",
                "value": direction if direction != "Unzureichende Historie" else f"Ø {summary['avg_score']:.1f}",
                "sub": trend_sub,
                "accent": trend_accent,
            },
            {
                "label": "Aktive Kampagnen",
                "value": f"{summary['campaigns_count']}",
                "sub": f"Vernetzung: {summary['campaign_coverage_pct']:.0f} % · {summary['total_posts']} Posts",
                "accent": PALETTE["warning"] if summary["campaigns_count"] else PALETTE["safe"],
            },
            {
                "label": "Top-Themenfeld",
                "value": topic_val,
                "sub": topic_sub,
                "accent": PALETTE["violet"],
            },
        ]
    )


def _render_hero_section(data: DashboardData, scoped: ScopedData, briefing: Mapping[str, Any]) -> None:
    """Render the Above-the-Fold Hero Split: switchable primary chart (left) + findings & narratives (right)."""
    left_col, right_col = st.columns([1.45, 1.0])
    with left_col:
        hero_mode = segmented_selector(
            "Hero-Ansicht",
            options=["Tagesverlauf", "Konfliktfelder", "Weltkarte"],
            default="Tagesverlauf",
            key="ov_hero_mode",
        )
        if hero_mode == "Tagesverlauf":
            rows = (briefing.get("trends") or {}).get("daily_rows") or []
            if rows:
                fig = build_trend_figure_cached(data.snapshot_version, scoped.scope_key, rows, height=330)
                st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
            else:
                st.caption("Keine datierten Posts für einen Tagesverlauf vorhanden.")
        elif hero_mode == "Konfliktfelder":
            conflicts = (briefing.get("narratives") or {}).get("conflict_breakdown") or []
            if conflicts:
                fig = build_conflicts_figure_cached(data.snapshot_version, scoped.scope_key, conflicts, height=330)
                st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
            else:
                st.caption("Keine Themenzuordnung im aktuellen Filter verfügbar.")
        else:
            country_df, _ = get_country_stats_cached(data.snapshot_version, scoped.scope_key, 0.0, scoped.accounts)
            fig_map = get_world_map_figure_cached(
                data.snapshot_version, scoped.scope_key, 0.0, "Verdächtig (>= 40)", "world", 330, country_df
            )
            st.plotly_chart(fig_map, width="stretch", config=PLOTLY_CONFIG)

    with right_col:
        render_hero_insights_column(briefing)


def _render_world_map_tab(data: DashboardData, filters: FilterState, scoped: ScopedData, briefing: Mapping[str, Any]) -> None:
    """Render Tab 1: Interactive choropleth world map + lift + 24h UTC timezone profile."""
    c1, c2, c3, c4 = st.columns([1.9, 1.8, 1.3, 1.2])
    with c1:
        geo_focus = st.selectbox("Fokus", options=_GEO_FOCUS_OPTIONS, index=0, key="geo_map_focus")
    with c2:
        geo_metric = st.selectbox(
            "Metrik", options=["Verdächtig (>= 40)", "Accounts", "Ø Bot-Score", "Bot-Anteil (%)"], index=0, key="geo_map_metric"
        )
    with c3:
        geo_region = st.selectbox("Region", options=list(_GEO_SCOPE_MAP.keys()), index=0, key="geo_map_scope")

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
        )

    if country_df.empty and filters.platform_choice == "reddit":
        st.caption(f"Reddit stellt kein öffentliches Länderfeld bereit ({active_cov['without_country']} Accounts).")
    else:
        fig_map = get_world_map_figure_cached(
            data.snapshot_version, scoped.scope_key, min_s, geo_metric, _GEO_SCOPE_MAP[geo_region], 360, country_df
        )
        st.plotly_chart(fig_map, width="stretch", config=PLOTLY_CONFIG)

    render_origin_detail_panel(data.snapshot_version, scoped.scope_key, briefing)


def _render_risk_and_cohorts_tab(data: DashboardData, scoped: ScopedData, briefing: Mapping[str, Any]) -> None:
    """Render Tab 3: Bot-type bar chart, platform score histogram, and creation cohorts."""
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
    """Render Tab 4: Top-5 highest-risk suspects with 1-click Dossier jump + top campaign banner."""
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


def render_overview_workspace(data: DashboardData, filters: FilterState, scoped: ScopedData) -> None:
    """Render Workspace 1: Focused 2-tier Executive Lagebild."""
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

    _render_compact_top_bar(data, scoped, briefing)
    _render_executive_kpis(scoped, briefing)
    _render_hero_section(data, scoped, briefing)

    st.markdown("<div style='height:0.4rem;'></div>", unsafe_allow_html=True)
    tab_origin, tab_goals, tab_risk, tab_action = st.tabs(
        [
            "Herkunft & Zeitzonen",
            "Ziele & Motive",
            "Risiko & Kohorten",
            "Top-Auffälligkeiten",
        ]
    )
    with tab_origin:
        _render_world_map_tab(data, filters, scoped, briefing)
    with tab_goals:
        render_goals_detail_panel(data.snapshot_version, scoped.scope_key, briefing)
    with tab_risk:
        _render_risk_and_cohorts_tab(data, scoped, briefing)
    with tab_action:
        _render_top_suspects_tab(data, scoped)

    render_footer_disclaimer(METHODOLOGY_DISCLAIMER)
