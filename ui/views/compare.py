"""Workspace 2: Side-by-side cross-platform benchmark & comparison."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import streamlit as st

from core.constants import RISK_CRITICAL_THRESHOLD
from core.text import parse_iso_datetime
from ui.comparison import (
    MODE_CONTAINERS,
    MODE_ITEMS,
    MODE_PLATFORMS,
    build_comparison_activity_figure,
    build_comparison_bot_type_mix_figure,
    build_comparison_country_figure,
    build_comparison_distribution_figure,
    build_comparison_entities,
    build_comparison_score_rate_figure,
    build_comparison_summary_df,
)
from ui.dashboard_data import build_export_csv, extract_yt_channel_label
from ui.sidebar import DashboardData, ScopedData
from ui.theme import (
    PALETTE,
    PLOTLY_CONFIG,
    render_empty_state,
    render_header_bar,
    render_kpi_cards,
    render_section_header,
    risk_color,
    style_risk_cell,
)

_COMPARISON_DISPLAY_COLS: list[str] = [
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


def _render_comparison_kpis_and_matrix(
    summary_df: pd.DataFrame,
    cmp_threshold: int,
    timestamp_tag: str,
) -> None:
    """Render benchmark KPI cards, risk-colored comparison matrix, and CSV download."""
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

    render_section_header(
        "Vergleichsmatrix",
        subtitle="Alle Kernkennzahlen sortiert nach höchster Bot-Rate; kritische Werte sind farblich nach Risiko markiert.",
        badge=f"Schwelle >= {cmp_threshold}",
    )
    styled_cmp = (
        summary_df[_COMPARISON_DISPLAY_COLS]
        .style.map(style_risk_cell, subset=["Bot-Rate (%)", "Ø Bot-Score"])
        .format(
            {
                "Bot-Rate (%)": "{:.1f}%",
                "Ø Bot-Score": "{:.1f}",
                "Max Score": "{:.1f}",
            }
        )
    )
    st.dataframe(styled_cmp, width="stretch", hide_index=True)

    _, export_col = st.columns([4.8, 1.4])
    with export_col:
        st.download_button(
            label="Vergleich als CSV",
            data=build_export_csv(summary_df),
            file_name=f"botdetec_comparison_{timestamp_tag}.csv",
            mime="text/csv",
            width="stretch",
        )


def _render_comparison_charts(
    summary_df: pd.DataFrame,
    risk_ordered_ids: Sequence[str],
    entity_data: Mapping[str, Mapping[str, Any]],
    cmp_mode: str,
) -> None:
    """Render the two rows of side-by-side Plotly benchmark visualizations."""
    render_section_header(
        "Visueller Direktvergleich",
        subtitle="Kritischste Ziele stehen konsistent oben; Boxplot-Farben folgen direkt dem Ø-Bot-Score.",
        badge=cmp_mode,
    )
    score_col, mix_col = st.columns(2)
    with score_col:
        fig_sr = build_comparison_score_rate_figure(summary_df, height=360)
        st.plotly_chart(fig_sr, width="stretch", config=PLOTLY_CONFIG)
    with mix_col:
        fig_mix = build_comparison_bot_type_mix_figure(risk_ordered_ids, entity_data, height=360)
        st.plotly_chart(fig_mix, width="stretch", config=PLOTLY_CONFIG)

    dist_col, secondary_col = st.columns(2)
    with dist_col:
        fig_dist = build_comparison_distribution_figure(risk_ordered_ids, entity_data, height=360)
        st.plotly_chart(fig_dist, width="stretch", config=PLOTLY_CONFIG)
    with secondary_col:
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
                    subtitle=(
                        "Reddit veröffentlicht keine Länderangaben pro Profil. "
                        "Wechsle oben auf «24h-Aktivität (UTC)», um die zeitlichen Aktivitätsmuster zu vergleichen."
                    ),
                )
        else:
            fig_act = build_comparison_activity_figure(
                risk_ordered_ids, entity_data, parse_iso_datetime, height=325
            )
            st.plotly_chart(fig_act, width="stretch", config=PLOTLY_CONFIG)


def render_compare_workspace(data: DashboardData, scoped: ScopedData) -> None:
    """Render Workspace 2: Cross-Platform Benchmark & Comparison."""
    render_header_bar(
        title="Benchmark & Direktvergleich",
        subtitle="Vergleiche YouTube-Kanäle, Reddit-Subreddits & X-Hashtags, einzelne Videos & Reddit-Posts oder Plattformen direkt hinsichtlich Bot-Rate, Risiko-Score, Bot-Typen und Herkunft.",
        context_pills=[f"Datenbasis: {len(data.accounts)} Accounts", f"{len(data.context_labels)} Ziele in Neon"],
    )

    if not data.posts:
        render_empty_state(
            title="Noch keine Daten zum Vergleichen vorhanden",
            subtitle="Scanne mindestens zwei Videos, Reddit-Posts, Kanäle, Subreddits oder Hashtags unter «Scans & Watchlist», um einen direkten Vergleich zu erstellen.",
        )
        return

    mode_col, select_col, thresh_col = st.columns([1.8, 3.6, 1.6])
    with mode_col:
        cmp_mode = st.selectbox(
            "Vergleichsebene",
            options=[MODE_CONTAINERS, MODE_ITEMS, MODE_PLATFORMS],
            index=0,
            key="cmp_entity_mode",
        )

    ordered_ids, entity_data = build_comparison_entities(
        posts=data.posts,
        accounts_by_id=data.accounts_by_id,
        campaigns=data.campaigns,
        context_labels=data.context_labels,
        extract_yt_channel_label=extract_yt_channel_label,
        entity_mode=cmp_mode,
    )

    with select_col:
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

    with thresh_col:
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
        high_risk_threshold=RISK_CRITICAL_THRESHOLD,
    )
    # Keep all visual charts strictly aligned with the risk-sorted order (highest risk at top)
    risk_ordered_ids = summary_df["entity_id"].tolist()

    _render_comparison_kpis_and_matrix(summary_df, cmp_threshold, scoped.timestamp_tag)
    _render_comparison_charts(summary_df, risk_ordered_ids, entity_data, cmp_mode)
