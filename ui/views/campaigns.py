"""Workspace 4: Coordinated Campaigns & Interactive NetworkX Graph."""

from __future__ import annotations

import html
from collections.abc import Mapping
from typing import Any

import streamlit as st

from core.constants import METHODOLOGY_DISCLAIMER
from core.text import strip_trailing_video_id
from ui.access import format_public_handle, is_privacy_mode
from ui.dashboard_data import format_campaign_label, format_dt_short
from ui.network_graph import build_campaign_network_figure
from ui.sidebar import DashboardData, ScopedData, open_account_dossier
from ui.theme import (
    PLOTLY_CONFIG,
    render_empty_state,
    render_header_bar,
    render_html,
    risk_color,
)


def _render_campaign_summary_card(
    selected_camp: Mapping[str, Any],
    data: DashboardData,
) -> tuple[str, Mapping[str, Any]]:
    """Render the left-column campaign KPI card and earliest-account dossier button."""
    pz_id = str(selected_camp.get("patient_zero_account_id") or "")
    pz_acc = data.accounts_by_id.get(pz_id) or {}
    coord_sig = selected_camp.get("coordination_signals") or {}
    burst_s = coord_sig.get("burst_span_seconds")
    ctx = str(selected_camp.get("target_context") or "")
    camp_plat = str(selected_camp.get("platform") or "")
    avg_camp_score = float(selected_camp.get("avg_bot_score") or 0.0)
    density_val = float(coord_sig.get("graph_density") or 0.0)
    pz_display = format_public_handle(
        pz_id,
        pz_acc.get("handle"),
        str(pz_acc.get("platform") or camp_plat),
        privacy_mode=is_privacy_mode(),
    )

    if ctx.startswith("cross_target:"):
        shared_t_list = coord_sig.get("shared_targets") or []
        clean_ctx = f"Zielübergreifend ({camp_plat.upper()}) · {len(shared_t_list)} geteilte Ziele"
    else:
        clean_ctx = strip_trailing_video_id(data.context_labels.get(ctx, ctx))

    render_html(
        f"""
        <div class="bd-panel">
            <div class="bd-kpi-label">Kampagnentyp</div>
            <div style="font-size:1.05rem; font-weight:700; color:#F8FAFC; margin:0.22rem 0 0.65rem 0;">
                {html.escape(str(selected_camp.get('campaign_type') or '-'))}
            </div>
            <div class="bd-kpi-label">Frühester Account im Cluster</div>
            <div class="mono" style="font-size:0.96rem; font-weight:600; color:#FACC15; margin:0.18rem 0 0.65rem 0;">
                ★ {html.escape(pz_display)}
            </div>
            <div class="bd-mini-grid">
                <div class="bd-mini-cell">
                    <div class="bd-mini-k">Accounts / Posts</div>
                    <div class="bd-mini-v">{int(selected_camp.get('account_count') or 0)} / {int(selected_camp.get('post_count') or 0)}</div>
                </div>
                <div class="bd-mini-cell">
                    <div class="bd-mini-k">Ø Bot-Score</div>
                    <div class="bd-mini-v" style="color:{risk_color(avg_camp_score)};">{avg_camp_score:.1f}</div>
                </div>
                <div class="bd-mini-cell">
                    <div class="bd-mini-k">Graph-Dichte</div>
                    <div class="bd-mini-v">{density_val:.2f}</div>
                </div>
                <div class="bd-mini-cell">
                    <div class="bd-mini-k">Burst-Spanne</div>
                    <div class="bd-mini-v">{f'{float(burst_s):.1f}s' if burst_s is not None else '-'}</div>
                </div>
            </div>
            <div class="bd-ev-meta" style="margin-top: 0.7rem; line-height: 1.55;">
                Kontext: <span style="color:#CBD5E1;">{html.escape(clean_ctx)}</span><br>
                Erster Post: <span style="color:#CBD5E1;">{html.escape(format_dt_short(selected_camp.get('first_post_at'), empty='-'))}</span>
            </div>
        </div>
        """
    )

    if pz_id in data.accounts_by_id and st.button(
        "Frühesten Account im Dossier öffnen →", type="primary", width="stretch"
    ):
        open_account_dossier(pz_id)

    return camp_plat, coord_sig


def _render_campaign_graph_panel(
    selected_camp: Mapping[str, Any],
    camp_plat: str,
    coord_sig: Mapping[str, Any],
    data: DashboardData,
) -> dict[str, int]:
    """Render the edge-filter radio bar and interactive Plotly campaign network graph."""
    member_id_set = {str(aid) for aid in (selected_camp.get("account_ids") or [])}
    camp_ctx = str(selected_camp.get("target_context") or "")
    is_cross_target = camp_ctx.startswith("cross_target:")
    if is_cross_target:
        camp_posts = [
            p
            for p in data.posts
            if str(p["account_id"]) in member_id_set and str(p.get("platform")) == camp_plat
        ]
    else:
        camp_posts = [
            p
            for p in data.posts
            if str(p["account_id"]) in member_id_set and str(p.get("target_context")) == camp_ctx
        ]

    stored_edge_types = coord_sig.get("edge_type_counts") or coord_sig.get("edge_counts") or {}
    edge_filter_opts = ["Alle", "Text-Cluster", "Sync-Burst"]
    if is_cross_target or stored_edge_types.get("narrative_cluster"):
        edge_filter_opts.append("Narrativ-Cluster")
    if is_cross_target or stored_edge_types.get("cross_target_coactivity"):
        edge_filter_opts.append("Ko-Aktivität")
    if camp_plat == "youtube":
        edge_filter_opts.append("YouTube-Antwortkette")
    elif camp_plat == "reddit":
        edge_filter_opts.append("Reddit-Antwortkette")

    filter_label_col, filter_radio_col = st.columns([1.2, 3.2])
    with filter_label_col:
        st.markdown(
            "<div style='padding-top: 0.35rem; font-size: 0.78rem; color: #94A3B8; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em;'>Kanten-Filter</div>",
            unsafe_allow_html=True,
        )
    with filter_radio_col:
        edge_filter_choice = st.radio(
            "Kanten-Filter",
            options=edge_filter_opts,
            horizontal=True,
            label_visibility="collapsed",
            key="camp_edge_filter",
        )

    readable_graph_title = (
        f"Koordinations-Netzwerk · "
        f"{format_campaign_label(selected_camp, data.context_labels, include_count=False)}"
    )
    fig_net, edge_counts = build_campaign_network_figure(
        campaign=selected_camp,
        accounts_by_id=data.accounts_by_id,
        campaign_posts=camp_posts,
        edge_filter=edge_filter_choice,
        graph_title=readable_graph_title,
        privacy_mode=is_privacy_mode(),
    )
    st.plotly_chart(fig_net, width="stretch", config=PLOTLY_CONFIG)
    return edge_counts


def _render_coordination_metrics_card(
    coord_sig: Mapping[str, Any],
    edge_counts: Mapping[str, int],
) -> None:
    """Render the edge breakdown summary panel and raw JSON expander."""
    edge_breakdown = coord_sig.get("edge_type_counts") or edge_counts or {}
    total_edges = int(coord_sig.get("edge_count") or sum(edge_counts.values()))
    cluster_edges = int(edge_breakdown.get("shared_text_cluster", edge_counts.get("shared_text_cluster", 0)))
    narr_edges = int(edge_breakdown.get("narrative_cluster", edge_counts.get("narrative_cluster", 0)))
    coact_edges = int(edge_breakdown.get("cross_target_coactivity", edge_counts.get("cross_target_coactivity", 0)))
    burst_edges = int(edge_breakdown.get("sync_burst", edge_counts.get("sync_burst", 0)))
    reply_edges = int(
        edge_breakdown.get("youtube_reply_chain", edge_counts.get("youtube_reply_chain", 0))
    ) + int(edge_breakdown.get("reddit_reply_chain", edge_counts.get("reddit_reply_chain", 0)))

    summary_rows = [
        ("Kanten gesamt", str(total_edges)),
        ("Text-Cluster-Kanten", str(cluster_edges)),
        ("Narrativ-Cluster-Kanten", str(narr_edges)),
        ("Ko-Aktivitäts-Kanten", str(coact_edges)),
        ("Sync-Burst-Kanten", str(burst_edges)),
        ("Antwortketten-Kanten", str(reply_edges)),
    ]
    rows_html = "".join(
        f'<div style="display:flex; justify-content:space-between; padding:0.24rem 0; border-bottom:1px solid rgba(148,163,184,0.09); font-size:0.80rem;">'
        f'<span style="color:#94A3B8;">{html.escape(k)}</span>'
        f'<span class="mono" style="color:#F8FAFC; font-weight:600;">{html.escape(v)}</span></div>'
        for k, v in summary_rows
    )
    render_html(
        f"""
        <div class="bd-panel" style="padding: 0.72rem 1rem; margin-top: 0.65rem;">
            <div class="bd-kpi-label" style="margin-bottom: 0.35rem;">Koordinations-Kennzahlen</div>
            {rows_html}
        </div>
        """
    )
    with st.expander("Koordinations-Signale (Roh-JSON)", expanded=False):
        st.json(coord_sig)


def render_campaigns_workspace(data: DashboardData, scoped: ScopedData) -> None:
    """Render Workspace 4: Coordinated Campaigns & Network Graph."""
    render_header_bar(
        title="Kampagnen & Netzwerk",
        subtitle="Auffällige Koordinations-Cluster aus NetworkX inkl. zeitlicher Einordnung und interaktivem Beziehungsgraphen.",
        context_pills=scoped.active_pills,
    )
    st.caption(METHODOLOGY_DISCLAIMER)

    if not scoped.campaigns:
        render_empty_state(
            title="Keine koordinierten Kampagnen erkannt",
            subtitle="Für die aktuell gewählten Filter wurden keine verbundenen Bot-Cluster in Neon gefunden.",
        )
        return

    camp_by_id = {str(c["campaign_id"]): c for c in scoped.campaigns}
    left_col, right_col = st.columns([1.25, 2.35])

    with left_col:
        campaign_ids = list(camp_by_id.keys())
        selected_cid = st.selectbox(
            "Kampagne auswählen",
            options=campaign_ids,
            format_func=lambda cid: format_campaign_label(
                camp_by_id[cid], data.context_labels, include_count=True
            ),
        )
        selected_camp = camp_by_id[selected_cid]
        camp_plat, coord_sig = _render_campaign_summary_card(selected_camp, data)

    with right_col:
        edge_counts = _render_campaign_graph_panel(selected_camp, camp_plat, coord_sig, data)

    with left_col:
        _render_coordination_metrics_card(coord_sig, edge_counts)
