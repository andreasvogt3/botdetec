"""Workspace 1: Executive Overview, interactive world map, risk charts, and top suspects."""

from __future__ import annotations

import html

import plotly.express as px
import streamlit as st

from core.constants import RISK_CRITICAL_THRESHOLD, RISK_WARNING_THRESHOLD
from ui.dashboard_data import (
    VIEW_CAMPAIGNS,
    VIEW_SOURCES,
    build_export_csv,
    format_campaign_label,
    sort_accounts_dataframe,
)
from ui.geo import build_country_stats_dataframe, build_world_map_figure
from ui.sidebar import DashboardData, FilterState, ScopedData, open_account_dossier
from ui.theme import (
    BOT_TYPE_COLORS,
    PALETTE,
    PLATFORM_COLORS,
    PLOTLY_CONFIG,
    apply_plotly_theme,
    render_empty_state,
    render_header_bar,
    render_html,
    render_kpi_cards,
    render_platform_tag,
    render_section_header,
    render_severity_pill,
    risk_color,
    style_risk_cell,
)

_GEO_SCOPE_MAP: dict[str, str] = {
    "Weltweit": "world",
    "Europa": "europe",
    "Nordamerika": "north america",
    "Asien": "asia",
}

_GEO_FOCUS_OPTIONS: list[str] = [
    "Auffällig & Bots (>= 40)",
    "Hochverdächtig (>= 70)",
    "Alle Accounts (>= 0)",
]


def _render_world_map_section(filters: FilterState, scoped: ScopedData) -> None:
    """Render the interactive Choropleth world map and country ranking table."""
    _, geo_susp_cov = build_country_stats_dataframe(scoped.accounts, min_score=RISK_WARNING_THRESHOLD)
    _, geo_all_cov = build_country_stats_dataframe(scoped.accounts, min_score=0.0)

    cov_pct = (
        geo_all_cov["with_country"] / geo_all_cov["total"] * 100.0
        if geo_all_cov["total"]
        else 0.0
    )
    render_section_header(
        "Weltkarte — Herkunftsländer der Accounts & Bots",
        subtitle="Geografische Auswertung auf Basis öffentlicher YouTube-Kanal-Länder und X-Profil-Standorte (Reddit veröffentlicht kein Länderfeld).",
        badge=(
            f"{geo_all_cov['with_country']} von {geo_all_cov['total']} mit Land "
            f"({cov_pct:.1f}%) · {geo_all_cov['countries_count']} Länder"
        ),
    )

    default_focus_idx = 0 if geo_susp_cov["with_country"] > 0 else 2
    focus_col, metric_col, scope_col = st.columns([2.1, 2.0, 1.5])
    with focus_col:
        geo_focus = st.selectbox(
            "Account-Fokus",
            options=_GEO_FOCUS_OPTIONS,
            index=default_focus_idx,
            key="geo_map_focus",
        )
    with metric_col:
        geo_metric = st.selectbox(
            "Farb-Metrik",
            options=["Accounts", "Verdächtig (>= 40)", "Ø Bot-Score", "Bot-Anteil (%)"],
            index=0,
            key="geo_map_metric",
        )
    with scope_col:
        geo_region_label = st.selectbox(
            "Kartenausschnitt",
            options=list(_GEO_SCOPE_MAP.keys()),
            index=0,
            key="geo_map_scope",
        )

    focus_min_score = (
        RISK_CRITICAL_THRESHOLD
        if geo_focus.startswith("Hochverdächtig")
        else (RISK_WARNING_THRESHOLD if geo_focus.startswith("Auffällig") else 0.0)
    )
    country_df, active_cov = build_country_stats_dataframe(
        scoped.accounts,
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
            scope=_GEO_SCOPE_MAP[geo_region_label],
            height=430,
        )
        st.plotly_chart(fig_map, width="stretch", config=PLOTLY_CONFIG)

    with rank_col:
        if country_df.empty:
            empty_sub = (
                f"Reddit stellt kein öffentliches Länderfeld pro Account bereit ({active_cov['without_country']} Reddit-Accounts). "
                "Für geografische Analysen wähle links YouTube, X oder «Alle»."
                if filters.platform_choice == "reddit"
                else f"{active_cov['without_country']} Accounts in dieser Auswahl haben kein öffentliches Land hinterlegt. "
                "Wähle oben «Alle Accounts (>= 0)» oder scanne weitere YouTube-Kanäle bzw. X-Hashtags."
            )
            render_empty_state(title="Keine Länderangaben in diesem Fokus", subtitle=empty_sub)
            return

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
            country_table.style.map(style_risk_cell, subset=["Ø Score", "Bot %"]).format(
                {"Ø Score": "{:.1f}", "Bot %": "{:.1f}%"}
            )
        )
        st.dataframe(styled_countries, width="stretch", height=275, hide_index=True)
        st.download_button(
            label=f"Länder-Report als CSV ({len(country_df)} Länder)",
            data=build_export_csv(country_df),
            file_name=f"botdetec_countries_{scoped.timestamp_tag}.csv",
            mime="text/csv",
            width="stretch",
        )


def _render_risk_distribution_section(scoped: ScopedData) -> None:
    """Render bot-type horizontal bar chart and platform score histogram."""
    render_section_header(
        "Risiko- & Typ-Verteilung",
        subtitle="Klassifizierung aller gefilterten Accounts nach Bot-Typ und Plattform-Score-Profil.",
        badge=f"{len(scoped.accounts)} Accounts",
    )
    zero_toggle_col, log_toggle_col, _ = st.columns([2.2, 1.8, 3.0])
    with zero_toggle_col:
        hide_zero_score = st.toggle(
            "Unauffällige (Score 0) ausblenden",
            value=False,
            key="ov_hide_zero_score",
        )
    with log_toggle_col:
        use_log_axis = st.toggle(
            "Logarithmische Achse",
            value=False,
            key="ov_log_axis",
        )

    chart_df = (
        scoped.accounts_df[scoped.accounts_df["Bot-Score"] > 0.0]
        if hide_zero_score
        else scoped.accounts_df
    )

    if chart_df.empty:
        st.info(
            "Alle gefilterten Accounts haben aktuell einen Bot-Score von 0. "
            "Deaktiviere den Toggle, um sie anzuzeigen."
        )
        return

    types_col, hist_col = st.columns([1.15, 1.0])
    with types_col:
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

    with hist_col:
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


def _render_top_suspects_section(data: DashboardData, scoped: ScopedData) -> None:
    """Render top-5 highest-risk suspects with one-click Dossier jump and top campaign callout."""
    render_section_header(
        "Handlungsbedarf — Top-Verdächtige",
        subtitle="Die fünf Accounts mit dem höchsten Risiko-Score inkl. Direktzugriff auf das Explainable-AI-Dossier.",
        badge="Top 5 nach Score",
    )
    top5 = sort_accounts_dataframe(scoped.accounts_df, "Bot-Score (absteigend)").head(5)
    for _, row in top5.iterrows():
        aid = str(row["account_id"])
        info_col, action_col = st.columns([5.2, 1.0])
        country_txt = str(row.get("Land") or "Unbekannt")
        country_pill = (
            f'<span class="bd-geo-badge">{html.escape(country_txt)}</span>'
            if country_txt != "Unbekannt"
            else ""
        )
        with info_col:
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
        with action_col:
            st.markdown("<div style='height: 11px;'></div>", unsafe_allow_html=True)
            if st.button("Dossier →", key=f"ov_jump_{aid}", width="stretch"):
                open_account_dossier(aid)

    if scoped.campaigns:
        render_section_header(
            "Aktive Kampagnen",
            subtitle="Erkannte koordinierte Netzwerke mit höchstem durchschnittlichem Bot-Score.",
            badge=f"{len(scoped.campaigns)} aktiv",
        )
        camp_top = scoped.campaigns[0]
        pz_id = str(camp_top.get("patient_zero_account_id") or "")
        pz_handle = (data.accounts_by_id.get(pz_id) or {}).get("handle") or pz_id
        camp_title = format_campaign_label(camp_top, data.context_labels, include_count=False)
        summary_col, open_col = st.columns([4.5, 1.2])
        with summary_col:
            st.info(
                f"**{camp_title}** ({camp_top['campaign_type']}) · "
                f"{camp_top['account_count']} Accounts / {camp_top['post_count']} Posts · "
                f"Ø Score {float(camp_top['avg_bot_score']):.1f} · Patient Zero: `{pz_handle}`"
            )
        with open_col:
            if st.button("Netzwerk öffnen →", type="primary", width="stretch"):
                st.session_state["active_view"] = VIEW_CAMPAIGNS
                st.rerun()


def render_overview_workspace(data: DashboardData, filters: FilterState, scoped: ScopedData) -> None:
    """Render Workspace 1: Executive Overview & World Map."""
    render_header_bar(
        title="Lagebild & Herkunftskarte",
        subtitle="Executive-Überblick über Risikolage, geografische Verteilung der Accounts & Bots sowie prioritären Handlungsbedarf.",
        context_pills=scoped.active_pills,
    )

    if not data.accounts:
        render_empty_state(
            title="Noch keine Analysedaten in Neon vorhanden",
            subtitle=(
                "Starte deinen ersten YouTube-, X- oder Reddit-Scan unter «Scans & Watchlist», "
                "um Accounts, Herkunftsländer, Kommentare und koordinierte Kampagnen auszuwerten."
            ),
            show_banner=True,
        )
        _, center_col, _ = st.columns([2, 2, 2])
        with center_col:
            if st.button("Ersten Scan starten →", type="primary", width="stretch"):
                st.session_state["active_view"] = VIEW_SOURCES
                st.rerun()
        return

    total_f = len(scoped.accounts)
    high_risk_cnt = sum(
        1 for a in scoped.accounts if float(a.get("bot_score") or 0.0) >= RISK_CRITICAL_THRESHOLD
    )
    susp_cnt_all = sum(
        1 for a in scoped.accounts if float(a.get("bot_score") or 0.0) >= RISK_WARNING_THRESHOLD
    )
    avg_score = (
        sum(float(a.get("bot_score") or 0.0) for a in scoped.accounts) / total_f if total_f else 0.0
    )
    high_pct = (high_risk_cnt / total_f * 100.0) if total_f else 0.0

    render_kpi_cards(
        [
            {
                "label": "Analysierte Accounts",
                "value": f"{total_f}",
                "sub": f"Gesamt in Neon: {len(data.accounts)}",
                "accent": PALETTE["primary"],
            },
            {
                "label": "Hochverdächtig (>= 70)",
                "value": f"{high_risk_cnt}",
                "sub": f"{high_pct:.1f}% · Auffällig (>= 40): {susp_cnt_all}",
                "accent": PALETTE["critical"],
            },
            {
                "label": "Erkannte Kampagnen",
                "value": f"{len(scoped.campaigns)}",
                "sub": f"{len(scoped.posts_by_selected_accounts)} Posts im Fokus",
                "accent": PALETTE["warning"],
            },
            {
                "label": "Ø Bot-Score",
                "value": f"{avg_score:.1f}",
                "sub": "Skala 0 – 100 (mit FP-Schutz)",
                "accent": risk_color(avg_score),
            },
        ]
    )

    if scoped.accounts_df.empty:
        st.info("Keine Accounts entsprechen den aktuellen globalen Filtern.")
        return

    _render_world_map_section(filters, scoped)
    _render_risk_distribution_section(scoped)
    _render_top_suspects_section(data, scoped)
