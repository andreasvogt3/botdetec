"""Dashboard state containers, sidebar navigation/filters, and global scoping logic."""

from __future__ import annotations

import html
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st

from core.constants import BOT_TYPE_BENIGN, PLATFORM_SHORT_TAGS, RISK_CRITICAL_THRESHOLD
from ui.access import is_privacy_mode
from ui.dashboard_data import (
    ALL_VIEWS,
    FILTER_ALL_CONTEXTS,
    FILTER_ALL_PLATFORMS,
    FILTER_ALL_YT_CHANNELS,
    INVESTIGATION_MODE_ACCOUNTS,
    VIEW_CAMPAIGNS,
    VIEW_COMPARE,
    VIEW_HELP,
    VIEW_INVESTIGATION,
    VIEW_OVERVIEW,
    VIEW_SOURCES,
    build_accounts_dataframe,
    clean_watchlist_display,
    extract_yt_channel_label,
)
from ui.theme import PALETTE, get_banner_data_uri, get_logo_data_uri, render_html


@dataclass(frozen=True)
class DashboardData:
    """Unfiltered snapshot loaded from Neon PostgreSQL plus derived lookup catalogs."""

    accounts: list[dict[str, Any]]
    posts: list[dict[str, Any]]
    campaigns: list[dict[str, Any]]
    watchlist_items: list[dict[str, Any]]
    account_labels: dict[str, dict[str, Any]]
    accounts_by_id: dict[str, dict[str, Any]]
    posts_by_account_all: dict[str, list[dict[str, Any]]]
    context_labels: dict[str, str]
    channel_to_contexts: dict[str, set[str]]
    yt_channel_options: list[str]
    available_bot_types: list[str]


@dataclass(frozen=True)
class FilterState:
    """Active sidebar filter selections."""

    platform_choice: str
    selected_yt_channel: str
    selected_context: str
    min_score: int
    selected_bot_types: list[str]


@dataclass(frozen=True)
class ScopedData:
    """Filtered accounts, posts, campaigns, DataFrame, and UI pills for the current scope."""

    accounts: list[dict[str, Any]]
    posts: list[dict[str, Any]]
    posts_by_selected_accounts: list[dict[str, Any]]
    campaigns: list[dict[str, Any]]
    accounts_df: pd.DataFrame
    active_pills: list[str]
    timestamp_tag: str


def open_account_dossier(account_id: str) -> None:
    """Navigate directly to the Explainable-AI Dossier for ``account_id`` and rerun."""
    st.session_state["dossier_account_id"] = account_id
    st.session_state["active_view"] = VIEW_INVESTIGATION
    st.session_state["investigation_mode"] = INVESTIGATION_MODE_ACCOUNTS
    st.rerun()


def handle_dossier_query_param(accounts_by_id: Mapping[str, Mapping[str, Any]]) -> None:
    """Initialize default active view and honor ``?dossier=<account_id>`` deep links."""
    if "active_view" not in st.session_state:
        st.session_state["active_view"] = VIEW_OVERVIEW

    qp_dossier = st.query_params.get("dossier")
    if qp_dossier and qp_dossier in accounts_by_id and st.session_state.get("_last_qp_dossier") != qp_dossier:
        st.session_state["dossier_account_id"] = qp_dossier
        st.session_state["active_view"] = VIEW_INVESTIGATION
        st.session_state["investigation_mode"] = INVESTIGATION_MODE_ACCOUNTS
        st.session_state["_last_qp_dossier"] = qp_dossier


def _render_sidebar_watchlist(data: DashboardData, active_wl_count: int) -> None:
    """Render the collapsed Watchlist preview expander inside the sidebar."""
    with st.expander(f"Watchlist ({active_wl_count} aktiv)", expanded=False):
        if data.watchlist_items:
            wl_lines: list[str] = []
            for item in data.watchlist_items[:8]:
                dot = "●" if item.get("is_active") else "○"
                color = PALETTE["safe"] if item.get("is_active") else "#64748B"
                plat = str(item.get("platform") or "")
                plat_tag = PLATFORM_SHORT_TAGS.get(plat, plat.upper())
                clean_lbl, _ = clean_watchlist_display(
                    plat, str(item.get("target_value") or ""), item.get("display_label")
                )
                wl_lines.append(
                    f'<div class="bd-sb-row">'
                    f'<span style="color:{color};">{dot}</span> '
                    f'<span class="mono" style="color:#94A3B8;">[{plat_tag}]</span> {html.escape(clean_lbl)}</div>'
                )
            if len(data.watchlist_items) > 8:
                wl_lines.append(
                    f'<div style="font-size:0.72rem; color:#64748B; margin-top:0.2rem;">'
                    f"+ {len(data.watchlist_items) - 8} weitere Ziele</div>"
                )
            render_html(f'<div class="bd-sb-card">{"".join(wl_lines)}</div>')
        else:
            st.caption("Noch keine Ziele gespeichert.")
        if st.button("Watchlist verwalten →", key="sb_open_watchlist", width="stretch"):
            st.session_state["active_view"] = VIEW_SOURCES
            st.rerun()


def render_sidebar(data: DashboardData) -> FilterState:
    """Render the executive sidebar (brand, navigation, watchlist preview, global filters)."""
    total_high_risk_all = sum(
        1 for a in data.accounts if float(a.get("bot_score") or 0.0) >= RISK_CRITICAL_THRESHOLD
    )
    active_wl_count = sum(1 for w in data.watchlist_items if w.get("is_active"))
    banner_uri = get_banner_data_uri()
    if banner_uri:
        sb_brand_header_html = (
            f'<div class="bd-brand-banner-wrap">'
            f'<img src="{banner_uri}" class="bd-brand-banner" alt="Bot Detector — Detect • Analyze • OSINT" />'
            f"</div>"
        )
    else:
        logo_uri = get_logo_data_uri()
        sb_logo_html = (
            f'<img src="{logo_uri}" class="bd-brand-logo" alt="Bot Detector Logo" />'
            if logo_uri
            else ""
        )
        sb_brand_header_html = (
            f'<div class="bd-brand-row">'
            f"{sb_logo_html}"
            f'<div><div class="bd-brand-title">BOT DETECTOR</div>'
            f'<div class="bd-brand-tagline">DETECT • ANALYZE • OSINT</div></div>'
            f"</div>"
        )

    with st.sidebar:
        render_html(
            f"""
            <div class="bd-brand">
                {sb_brand_header_html}
                <div class="bd-brand-sub">
                    <span class="bd-dot"></span>
                    Neon live · {len(data.accounts)} Acc · {len(data.posts)} Posts
                </div>
            </div>
            """
        )

        st.caption("ARBEITSBEREICHE")
        nav_labels = {
            VIEW_OVERVIEW: "Lagebild & Weltkarte",
            VIEW_COMPARE: f"Vergleich ({len(data.context_labels)} Ziele)",
            VIEW_INVESTIGATION: f"Ermittlung ({total_high_risk_all} krit.)",
            VIEW_CAMPAIGNS: f"Kampagnen ({len(data.campaigns)})",
            VIEW_SOURCES: f"Scans & Watchlist ({active_wl_count})",
            VIEW_HELP: "Hilfe & Methodik",
        }
        selected_view = st.radio(
            "Navigation",
            options=ALL_VIEWS,
            index=ALL_VIEWS.index(st.session_state["active_view"])
            if st.session_state["active_view"] in ALL_VIEWS
            else 0,
            format_func=lambda v: nav_labels[v],
            label_visibility="collapsed",
        )
        if selected_view != st.session_state["active_view"]:
            st.session_state["active_view"] = selected_view
            st.rerun()

        st.divider()
        _render_sidebar_watchlist(data, active_wl_count)

        st.caption("GLOBALE FILTER")
        platform_choice = st.selectbox(
            "Plattform",
            options=[FILTER_ALL_PLATFORMS, "youtube", "x", "reddit"],
            index=0,
            key="gf_platform",
        )
        selected_yt_channel = st.selectbox(
            "YouTube-Kanal",
            options=[FILTER_ALL_YT_CHANNELS, *data.yt_channel_options],
            index=0,
            disabled=(platform_choice in ("x", "reddit") or not data.yt_channel_options),
            key="gf_yt_channel",
        )

        available_contexts = sorted(
            ctx
            for ctx in data.context_labels
            if (
                platform_choice == FILTER_ALL_PLATFORMS
                or (platform_choice == "youtube" and ctx.startswith("video:"))
                or (platform_choice == "x" and ctx.startswith("hashtag:"))
                or (platform_choice == "reddit" and ctx.startswith(("subreddit:", "reddit_post:")))
            )
            and (
                selected_yt_channel == FILTER_ALL_YT_CHANNELS
                or ctx in data.channel_to_contexts.get(selected_yt_channel, set())
            )
        )
        selected_context = st.selectbox(
            "Video / Post / Hashtag",
            options=[FILTER_ALL_CONTEXTS, *available_contexts],
            format_func=lambda c: c if c == FILTER_ALL_CONTEXTS else data.context_labels.get(c, c),
            index=0,
            key="gf_context",
        )

        min_score = st.slider(
            "Mindest-Bot-Score",
            min_value=0,
            max_value=100,
            value=0,
            step=1,
            key="gf_min_score",
        )

        selected_bot_types = st.multiselect(
            "Bot-Typ",
            options=data.available_bot_types,
            default=[],
            placeholder="Alle Bot-Typen (zum Filtern wählen)",
            key="gf_bot_types",
        )

        filters_modified = (
            platform_choice != FILTER_ALL_PLATFORMS
            or selected_yt_channel != FILTER_ALL_YT_CHANNELS
            or selected_context != FILTER_ALL_CONTEXTS
            or min_score > 0
            or bool(selected_bot_types)
        )
        if filters_modified and st.button("Filter zurücksetzen", key="sb_reset_filters", width="stretch"):
            for key in ("gf_platform", "gf_yt_channel", "gf_context", "gf_min_score", "gf_bot_types"):
                st.session_state.pop(key, None)
            st.rerun()

        st.divider()
        if st.button("Neon-Daten aktualisieren", width="stretch"):
            st.cache_data.clear()
            st.rerun()

    return FilterState(
        platform_choice=platform_choice,
        selected_yt_channel=selected_yt_channel,
        selected_context=selected_context,
        min_score=min_score,
        selected_bot_types=list(selected_bot_types),
    )


def _campaign_matches_scope(
    camp: Mapping[str, Any],
    filters: FilterState,
    channel_to_contexts: Mapping[str, set[str]],
) -> bool:
    """Return True if a campaign belongs to the active platform/channel/context scope."""
    if filters.platform_choice != FILTER_ALL_PLATFORMS and camp.get("platform") != filters.platform_choice:
        return False
    ctx = str(camp.get("target_context") or "")
    shared = set((camp.get("coordination_signals") or {}).get("shared_targets") or ())
    if filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS:
        ch_ctxs = channel_to_contexts.get(filters.selected_yt_channel, set())
        if ctx not in ch_ctxs and not (shared & ch_ctxs):
            return False
    return not (
        filters.selected_context != FILTER_ALL_CONTEXTS
        and ctx != filters.selected_context
        and filters.selected_context not in shared
    )


def _post_matches_filters(post: Mapping[str, Any], filters: FilterState) -> bool:
    """Return True if a post satisfies the active platform, YouTube channel, and context filters."""
    if filters.platform_choice != FILTER_ALL_PLATFORMS and post.get("platform") != filters.platform_choice:
        return False
    if (
        filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS
        and extract_yt_channel_label(post) != filters.selected_yt_channel
    ):
        return False
    return (
        filters.selected_context == FILTER_ALL_CONTEXTS
        or str(post.get("target_context")) == filters.selected_context
    )


def _account_matches_filters(
    acc: Mapping[str, Any],
    filters: FilterState,
    *,
    context_filter_active: bool,
    eligible_aids: set[str],
) -> bool:
    """Return True if an account satisfies platform, context, score, and bot-type filters."""
    if filters.platform_choice != FILTER_ALL_PLATFORMS and acc.get("platform") != filters.platform_choice:
        return False
    if context_filter_active and str(acc["account_id"]) not in eligible_aids:
        return False
    if float(acc.get("bot_score") or 0.0) < float(filters.min_score):
        return False
    if filters.selected_bot_types:
        return str(acc.get("bot_type") or BOT_TYPE_BENIGN) in filters.selected_bot_types
    return True


def _build_active_pills(filters: FilterState, context_labels: Mapping[str, str]) -> list[str]:
    """Format active sidebar filters as compact status pill labels."""
    pills: list[str] = [f"Plattform: {filters.platform_choice}"]
    if filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS:
        pills.append(f"Kanal: {filters.selected_yt_channel}")
    if filters.selected_context != FILTER_ALL_CONTEXTS:
        pills.append(context_labels.get(filters.selected_context, filters.selected_context))
    if filters.min_score > 0:
        pills.append(f"Score >= {filters.min_score}")
    if filters.selected_bot_types:
        pills.append(f"Typen: {len(filters.selected_bot_types)}")
    return pills


def apply_global_filters(data: DashboardData, filters: FilterState) -> ScopedData:
    """Filter accounts, posts, and campaigns according to the active sidebar filter state."""
    filtered_posts = [p for p in data.posts if _post_matches_filters(p, filters)]

    posts_by_account_filtered: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in filtered_posts:
        posts_by_account_filtered[str(post["account_id"])].append(post)

    context_filter_active = (
        filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS
        or filters.selected_context != FILTER_ALL_CONTEXTS
    )
    eligible_aids = set(posts_by_account_filtered.keys())

    filtered_accounts = [
        acc
        for acc in data.accounts
        if _account_matches_filters(
            acc,
            filters,
            context_filter_active=context_filter_active,
            eligible_aids=eligible_aids,
        )
    ]
    filtered_account_ids = {str(a["account_id"]) for a in filtered_accounts}
    filtered_posts_by_selected_accounts = [
        p for p in filtered_posts if str(p["account_id"]) in filtered_account_ids
    ]
    filtered_campaigns = [
        camp
        for camp in data.campaigns
        if _campaign_matches_scope(camp, filters, data.channel_to_contexts)
    ]
    filtered_df = build_accounts_dataframe(
        filtered_accounts,
        posts_by_account=posts_by_account_filtered if context_filter_active else data.posts_by_account_all,
        context_labels=data.context_labels,
        privacy_mode=is_privacy_mode(),
    )

    return ScopedData(
        accounts=filtered_accounts,
        posts=filtered_posts,
        posts_by_selected_accounts=filtered_posts_by_selected_accounts,
        campaigns=filtered_campaigns,
        accounts_df=filtered_df,
        active_pills=_build_active_pills(filters, data.context_labels),
        timestamp_tag=datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"),
    )
