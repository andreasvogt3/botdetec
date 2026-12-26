"""Workspace 4: Coordinated Campaigns & Interactive NetworkX Graph."""

from __future__ import annotations

import html
from collections.abc import Mapping
from typing import Any

import streamlit as st

from core.constants import METHODOLOGY_DISCLAIMER
from core.text import strip_trailing_video_id
from ui.access import format_public_handle, is_privacy_mode
from ui.cache import get_campaign_network_cached
from ui.dashboard_data import format_campaign_label, format_dt_short
from ui.sidebar import DashboardData, ScopedData, open_account_dossier
from ui.theme import (
    PLOTLY_CONFIG,
    render_empty_state,
    render_footer_disclaimer,
    render_header_bar,
    render_html,
    risk_color,
    segmented_selector,
)


def _format_topic_chips_html(
    coord_sig: Mapping[str, Any],
    fallback_topic: str,
) -> str:
    """Build compact HTML chips for the campaign's conflict topic and narrative keywords."""
    topic = str(coord_sig.get("conflict_topic") or fallback_topic or "").strip()
    keywords = [str(k).strip() for k in (coord_sig.get("topic_keywords") or ()) if str(k).strip()][:5]
    chips: list[str] = []
    if topic and topic != "Sonstiges":
        chips.append(
            f'<span class="bd-chip" style="border-color:rgba(56,189,248,0.35); color:#7DD3FC;">'
            f'{html.escape(topic)}</span>'
        )
    chips.extend(f'<span class="bd-chip">{html.escape(kw)}</span>' for kw in keywords)
    if not chips:
        return ""
    return (
        '<div style="display:flex; flex-wrap:wrap; gap:0.28rem; margin-top:0.55rem;">'
        + "".join(chips)
        + "</div>"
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

    topic_chips_html = _format_topic_chips_html(
        coord_sig,
        data.context_conflict_topics.get(ctx, ""),
    )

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
            {topic_chips_html}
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
    """Render the edge-filter control and cached interactive Plotly campaign network graph."""
    camp_ctx = str(selected_camp.get("target_context") or "")
    is_cross_target = camp_ctx.startswith("cross_target:")

    stored_edge_types = coord_sig.get("edge_type_counts") or coord_sig.get("edge_counts") or {}
    edge_filter_opts = ["Alle", "Text-Cluster", "Sync-Burst"]
    if is_cross_target or stored_edge_types.get("narrative_cluster"):
        edge_filter_opts.append("Narrativ-Cluster")
    if is_cross_target or stored_edge_types.get("cross_target_coactivity"):
        edge_filter_opts.append("Ko-Aktivität")
    if is_cross_target or stored_edge_types.get("cross_target_duplicate"):
        edge_filter_opts.append("Copy-Paste")
    if camp_plat == "youtube":
        edge_filter_opts.append("YouTube-Antwortkette")
    elif camp_plat == "reddit":
        edge_filter_opts.append("Reddit-Antwortkette")

    edge_filter_choice = segmented_selector(
        "Kanten-Filter",
        options=edge_filter_opts,
        default="Alle",
        key="camp_edge_filter",
    )

    readable_graph_title = (
        f"Koordinations-Netzwerk · "
        f"{format_campaign_label(selected_camp, data.context_labels, include_count=False)}"
    )
    fig_net, edge_counts = get_campaign_network_cached(
        data.snapshot_version,
        str(selected_camp.get("campaign_id") or ""),
        edge_filter_choice,
        is_privacy_mode(),
        readable_graph_title,
        selected_camp,
        data.accounts_by_id,
        data.posts_by_account_all,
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
    dup_edges = int(edge_breakdown.get("cross_target_duplicate", edge_counts.get("cross_target_duplicate", 0)))
    burst_edges = int(edge_breakdown.get("sync_burst", edge_counts.get("sync_burst", 0)))
    reply_edges = int(
        edge_breakdown.get("youtube_reply_chain", edge_counts.get("youtube_reply_chain", 0))
    ) + int(edge_breakdown.get("reddit_reply_chain", edge_counts.get("reddit_reply_chain", 0)))

    summary_rows = [
        ("Kanten gesamt", str(total_edges)),
        ("Text-Cluster-Kanten", str(cluster_edges)),
        ("Narrativ-Cluster-Kanten", str(narr_edges)),
        ("Ko-Aktivitäts-Kanten", str(coact_edges)),
        ("Copy-Paste-Kanten", str(dup_edges)),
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


def render_campaigns_workspace(
    data: DashboardData,
    scoped: ScopedData,
    *,
    embedded: bool = False,
) -> None:
    """Render Coordinated Campaigns & Interactive Network Graph (standalone or embedded)."""
    if not embedded:
        render_header_bar(
            title="Kampagnen & Netzwerk",
            subtitle="Koordinations-Cluster inkl. zeitlicher Einordnung, Narrativ-Keywords und interaktivem Graphen.",
            context_pills=scoped.active_pills,
            show_logo=False,
        )

    if not scoped.campaigns:
        render_empty_state(
            title="Keine koordinierten Kampagnen erkannt",
            subtitle="Für die aktuell gewählten Filter wurden keine verbundenen Bot-Cluster in Neon gefunden.",
        )
        if not embedded:
            render_footer_disclaimer(METHODOLOGY_DISCLAIMER)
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

    if not embedded:
        render_footer_disclaimer(METHODOLOGY_DISCLAIMER)
