"""Interactive OSINT / Threat-Intelligence Streamlit dashboard for botdetec.

Reads directly from Neon PostgreSQL via database/db_client.py without loading
heavy NLP/PyTorch models on UI startup.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from core.text import parse_iso_datetime as _parse_dt
from ui.access import is_permanent_privacy_mode, render_admin_unlock
from ui.cache import (
    CORE_CACHE_TTL_SECONDS,
    META_CACHE_TTL_SECONDS,
    get_db_client,
    load_account_labels_cached,
    load_content_insights_cached,
    load_core_snapshot,
    load_watchlist_cached,
)
from ui.dashboard_data import (
    ALL_VIEWS,
    SIGNAL_LABELS,
    VIEW_CAMPAIGNS,
    VIEW_COMPARE,
    VIEW_HELP,
    VIEW_INVESTIGATION,
    VIEW_NETWORKS,
    VIEW_OVERVIEW,
    VIEW_SOURCES,
    VIEW_SYSTEM,
    build_accounts_dataframe,
    build_context_catalog,
    build_export_csv,
    build_export_json,
    build_suspicious_posts_dataframe,
    sort_accounts_dataframe,
)
from ui.dashboard_data import (
    build_post_suspicion_chips as _build_post_suspicion_chips,
)
from ui.dashboard_data import (
    clean_watchlist_display as _clean_watchlist_display,
)
from ui.dashboard_data import (
    extract_context_label as _extract_context_label,
)
from ui.dashboard_data import (
    extract_post_url as _extract_post_url,
)
from ui.dashboard_data import (
    extract_yt_channel_label as _extract_yt_channel_label,
)
from ui.dashboard_data import (
    format_campaign_label as _format_campaign_label,
)
from ui.dashboard_data import (
    format_dt_short as _format_dt_short,
)
from ui.dashboard_data import (
    humanize_signal as _humanize_signal,
)
from ui.dashboard_data import (
    is_post_suspicious as _is_post_suspicious,
)
from ui.dashboard_data import (
    json_default as _json_default,
)
from ui.dashboard_data import (
    parse_hashtag_list as _parse_hashtag_list,
)
from ui.dashboard_data import (
    safe_filename_tag as _safe_filename_tag,
)
from ui.dossier import render_account_dossier as _render_account_dossier
from ui.network_graph import _radial_text_position, build_campaign_network_figure
from ui.pipeline_runner import (
    render_reddit_source_status as _render_reddit_source_status,
)
from ui.pipeline_runner import (
    render_x_source_status as _render_x_source_status,
)
from ui.pipeline_runner import (
    run_cli as _run_cli,
)
from ui.pipeline_runner import (
    run_live_pipeline,
)
from ui.sidebar import (
    DashboardData,
    apply_global_filters_cached,
    handle_dossier_query_param,
    render_sidebar,
)
from ui.theme import FAVICON_PATH, inject_global_css
from ui.views import (
    render_investigation_workspace,
    render_networks_workspace,
    render_overview_workspace,
    render_system_workspace,
)

__all__ = [
    "ALL_VIEWS",
    "SIGNAL_LABELS",
    "VIEW_CAMPAIGNS",
    "VIEW_COMPARE",
    "VIEW_HELP",
    "VIEW_INVESTIGATION",
    "VIEW_NETWORKS",
    "VIEW_OVERVIEW",
    "VIEW_SOURCES",
    "VIEW_SYSTEM",
    "_build_post_suspicion_chips",
    "_clean_watchlist_display",
    "_extract_context_label",
    "_extract_post_url",
    "_extract_yt_channel_label",
    "_format_campaign_label",
    "_format_dt_short",
    "_humanize_signal",
    "_is_post_suspicious",
    "_json_default",
    "_parse_dt",
    "_parse_hashtag_list",
    "_radial_text_position",
    "_render_account_dossier",
    "_render_reddit_source_status",
    "_render_x_source_status",
    "_run_cli",
    "_safe_filename_tag",
    "build_accounts_dataframe",
    "build_campaign_network_figure",
    "build_context_catalog",
    "build_export_csv",
    "build_export_json",
    "build_suspicious_posts_dataframe",
    "load_account_labels",
    "load_all_accounts",
    "load_all_campaigns",
    "load_all_posts",
    "load_watchlist_items",
    "main",
    "run_live_pipeline",
    "sort_accounts_dataframe",
]


# ---------------------------------------------------------------------------
# Cached Neon PostgreSQL loaders (backed by shared connection pool)
# ---------------------------------------------------------------------------


@st.cache_data(ttl=CORE_CACHE_TTL_SECONDS, show_spinner=False)
def load_all_accounts() -> list[dict[str, Any]]:
    """Load all accounts from Neon PostgreSQL ordered by bot_score descending."""
    db = get_db_client()
    return db.run_read_with_retry(db.list_accounts)


@st.cache_data(ttl=CORE_CACHE_TTL_SECONDS, show_spinner=False)
def load_all_posts() -> list[dict[str, Any]]:
    """Load all posts from Neon PostgreSQL (no raw embeddings stored)."""
    db = get_db_client()
    return db.run_read_with_retry(db.list_posts)


@st.cache_data(ttl=CORE_CACHE_TTL_SECONDS, show_spinner=False)
def load_all_campaigns() -> list[dict[str, Any]]:
    """Load all detected campaigns from Neon PostgreSQL."""
    db = get_db_client()
    return db.run_read_with_retry(db.list_campaigns)


@st.cache_data(ttl=META_CACHE_TTL_SECONDS, show_spinner=False)
def load_watchlist_items() -> list[dict[str, Any]]:
    """Load all saved watchlist entries from Neon PostgreSQL."""
    return load_watchlist_cached()


@st.cache_data(ttl=META_CACHE_TTL_SECONDS, show_spinner=False)
def load_account_labels() -> dict[str, dict[str, Any]]:
    """Load all analyst verification labels ('bot'/'human') from Neon PostgreSQL."""
    return load_account_labels_cached()


def _format_db_connection_error(exc: Exception) -> str:
    """Format a user-facing German database error, separating quota limits from URL misconfiguration."""
    msg = str(exc)
    lower = msg.lower()
    if any(token in lower for token in ("exceeded the quota", "data transfer quota", "size limit")):
        return (
            f"Datenbank-Kontingent überschritten: {msg}\n\n"
            "Das Monats- oder Speicherlimit deines PostgreSQL-Anbieters wurde erreicht "
            "(z. B. Network Transfer / Storage). Prüfe die Usage-Anzeige beim Anbieter oder "
            "wechsle `DATABASE_URL` auf eine andere PostgreSQL-Instanz (z. B. Aiven)."
        )
    return (
        f"Verbindung zur PostgreSQL-Datenbank fehlgeschlagen: {msg}\n\n"
        "Prüfe `DATABASE_URL` in `.env` bzw. den App-Secrets."
    )


def _load_dashboard_data() -> DashboardData | None:
    """Assemble zero-copy cached PostgreSQL snapshot + lightweight watchlist/label metadata."""
    try:
        core = load_core_snapshot(omit_post_text=is_permanent_privacy_mode())
        watchlist_items = load_watchlist_cached()
        account_labels = load_account_labels_cached()
        content_insights = load_content_insights_cached()
    except Exception as exc:
        st.error(_format_db_connection_error(exc))
        return None

    return DashboardData(
        accounts=core.accounts,
        posts=core.posts,
        campaigns=core.campaigns,
        watchlist_items=watchlist_items,
        account_labels=account_labels,
        accounts_by_id=core.accounts_by_id,
        posts_by_account_all=core.posts_by_account_all,
        context_labels=core.context_labels,
        channel_to_contexts=core.channel_to_contexts,
        yt_channel_options=core.yt_channel_options,
        available_bot_types=core.available_bot_types,
        snapshot_version=core.version,
        total_high_risk_all=core.total_high_risk_all,
        context_conflict_topics=core.context_conflict_topics,
        available_conflict_topics=core.available_conflict_topics,
        content_insights=content_insights,
    )


def main() -> None:
    """Render the focused 4-workspace botdetec Threat-Intelligence Dashboard."""
    st.set_page_config(
        page_title="Bot Detector — DETECT • ANALYZE • OSINT",
        page_icon=str(FAVICON_PATH) if FAVICON_PATH.exists() else "🛡️",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    inject_global_css()

    data = _load_dashboard_data()
    if data is None:
        return

    handle_dossier_query_param(data.accounts_by_id)
    filters = render_sidebar(data)
    render_admin_unlock()

    active_view = st.session_state["active_view"]
    if active_view == VIEW_SYSTEM:
        render_system_workspace(data)
        return

    scoped = apply_global_filters_cached(data, filters)
    if active_view == VIEW_OVERVIEW:
        render_overview_workspace(data, filters, scoped)
    elif active_view == VIEW_NETWORKS:
        render_networks_workspace(data, scoped)
    elif active_view == VIEW_INVESTIGATION:
        render_investigation_workspace(data, filters, scoped)
    else:
        render_system_workspace(data)


if __name__ == "__main__":
    main()
