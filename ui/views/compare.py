"""Workspace 2: Side-by-side cross-platform benchmark & comparison."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.constants import RISK_CRITICAL_THRESHOLD
from core.text import parse_iso_datetime
from ui.cache import (
    CORE_CACHE_TTL_SECONDS,
    get_comparison_entities_cached,
    get_comparison_summary_cached,
    get_export_csv_cached,
    register_derived_cache,
)
from ui.comparison import (
    MODE_CONTAINERS,
    MODE_ITEMS,
    MODE_PLATFORMS,
    build_comparison_activity_figure,
    build_comparison_bot_type_mix_figure,
    build_comparison_country_figure,
    build_comparison_distribution_figure,
    build_comparison_score_rate_figure,
)
from ui.sidebar import DashboardData, ScopedData
from ui.theme import (
    PALETTE,
    PLOTLY_CONFIG,
    render_empty_state,
    render_header_bar,
    render_kpi_cards,
    render_section_header,
    risk_color,
    segmented_selector,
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


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def _build_primary_comparison_charts_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    cmp_mode: str,
    risk_ordered_ids: tuple[str, ...],
    cmp_threshold: int,
    _summary_df: pd.DataFrame,
    _entity_data: Mapping[str, Mapping[str, Any]],
) -> tuple[go.Figure, go.Figure, go.Figure]:
    """Build and cache the three primary side-by-side Plotly comparison figures."""
    del snapshot_version, scope_key, cmp_mode, cmp_threshold
    fig_sr = build_comparison_score_rate_figure(_summary_df, height=360)
    fig_mix = build_comparison_bot_type_mix_figure(risk_ordered_ids, _entity_data, height=360)
    fig_dist = build_comparison_distribution_figure(risk_ordered_ids, _entity_data, height=360)
    return fig_sr, fig_mix, fig_dist


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def _build_secondary_comparison_chart_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    cmp_mode: str,
    risk_ordered_ids: tuple[str, ...],
    sub_chart_choice: str,
    _entity_data: Mapping[str, Mapping[str, Any]],
) -> tuple[go.Figure, bool]:
    """Build and cache the secondary comparison chart (geo heatmap or 24h UTC activity)."""
    del snapshot_version, scope_key, cmp_mode
    if sub_chart_choice == "Herkunftsländer (Heatmap)":
        return build_comparison_country_figure(risk_ordered_ids, _entity_data, top_n=8, height=325)
    return build_comparison_activity_figure(
        risk_ordered_ids, _entity_data, parse_iso_datetime, height=325
    ), True


def _render_comparison_kpis_and_matrix(
    summary_df: pd.DataFrame,
    cmp_threshold: int,
    export_key: tuple[Any, ...],
    timestamp_tag: str,
) -> None:
    """Render benchmark KPI cards, risk-colored comparison matrix, and cached CSV download."""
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
        cmp_csv = get_export_csv_cached(("cmp_csv", *export_key), summary_df)
        st.download_button(
            label="Vergleich als CSV",
            data=cmp_csv,
            file_name=f"botdetec_comparison_{timestamp_tag}.csv",
            mime="text/csv",
            width="stretch",
        )


def _render_comparison_charts(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    summary_df: pd.DataFrame,
    risk_ordered_ids: Sequence[str],
    entity_data: Mapping[str, Mapping[str, Any]],
    cmp_mode: str,
    cmp_threshold: int,
) -> None:
    """Render the two rows of cached side-by-side Plotly benchmark visualizations."""
    render_section_header(
        "Visueller Direktvergleich",
        subtitle="Kritischste Ziele stehen konsistent oben; Boxplot-Farben folgen direkt dem Ø-Bot-Score.",
        badge=cmp_mode,
    )
    ordered_tuple = tuple(risk_ordered_ids)
    fig_sr, fig_mix, fig_dist = _build_primary_comparison_charts_cached(
        snapshot_version,
        scope_key,
        cmp_mode,
        ordered_tuple,
        cmp_threshold,
        summary_df,
        entity_data,
    )
    score_col, mix_col = st.columns(2)
    with score_col:
        st.plotly_chart(fig_sr, width="stretch", config=PLOTLY_CONFIG)
    with mix_col:
        st.plotly_chart(fig_mix, width="stretch", config=PLOTLY_CONFIG)

    dist_col, secondary_col = st.columns(2)
    with dist_col:
        st.plotly_chart(fig_dist, width="stretch", config=PLOTLY_CONFIG)
    with secondary_col:
        sub_chart_choice = segmented_selector(
            "Zusatzvergleich",
            options=["Herkunftsländer (Heatmap)", "24h-Aktivität (UTC)"],
            default="Herkunftsländer (Heatmap)",
            key="cmp_secondary_chart",
        )
        fig_sec, has_sec_data = _build_secondary_comparison_chart_cached(
            snapshot_version,
            scope_key,
            cmp_mode,
            ordered_tuple,
            sub_chart_choice,
            entity_data,
        )
        if has_sec_data:
            st.plotly_chart(fig_sec, width="stretch", config=PLOTLY_CONFIG)
        else:
            render_empty_state(
                title="Keine öffentlichen Länderangaben in den gewählten Zielen",
                subtitle=(
                    "Reddit veröffentlicht keine Länderangaben pro Profil. "
                    "Wechsle oben auf «24h-Aktivität (UTC)», um die zeitlichen Aktivitätsmuster zu vergleichen."
                ),
            )


def render_compare_workspace(
    data: DashboardData,
    scoped: ScopedData,
    *,
    embedded: bool = False,
) -> None:
    """Render Cross-Platform Benchmark & Comparison (standalone or embedded)."""
    if not embedded:
        render_header_bar(
            title="Benchmark & Direktvergleich",
            subtitle="Vergleiche Kanäle, Subreddits, Hashtags, einzelne Posts oder Plattformen direkt hinsichtlich Bot-Rate, Risiko-Score und Herkunft.",
            context_pills=[f"Datenbasis: {len(scoped.accounts)} Accounts", f"{len(data.context_labels)} Ziele"],
            show_logo=False,
        )

    if not data.posts:
        render_empty_state(
            title="Noch keine Daten zum Vergleichen vorhanden",
            subtitle="Scanne mindestens zwei Ziele unter «System & Methodik → Scans & Watchlist», um einen direkten Vergleich zu erstellen.",
        )
        return

    if not scoped.posts:
        render_empty_state(
            title="Keine Daten für die aktuellen Filter zum Vergleichen vorhanden",
            subtitle="Passe die Plattform-, Themen- oder Score-Filter in der Sidebar an oder setze sie zurück.",
        )
        return

    mode_col, select_col, thresh_col = st.columns([1.8, 3.6, 1.6])
    with mode_col:
        cmp_mode = str(
            st.selectbox(
                "Vergleichsebene",
                options=[MODE_CONTAINERS, MODE_ITEMS, MODE_PLATFORMS],
                index=0,
                key="cmp_entity_mode",
            )
            or MODE_CONTAINERS
        )

    scoped_accounts_by_id = (
        data.accounts_by_id
        if len(scoped.accounts) == len(data.accounts)
        else {str(a["account_id"]): a for a in scoped.accounts}
    )
    ordered_ids, entity_data = get_comparison_entities_cached(
        data.snapshot_version,
        scoped.scope_key,
        cmp_mode,
        scoped.posts,
        scoped_accounts_by_id,
        scoped.campaigns,
        data.context_labels,
    )

    with select_col:
        default_selection = ordered_ids[: min(6, len(ordered_ids))]
        sel_key = f"cmp_select_{cmp_mode}"
        if sel_key in st.session_state:
            kept = [eid for eid in st.session_state[sel_key] if eid in ordered_ids]
            st.session_state[sel_key] = kept if kept else default_selection
        selected_cmp_ids = st.multiselect(
            "Ziele zum Vergleichen auswählen",
            options=ordered_ids,
            default=default_selection,
            format_func=lambda eid: (
                f"{entity_data[eid]['label']} ({len(entity_data[eid]['posts'])} Posts)"
            ),
            key=sel_key,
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

    selected_tuple = tuple(selected_cmp_ids)
    summary_df = get_comparison_summary_cached(
        data.snapshot_version,
        scoped.scope_key,
        cmp_mode,
        selected_tuple,
        float(cmp_threshold),
        RISK_CRITICAL_THRESHOLD,
        entity_data,
    )
    # Keep all visual charts strictly aligned with the risk-sorted order (highest risk at top)
    risk_ordered_ids = summary_df["entity_id"].tolist()

    export_key = (data.snapshot_version, scoped.scope_key, cmp_mode, selected_tuple, cmp_threshold)
    _render_comparison_kpis_and_matrix(summary_df, cmp_threshold, export_key, scoped.timestamp_tag)
    _render_comparison_charts(
        data.snapshot_version,
        scoped.scope_key,
        summary_df,
        risk_ordered_ids,
        entity_data,
        cmp_mode,
        cmp_threshold,
    )
