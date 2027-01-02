"""Dashboard state containers, focused 4-workspace sidebar, and global scoping logic."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st

from core.constants import BOT_TYPE_BENIGN, RISK_CRITICAL_THRESHOLD
from core.text_signals import CONFLICT_TOPIC_GROUPS, normalize_conflict_topic
from ui.access import is_privacy_mode
from ui.cache import (
    CORE_CACHE_TTL_SECONDS,
    clear_all_dashboard_caches,
    register_derived_cache,
)
from ui.dashboard_data import (
    ACCOUNTS_DF_COLUMNS,
    ALL_VIEWS,
    FILTER_ALL_CONTEXTS,
    FILTER_ALL_PLATFORMS,
    FILTER_ALL_TOPICS,
    FILTER_ALL_YT_CHANNELS,
    INVESTIGATION_MODE_ACCOUNTS,
    VIEW_INVESTIGATION,
    VIEW_NETWORKS,
    VIEW_OVERVIEW,
    VIEW_SYSTEM,
    build_accounts_dataframe,
    extract_yt_channel_label,
)
from ui.theme import get_banner_data_uri, get_logo_data_uri, render_html, segmented_selector

_PLATFORM_PILL_LABELS: dict[str, str] = {
    FILTER_ALL_PLATFORMS: "Alle",
    "youtube": "YT",
    "reddit": "RD",
    "x": "X",
}


def _format_sidebar_topic_option(topic: str) -> str:
    """Display clear group prefixes separating geopolitical conflicts from non-conflict themes."""
    if topic == FILTER_ALL_TOPICS:
        return topic
    norm = normalize_conflict_topic(topic)
    if norm == "Sonstiges":
        return "Sonstiges (kein Konflikt)"
    grp = CONFLICT_TOPIC_GROUPS.get(norm)
    if grp == "Konflikt":
        return f"Konflikt · {norm}"
    if grp == "Politik":
        return f"Politik · {norm}"
    return norm

_FILTER_SESSION_KEYS = (
    "gf_platform",
    "gf_topic",
    "gf_yt_channel",
    "gf_context",
    "gf_min_score",
    "gf_bot_types",
)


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
    snapshot_version: int = 0
    total_high_risk_all: int | None = None
    context_conflict_topics: dict[str, str] = field(default_factory=dict)
    available_conflict_topics: list[str] = field(default_factory=list)
    content_insights: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class FilterState:
    """Active sidebar filter selections."""

    platform_choice: str
    selected_yt_channel: str
    selected_context: str
    min_score: int
    selected_bot_types: list[str]
    selected_conflict_topic: str = FILTER_ALL_TOPICS

    def cache_key(self) -> tuple[Any, ...]:
        """Return a hashable tuple uniquely identifying this filter configuration."""
        return (
            self.platform_choice,
            self.selected_conflict_topic,
            self.selected_yt_channel,
            self.selected_context,
            self.min_score,
            tuple(self.selected_bot_types),
        )


@dataclass(frozen=True)
class ScopedData:
    """Filtered accounts, posts, campaigns, optional DataFrame, and UI pills for the current scope."""

    accounts: list[dict[str, Any]]
    posts: list[dict[str, Any]]
    posts_by_selected_accounts: list[dict[str, Any]]
    campaigns: list[dict[str, Any]]
    accounts_df: pd.DataFrame
    active_pills: list[str]
    timestamp_tag: str
    scope_key: tuple[Any, ...] = ()
    posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]] = field(default_factory=dict)


def open_account_dossier(account_id: str) -> None:
    """Navigate directly to the Explainable-AI Dossier for ``account_id`` and rerun."""
    st.session_state["dossier_account_id"] = account_id
    st.session_state["active_view"] = VIEW_INVESTIGATION
    st.session_state["investigation_mode"] = INVESTIGATION_MODE_ACCOUNTS
    st.session_state["_dossier_sync_pending"] = True
    st.session_state["_inv_mode_sync_pending"] = True
    st.rerun()


def handle_dossier_query_param(accounts_by_id: Mapping[str, Mapping[str, Any]]) -> None:
    """Initialize default active view and honor ``?dossier=``, ``?view=``, and ``?topic=`` deep links."""
    if "active_view" not in st.session_state:
        st.session_state["active_view"] = VIEW_OVERVIEW

    qp_view = st.query_params.get("view")
    if qp_view and qp_view in ALL_VIEWS and st.session_state.get("_last_qp_view") != qp_view:
        st.session_state["active_view"] = qp_view
        st.session_state["_last_qp_view"] = qp_view

    qp_topic = st.query_params.get("topic")
    if qp_topic and st.session_state.get("_last_qp_topic") != qp_topic:
        st.session_state["_pending_topic_select"] = qp_topic
        st.session_state["active_view"] = VIEW_OVERVIEW
        st.session_state["_last_qp_topic"] = qp_topic

    qp_dossier = st.query_params.get("dossier")
    if qp_dossier and qp_dossier in accounts_by_id and st.session_state.get("_last_qp_dossier") != qp_dossier:
        st.session_state["dossier_account_id"] = qp_dossier
        st.session_state["active_view"] = VIEW_INVESTIGATION
        st.session_state["investigation_mode"] = INVESTIGATION_MODE_ACCOUNTS
        st.session_state["_dossier_sync_pending"] = True
        st.session_state["_inv_mode_sync_pending"] = True
        st.session_state["_last_qp_dossier"] = qp_dossier


def _sync_active_view_from_nav() -> None:
    """Sync active_view from the sidebar radio before the rerun body executes."""
    chosen = st.session_state.get("_nav_radio")
    if chosen in ALL_VIEWS:
        st.session_state["active_view"] = chosen


def _render_compact_brand(data: DashboardData) -> None:
    banner_uri = get_banner_data_uri()
    if banner_uri:
        brand_visual_html = (
            '<div class="bd-brand-banner-wrap">'
            f'<img src="{banner_uri}" class="bd-brand-banner" alt="Bot Detector — Detect • Analyze • OSINT" />'
            "</div>"
        )
    else:
        logo_uri = get_logo_data_uri()
        logo_html = (
            f'<img src="{logo_uri}" class="bd-brand-logo" style="width:42px; height:42px;" alt="Bot Detector" />'
            if logo_uri
            else ""
        )
        brand_visual_html = (
            f'<div class="bd-brand-row" style="gap:0.65rem;">'
            f'{logo_html}<div class="bd-brand-title" style="font-size:1.0rem;">BOT DETECTOR</div>'
            "</div>"
        )
    acc_str = f"{len(data.accounts):,}".replace(",", ".")
    posts_str = f"{len(data.posts):,}".replace(",", ".")
    render_html(
        f"""
        <div class="bd-brand" style="padding-bottom:0.65rem; margin-bottom:0.65rem;">
            {brand_visual_html}
            <div class="bd-brand-sub" style="margin-top:0.5rem;">
                <span class="bd-dot"></span>
                {acc_str} Acc · {posts_str} Posts
            </div>
        </div>
        """
    )


def _available_contexts_for_filters(
    data: DashboardData,
    platform_choice: str,
    selected_topic: str,
    selected_yt_channel: str,
) -> list[str]:
    result: list[str] = []
    for ctx in sorted(data.context_labels):
        if platform_choice == "youtube" and not ctx.startswith("video:"):
            continue
        if platform_choice == "x" and not ctx.startswith("hashtag:"):
            continue
        if platform_choice == "reddit" and not ctx.startswith(("subreddit:", "reddit_post:")):
            continue
        if selected_topic != FILTER_ALL_TOPICS and data.context_conflict_topics.get(ctx) != selected_topic:
            continue
        if (
            selected_yt_channel != FILTER_ALL_YT_CHANNELS
            and ctx not in data.channel_to_contexts.get(selected_yt_channel, set())
        ):
            continue
        result.append(ctx)
    return result


def _render_advanced_filters(
    data: DashboardData,
    platform_choice: str,
    selected_topic: str,
) -> tuple[str, str, int, list[str]]:
    """Render secondary filters tucked inside a collapsed expander to keep the sidebar calm."""
    adv_active = sum(
        [
            st.session_state.get("gf_yt_channel", FILTER_ALL_YT_CHANNELS) != FILTER_ALL_YT_CHANNELS,
            st.session_state.get("gf_context", FILTER_ALL_CONTEXTS) != FILTER_ALL_CONTEXTS,
            int(st.session_state.get("gf_min_score", 0)) > 0,
            bool(st.session_state.get("gf_bot_types")),
        ]
    )
    exp_label = f"Erweiterte Filter ({adv_active} aktiv)" if adv_active else "Erweiterte Filter"
    with st.expander(exp_label, expanded=False):
        selected_yt_channel = str(
            st.selectbox(
                "YouTube-Kanal",
                options=[FILTER_ALL_YT_CHANNELS, *data.yt_channel_options],
                index=0,
                disabled=(platform_choice in ("x", "reddit") or not data.yt_channel_options),
                key="gf_yt_channel",
            )
            or FILTER_ALL_YT_CHANNELS
        )
        available_contexts = _available_contexts_for_filters(
            data, platform_choice, selected_topic, selected_yt_channel
        )
        selected_context = str(
            st.selectbox(
                "Video / Post / Hashtag",
                options=[FILTER_ALL_CONTEXTS, *available_contexts],
                format_func=lambda c: c if c == FILTER_ALL_CONTEXTS else data.context_labels.get(c, c),
                index=0,
                key="gf_context",
            )
            or FILTER_ALL_CONTEXTS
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
            placeholder="Alle Bot-Typen",
            key="gf_bot_types",
        )
    return selected_yt_channel, selected_context, int(min_score), list(selected_bot_types)


def select_conflict_topic(topic: str) -> None:
    """Queue a conflict-topic selection and rerun so sidebar and top command bar stay synced."""
    st.session_state["_pending_topic_select"] = topic
    st.rerun()


def render_sidebar(data: DashboardData) -> FilterState:
    """Render the slim 4-workspace sidebar with platform/topic quick filters and collapsed details."""
    pending_topic = st.session_state.pop("_pending_topic_select", None)
    if pending_topic is not None:
        valid_topics = {FILTER_ALL_TOPICS, *data.available_conflict_topics}
        st.session_state["gf_topic"] = pending_topic if pending_topic in valid_topics else FILTER_ALL_TOPICS

    total_high_risk_all = (
        data.total_high_risk_all
        if data.total_high_risk_all is not None
        else sum(1 for a in data.accounts if float(a.get("bot_score") or 0.0) >= RISK_CRITICAL_THRESHOLD)
    )
    nav_labels = {
        VIEW_OVERVIEW: "Lagebild",
        VIEW_NETWORKS: f"Netzwerke & Vergleich ({len(data.campaigns)})",
        VIEW_INVESTIGATION: f"Ermittlung ({total_high_risk_all} krit.)",
        VIEW_SYSTEM: "System & Methodik",
    }

    with st.sidebar:
        _render_compact_brand(data)

        st.caption("NAVIGATION")
        current_view = st.session_state.get("active_view", VIEW_OVERVIEW)
        if current_view not in ALL_VIEWS:
            current_view = VIEW_OVERVIEW
            st.session_state["active_view"] = current_view
        if st.session_state.get("_nav_radio") != current_view:
            st.session_state["_nav_radio"] = current_view
        st.radio(
            "Navigation",
            options=ALL_VIEWS,
            format_func=lambda v: nav_labels[v],
            label_visibility="collapsed",
            key="_nav_radio",
            on_change=_sync_active_view_from_nav,
        )

        st.divider()
        st.caption("SCHNELLFILTER")
        platform_choice = segmented_selector(
            "Plattform",
            options=[FILTER_ALL_PLATFORMS, "youtube", "reddit", "x"],
            default=FILTER_ALL_PLATFORMS,
            format_func=lambda p: _PLATFORM_PILL_LABELS.get(p, p.upper()),
            key="gf_platform",
        )
        topic_options = [FILTER_ALL_TOPICS, *data.available_conflict_topics]
        selected_conflict_topic = str(
            st.selectbox(
                "Konflikt / Thema",
                options=topic_options,
                index=0,
                format_func=_format_sidebar_topic_option,
                key="gf_topic",
            )
            or FILTER_ALL_TOPICS
        )
        selected_yt_channel, selected_context, min_score, selected_bot_types = _render_advanced_filters(
            data, platform_choice, selected_conflict_topic
        )

        filters_modified = (
            platform_choice != FILTER_ALL_PLATFORMS
            or selected_conflict_topic != FILTER_ALL_TOPICS
            or selected_yt_channel != FILTER_ALL_YT_CHANNELS
            or selected_context != FILTER_ALL_CONTEXTS
            or min_score > 0
            or bool(selected_bot_types)
        )
        if filters_modified and st.button("Filter zurücksetzen", key="sb_reset_filters", width="stretch"):
            for key in _FILTER_SESSION_KEYS:
                st.session_state.pop(key, None)
            st.rerun()

        st.divider()
        if st.button("Daten aktualisieren", width="stretch"):
            clear_all_dashboard_caches()
            st.rerun()

    return FilterState(
        platform_choice=platform_choice,
        selected_yt_channel=selected_yt_channel,
        selected_context=selected_context,
        min_score=min_score,
        selected_bot_types=selected_bot_types,
        selected_conflict_topic=selected_conflict_topic,
    )


def _campaign_matches_scope(
    camp: Mapping[str, Any],
    filters: FilterState,
    channel_to_contexts: Mapping[str, set[str]],
    context_conflict_topics: Mapping[str, str],
) -> bool:
    """Return True if a campaign belongs to the active platform/topic/channel/context scope."""
    if filters.platform_choice != FILTER_ALL_PLATFORMS and camp.get("platform") != filters.platform_choice:
        return False
    ctx = str(camp.get("target_context") or "")
    coord_sig = camp.get("coordination_signals") or {}
    shared = set(coord_sig.get("shared_targets") or ())

    if filters.selected_conflict_topic != FILTER_ALL_TOPICS:
        raw_camp_topic = str(coord_sig.get("conflict_topic") or context_conflict_topics.get(ctx) or "")
        camp_topic = normalize_conflict_topic(raw_camp_topic) if raw_camp_topic else ""
        shared_topics = {
            normalize_conflict_topic(context_conflict_topics.get(c, ""))
            for c in shared
            if context_conflict_topics.get(c)
        }
        if camp_topic != filters.selected_conflict_topic and filters.selected_conflict_topic not in shared_topics:
            return False

    if filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS:
        ch_ctxs = channel_to_contexts.get(filters.selected_yt_channel, set())
        if ctx not in ch_ctxs and not (shared & ch_ctxs):
            return False

    return not (
        filters.selected_context != FILTER_ALL_CONTEXTS
        and ctx != filters.selected_context
        and filters.selected_context not in shared
    )


def _post_matches_filters(
    post: Mapping[str, Any],
    filters: FilterState,
    context_conflict_topics: Mapping[str, str],
) -> bool:
    """Return True if a post satisfies platform, conflict topic, YouTube channel, and context filters."""
    if filters.platform_choice != FILTER_ALL_PLATFORMS and post.get("platform") != filters.platform_choice:
        return False
    ctx = str(post.get("target_context") or "")
    if filters.selected_conflict_topic != FILTER_ALL_TOPICS:
        raw_post_topic = (post.get("nlp_metrics") or {}).get("conflict_topic") or context_conflict_topics.get(ctx)
        post_topic = normalize_conflict_topic(str(raw_post_topic)) if raw_post_topic else ""
        if post_topic != filters.selected_conflict_topic:
            return False
    if (
        filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS
        and extract_yt_channel_label(post) != filters.selected_yt_channel
    ):
        return False
    return filters.selected_context == FILTER_ALL_CONTEXTS or ctx == filters.selected_context


def _account_matches_filters(
    acc: Mapping[str, Any],
    filters: FilterState,
    *,
    context_filter_active: bool,
    eligible_aids: set[str],
) -> bool:
    """Return True if an account satisfies platform, context/topic, score, and bot-type filters."""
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
    if filters.selected_conflict_topic != FILTER_ALL_TOPICS:
        pills.append(f"Thema: {filters.selected_conflict_topic}")
    if filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS:
        pills.append(f"Kanal: {filters.selected_yt_channel}")
    if filters.selected_context != FILTER_ALL_CONTEXTS:
        pills.append(context_labels.get(filters.selected_context, filters.selected_context))
    if filters.min_score > 0:
        pills.append(f"Score >= {filters.min_score}")
    if filters.selected_bot_types:
        pills.append(f"Typen: {len(filters.selected_bot_types)}")
    return pills


def _is_unfiltered(filters: FilterState) -> bool:
    """Return True when no global sidebar filters restrict the dataset."""
    return (
        filters.platform_choice == FILTER_ALL_PLATFORMS
        and filters.selected_conflict_topic == FILTER_ALL_TOPICS
        and filters.selected_yt_channel == FILTER_ALL_YT_CHANNELS
        and filters.selected_context == FILTER_ALL_CONTEXTS
        and filters.min_score <= 0
        and not filters.selected_bot_types
    )


def _filter_scoped_records(
    data: DashboardData,
    filters: FilterState,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    Mapping[str, Sequence[Mapping[str, Any]]],
]:
    """Filter accounts, posts, and campaigns when at least one sidebar filter is active."""
    context_filter_active = (
        filters.selected_conflict_topic != FILTER_ALL_TOPICS
        or filters.selected_yt_channel != FILTER_ALL_YT_CHANNELS
        or filters.selected_context != FILTER_ALL_CONTEXTS
    )
    post_filter_active = filters.platform_choice != FILTER_ALL_PLATFORMS or context_filter_active
    filtered_posts = (
        [p for p in data.posts if _post_matches_filters(p, filters, data.context_conflict_topics)]
        if post_filter_active
        else data.posts
    )

    posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]]
    if context_filter_active:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for post in filtered_posts:
            grouped[str(post["account_id"])].append(post)
        eligible_aids = set(grouped.keys())
        posts_by_account = grouped
    else:
        eligible_aids = set()
        posts_by_account = data.posts_by_account_all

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
    if filters.min_score > 0 or filters.selected_bot_types:
        filtered_account_ids = {str(a["account_id"]) for a in filtered_accounts}
        posts_by_selected = [p for p in filtered_posts if str(p["account_id"]) in filtered_account_ids]
    else:
        posts_by_selected = filtered_posts

    filtered_campaigns = [
        camp
        for camp in data.campaigns
        if _campaign_matches_scope(camp, filters, data.channel_to_contexts, data.context_conflict_topics)
    ]
    return filtered_accounts, filtered_posts, posts_by_selected, filtered_campaigns, posts_by_account


def apply_global_filters(
    data: DashboardData,
    filters: FilterState,
    *,
    include_accounts_df: bool = True,
) -> ScopedData:
    """Filter accounts, posts, and campaigns according to the active sidebar filter state."""
    scope_key = filters.cache_key()
    pills = _build_active_pills(filters, data.context_labels)
    ts_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    if _is_unfiltered(filters):
        filtered_accounts = data.accounts
        filtered_posts = data.posts
        filtered_posts_by_selected_accounts = data.posts
        filtered_campaigns = data.campaigns
        posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]] = data.posts_by_account_all
    else:
        (
            filtered_accounts,
            filtered_posts,
            filtered_posts_by_selected_accounts,
            filtered_campaigns,
            posts_by_account,
        ) = _filter_scoped_records(data, filters)

    filtered_df = (
        build_accounts_dataframe(
            filtered_accounts,
            posts_by_account=posts_by_account,
            context_labels=data.context_labels,
            privacy_mode=is_privacy_mode(),
        )
        if include_accounts_df
        else pd.DataFrame(columns=ACCOUNTS_DF_COLUMNS)
    )

    return ScopedData(
        accounts=filtered_accounts,
        posts=filtered_posts,
        posts_by_selected_accounts=filtered_posts_by_selected_accounts,
        campaigns=filtered_campaigns,
        accounts_df=filtered_df,
        active_pills=pills,
        timestamp_tag=ts_tag,
        scope_key=scope_key,
        posts_by_account=posts_by_account,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=12, show_spinner=False)
def _apply_global_filters_cached_impl(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _data: DashboardData,
    _filters: FilterState,
) -> ScopedData:
    """Cached global scope filter (defers accounts_df building to views that need it)."""
    del snapshot_version, scope_key
    return apply_global_filters(_data, _filters, include_accounts_df=False)


def apply_global_filters_cached(data: DashboardData, filters: FilterState) -> ScopedData:
    """Return a cached ScopedData slice keyed by snapshot version and active sidebar filters."""
    return _apply_global_filters_cached_impl(
        data.snapshot_version,
        filters.cache_key(),
        data,
        filters,
    )
