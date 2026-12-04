"""Interactive OSINT / Threat-Intelligence Streamlit dashboard for botdetec.

Reads directly from Neon PostgreSQL via database/db_client.py without loading
heavy NLP/PyTorch models on UI startup.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import streamlit as st

from core.constants import BOT_TYPE_BENIGN, normalize_bot_type
from core.text import parse_iso_datetime as _parse_dt
from database import DatabaseClient
from ui.access import render_admin_unlock
from ui.dashboard_data import (
    ALL_VIEWS,
    SIGNAL_LABELS,
    VIEW_CAMPAIGNS,
    VIEW_COMPARE,
    VIEW_HELP,
    VIEW_INVESTIGATION,
    VIEW_OVERVIEW,
    VIEW_SOURCES,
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
    apply_global_filters,
    handle_dossier_query_param,
    render_sidebar,
)
from ui.theme import BOT_TYPE_COLORS, FAVICON_PATH, inject_global_css
from ui.views import (
    maybe_open_welcome_dialog,
    render_campaigns_workspace,
    render_compare_workspace,
    render_help_workspace,
    render_investigation_workspace,
    render_overview_workspace,
    render_sources_workspace,
)

__all__ = [
    "ALL_VIEWS",
    "SIGNAL_LABELS",
    "VIEW_CAMPAIGNS",
    "VIEW_COMPARE",
    "VIEW_HELP",
    "VIEW_INVESTIGATION",
    "VIEW_OVERVIEW",
    "VIEW_SOURCES",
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
# Cached Neon PostgreSQL loaders
# ---------------------------------------------------------------------------


@st.cache_data(ttl=60, show_spinner=False)
def load_all_accounts() -> list[dict[str, Any]]:
    """Load all accounts from Neon PostgreSQL ordered by bot_score descending."""
    with DatabaseClient() as db:
        return db.list_accounts()


@st.cache_data(ttl=60, show_spinner=False)
def load_all_posts() -> list[dict[str, Any]]:
    """Load all posts from Neon PostgreSQL (no raw embeddings stored)."""
    with DatabaseClient() as db:
        return db.list_posts()


@st.cache_data(ttl=60, show_spinner=False)
def load_all_campaigns() -> list[dict[str, Any]]:
    """Load all detected campaigns from Neon PostgreSQL."""
    with DatabaseClient() as db:
        return db.list_campaigns()


@st.cache_data(ttl=30, show_spinner=False)
def load_watchlist_items() -> list[dict[str, Any]]:
    """Load all saved watchlist entries from Neon PostgreSQL."""
    with DatabaseClient() as db:
        return db.list_watchlist_items()


@st.cache_data(ttl=30, show_spinner=False)
def load_account_labels() -> dict[str, dict[str, Any]]:
    """Load all analyst verification labels ('bot'/'human') from Neon PostgreSQL."""
    with DatabaseClient() as db:
        return db.list_account_labels()


def _load_dashboard_data() -> DashboardData | None:
    """Load cached Neon snapshots and assemble lookup tables for all workspaces."""
    try:
        all_accounts = load_all_accounts()
        all_posts = load_all_posts()
        all_campaigns = load_all_campaigns()
        watchlist_items = load_watchlist_items()
        account_labels = load_account_labels()
    except Exception as exc:
        st.error(
            f"Verbindung zur Neon-Datenbank fehlgeschlagen: {exc}\n\n"
            "Prüfe `DATABASE_URL` in `.env`."
        )
        return None

    all_accounts = [
        {**a, "bot_type": normalize_bot_type(a.get("bot_type"))}
        for a in all_accounts
    ]
    all_campaigns = [
        {**c, "campaign_type": normalize_bot_type(c.get("campaign_type"))}
        for c in all_campaigns
    ]

    accounts_by_id: dict[str, dict[str, Any]] = {str(a["account_id"]): a for a in all_accounts}
    posts_by_account_all: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in all_posts:
        posts_by_account_all[str(post["account_id"])].append(post)

    context_labels, channel_to_contexts, yt_channel_options = build_context_catalog(all_posts)
    available_bot_types = sorted(
        {str(a.get("bot_type") or BOT_TYPE_BENIGN) for a in all_accounts}
        | set(BOT_TYPE_COLORS.keys())
    )

    return DashboardData(
        accounts=all_accounts,
        posts=all_posts,
        campaigns=all_campaigns,
        watchlist_items=watchlist_items,
        account_labels=account_labels,
        accounts_by_id=accounts_by_id,
        posts_by_account_all=dict(posts_by_account_all),
        context_labels=context_labels,
        channel_to_contexts=channel_to_contexts,
        yt_channel_options=yt_channel_options,
        available_bot_types=available_bot_types,
    )


def main() -> None:
    """Render the executive 5-workspace botdetec Threat-Intelligence Dashboard."""
    st.set_page_config(
        page_title="Bot Detector — DETECT • ANALYZE • OSINT",
        page_icon=str(FAVICON_PATH) if FAVICON_PATH.exists() else "🛡️",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_css()

    data = _load_dashboard_data()
    if data is None:
        return

    handle_dossier_query_param(data.accounts_by_id)
    filters = render_sidebar(data)
    render_admin_unlock()
    maybe_open_welcome_dialog()
    scoped = apply_global_filters(data, filters)

    active_view = st.session_state["active_view"]
    if active_view == VIEW_OVERVIEW:
        render_overview_workspace(data, filters, scoped)
    elif active_view == VIEW_COMPARE:
        render_compare_workspace(data, scoped)
    elif active_view == VIEW_INVESTIGATION:
        render_investigation_workspace(data, filters, scoped)
    elif active_view == VIEW_CAMPAIGNS:
        render_campaigns_workspace(data, scoped)
    elif active_view == VIEW_HELP:
        render_help_workspace(data)
    else:
        render_sources_workspace(data)


if __name__ == "__main__":
    main()
