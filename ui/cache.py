"""Shared Streamlit resource pool, snapshot loader, and bounded derived caches.

Uses ``@st.cache_resource`` with monotonic snapshot versions and ``max_entries`` caps so
reruns avoid pickle/deepcopy overhead and stay well within Streamlit Cloud RAM limits.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.constants import BOT_TYPE_BENIGN, RISK_CRITICAL_THRESHOLD, normalize_bot_type
from core.intelligence import build_dataset_intelligence
from core.text_signals import classify_conflict_topic, is_geopolitical_conflict, normalize_conflict_topic
from database import DatabaseClient
from ui.comparison import build_comparison_entities, build_comparison_summary_df
from ui.dashboard_data import (
    build_accounts_dataframe,
    build_context_catalog,
    build_export_csv,
    build_export_json,
    build_suspicious_posts_dataframe,
    extract_yt_channel_label,
)
from ui.geo import build_country_stats_dataframe, build_world_map_figure
from ui.network_graph import build_campaign_network_figure
from ui.theme import BOT_TYPE_COLORS

CORE_CACHE_TTL_SECONDS = 3600
META_CACHE_TTL_SECONDS = 900

_DERIVED_CACHES: list[Any] = []


def register_derived_cache(cached_fn: Any) -> Any:
    """Register a Streamlit cached function so ``clear_all_dashboard_caches`` invalidates it."""
    if cached_fn not in _DERIVED_CACHES:
        _DERIVED_CACHES.append(cached_fn)
    return cached_fn


@dataclass(frozen=True)
class CoreSnapshot:
    """Normalized, read-only snapshot of accounts, posts, campaigns, and lookup catalogs."""

    version: int
    accounts: list[dict[str, Any]]
    posts: list[dict[str, Any]]
    campaigns: list[dict[str, Any]]
    accounts_by_id: dict[str, dict[str, Any]]
    posts_by_account_all: dict[str, list[dict[str, Any]]]
    context_labels: dict[str, str]
    channel_to_contexts: dict[str, set[str]]
    yt_channel_options: list[str]
    available_bot_types: list[str]
    total_high_risk_all: int
    context_conflict_topics: dict[str, str]
    available_conflict_topics: list[str]


def _collect_context_topic_signals(
    posts: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, list[str]], dict[str, list[str]], dict[str, str]]:
    """Collect metadata hints, hashtags, and stored conflict topics grouped by target_context."""
    hints_by_ctx: dict[str, list[str]] = defaultdict(list)
    tags_by_ctx: dict[str, list[str]] = defaultdict(list)
    stored_by_ctx: dict[str, str] = {}

    for post in posts:
        ctx = str(post.get("target_context") or "").strip()
        if not ctx:
            continue
        nlp = post.get("nlp_metrics")
        if ctx not in stored_by_ctx and isinstance(nlp, Mapping) and nlp.get("conflict_topic"):
            stored_by_ctx[ctx] = normalize_conflict_topic(str(nlp["conflict_topic"]))
        meta = post.get("raw_metadata")
        if len(hints_by_ctx[ctx]) < 6 and isinstance(meta, Mapping):
            hints_by_ctx[ctx].extend(
                str(meta[k]) for k in ("video_title", "post_title", "source_channel_title", "subreddit") if meta.get(k)
            )
        if len(tags_by_ctx[ctx]) < 10:
            tags_by_ctx[ctx].extend(str(tag) for tag in (post.get("hashtags") or ()) if tag)
    return hints_by_ctx, tags_by_ctx, stored_by_ctx


def _build_context_conflict_catalog(
    posts: Sequence[Mapping[str, Any]],
    context_labels: Mapping[str, str],
) -> tuple[dict[str, str], list[str]]:
    """Classify each target_context once into a geopolitical/thematic conflict topic."""
    hints_by_ctx, tags_by_ctx, stored_by_ctx = _collect_context_topic_signals(posts)

    ctx_topics: dict[str, str] = {}
    for ctx in set(context_labels) | set(hints_by_ctx) | set(stored_by_ctx):
        stored = stored_by_ctx.get(ctx)
        if stored and stored != "Sonstiges":
            ctx_topics[ctx] = normalize_conflict_topic(stored)
            continue
        label_blob = " ".join([context_labels.get(ctx, ctx), *hints_by_ctx.get(ctx, ())])
        ctx_topics[ctx] = classify_conflict_topic(label_blob, (), tags_by_ctx.get(ctx, ()))

    ordered_topics = sorted(
        {t for t in ctx_topics.values() if t != "Sonstiges"},
        key=lambda t: (0 if is_geopolitical_conflict(t) else 1, t),
    )
    if "Sonstiges" in ctx_topics.values():
        ordered_topics.append("Sonstiges")
    return ctx_topics, ordered_topics


@st.cache_resource(show_spinner=False)
def get_db_client() -> DatabaseClient:
    """Return a shared, long-lived Neon PostgreSQL connection pool for the Streamlit process."""
    return DatabaseClient(minconn=1, maxconn=4)


@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=2, show_spinner=False)
def load_core_snapshot(*, omit_post_text: bool = False, _taxonomy_rev: int = 3) -> CoreSnapshot:
    """Load accounts, posts, and campaigns once in a single connection and build lookup tables."""
    del _taxonomy_rev
    db = get_db_client()
    raw = db.load_dashboard_core(omit_post_text=omit_post_text)

    all_accounts = [
        {**a, "bot_type": normalize_bot_type(a.get("bot_type"))}
        for a in raw["accounts"]
    ]
    all_posts = raw["posts"]
    all_campaigns = [
        {**c, "campaign_type": normalize_bot_type(c.get("campaign_type"))}
        for c in raw["campaigns"]
    ]

    accounts_by_id: dict[str, dict[str, Any]] = {
        str(a["account_id"]): a for a in all_accounts
    }
    posts_by_account_all: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in all_posts:
        posts_by_account_all[str(post["account_id"])].append(post)

    context_labels, channel_to_contexts, yt_channel_options = build_context_catalog(all_posts)
    context_conflict_topics, available_conflict_topics = _build_context_conflict_catalog(
        all_posts, context_labels
    )
    available_bot_types = sorted(
        {str(a.get("bot_type") or BOT_TYPE_BENIGN) for a in all_accounts}
        | set(BOT_TYPE_COLORS.keys())
    )
    total_high_risk_all = sum(
        1 for a in all_accounts if float(a.get("bot_score") or 0.0) >= RISK_CRITICAL_THRESHOLD
    )

    return CoreSnapshot(
        version=time.monotonic_ns(),
        accounts=all_accounts,
        posts=all_posts,
        campaigns=all_campaigns,
        accounts_by_id=accounts_by_id,
        posts_by_account_all=dict(posts_by_account_all),
        context_labels=context_labels,
        channel_to_contexts=channel_to_contexts,
        yt_channel_options=yt_channel_options,
        available_bot_types=available_bot_types,
        total_high_risk_all=total_high_risk_all,
        context_conflict_topics=context_conflict_topics,
        available_conflict_topics=available_conflict_topics,
    )


@st.cache_resource(ttl=META_CACHE_TTL_SECONDS, show_spinner=False)
def load_watchlist_cached() -> list[dict[str, Any]]:
    """Load persistent watchlist entries via the shared connection pool."""
    db = get_db_client()
    return db.run_read_with_retry(db.list_watchlist_items)


@st.cache_resource(ttl=META_CACHE_TTL_SECONDS, show_spinner=False)
def load_account_labels_cached() -> dict[str, dict[str, Any]]:
    """Load analyst verification labels ('bot'/'human') via the shared connection pool."""
    db = get_db_client()
    return db.run_read_with_retry(db.list_account_labels)


@st.cache_resource(ttl=META_CACHE_TTL_SECONDS, show_spinner=False)
def load_content_insights_cached() -> dict[tuple[str, str], dict[str, Any]]:
    """Load stored PII-free hybrid content insights indexed by ``(scope_type, scope_key)``."""
    db = get_db_client()
    try:
        rows = db.run_read_with_retry(db.list_content_insights)
    except Exception:
        return {}
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, Mapping) or not row.get("scope_type") or not row.get("scope_key"):
            continue
        scope_type = str(row["scope_type"])
        raw_key = str(row["scope_key"])
        norm_key = normalize_conflict_topic(raw_key) if scope_type == "topic" else raw_key
        result[(scope_type, norm_key)] = dict(row)
    return result


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def get_accounts_df_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    min_score_threshold: float,
    privacy_mode: bool,
    _accounts: Sequence[Mapping[str, Any]],
    _posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]],
    _context_labels: Mapping[str, str],
) -> pd.DataFrame:
    """Build and cache the flattened accounts DataFrame only for accounts >= min_score_threshold."""
    del snapshot_version, scope_key
    eligible = (
        [a for a in _accounts if float(a.get("bot_score") or 0.0) >= min_score_threshold]
        if min_score_threshold > 0.0
        else _accounts
    )
    return build_accounts_dataframe(
        eligible,
        posts_by_account=_posts_by_account,
        context_labels=_context_labels,
        privacy_mode=privacy_mode,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=12, show_spinner=False)
def get_country_stats_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    min_score: float,
    _accounts: Sequence[Mapping[str, Any]],
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Aggregate and cache per-country bot statistics for the active filter scope."""
    del snapshot_version, scope_key
    return build_country_stats_dataframe(_accounts, min_score=min_score)


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=16, show_spinner=False)
def get_world_map_figure_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    min_score: float,
    metric: str,
    geo_scope: str,
    height: int,
    _country_df: pd.DataFrame,
    region_preset: str | None = None,
    focus_iso2: str | None = None,
    show_conflicts: bool = False,
    _conflict_hotspots: Sequence[Mapping[str, Any]] | None = None,
    _origin_hotspots: Sequence[Mapping[str, Any]] | None = None,
) -> go.Figure:
    """Build and cache the Plotly choropleth world map figure with region/country zoom."""
    del snapshot_version, scope_key, min_score
    return build_world_map_figure(
        _country_df,
        metric=metric,
        scope=geo_scope,
        height=height,
        region_preset=region_preset,
        focus_iso2=focus_iso2,
        conflict_hotspots=_conflict_hotspots if show_conflicts else None,
        origin_hotspots=_origin_hotspots if show_conflicts else None,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=12, show_spinner=False)
def get_conflict_radar_map_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    height: int,
    _country_df: pd.DataFrame,
    _conflict_hotspots: Sequence[Mapping[str, Any]],
    _origin_hotspots: Sequence[Mapping[str, Any]],
) -> go.Figure:
    """Build and cache the Conflict Radar world map with pulsing geopolitical hotspot rings."""
    del snapshot_version, scope_key
    return build_world_map_figure(
        _country_df,
        metric="Verdächtig (>= 40)",
        scope="world",
        height=height,
        conflict_hotspots=_conflict_hotspots,
        origin_hotspots=_origin_hotspots,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def get_intelligence_briefing_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    _accounts: Sequence[Mapping[str, Any]],
    _posts: Sequence[Mapping[str, Any]],
    _campaigns: Sequence[Mapping[str, Any]],
    _context_labels: Mapping[str, str],
) -> dict[str, Any]:
    """Compute and cache the automatic OSINT intelligence briefing for the active filter scope."""
    del snapshot_version, scope_key
    return build_dataset_intelligence(
        accounts=_accounts,
        posts=_posts,
        campaigns=_campaigns,
        context_labels=_context_labels,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def get_suspicious_posts_df_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    score_threshold: float,
    privacy_mode: bool,
    _posts: Sequence[Mapping[str, Any]],
    _accounts_by_id: Mapping[str, Mapping[str, Any]],
    _context_labels: Mapping[str, str],
) -> pd.DataFrame:
    """Build and cache the suspicious posts DataFrame for the active scope and threshold."""
    del snapshot_version, scope_key
    return build_suspicious_posts_dataframe(
        posts=_posts,
        accounts_by_id=_accounts_by_id,
        context_labels=_context_labels,
        score_threshold=score_threshold,
        privacy_mode=privacy_mode,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=6, show_spinner=False)
def get_comparison_entities_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    entity_mode: str,
    _posts: Sequence[Mapping[str, Any]],
    _accounts_by_id: Mapping[str, Mapping[str, Any]],
    _campaigns: Sequence[Mapping[str, Any]],
    _context_labels: Mapping[str, str],
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Group and cache cross-platform comparison entities per comparison level and filter scope."""
    del snapshot_version, scope_key
    return build_comparison_entities(
        posts=_posts,
        accounts_by_id=_accounts_by_id,
        campaigns=_campaigns,
        context_labels=_context_labels,
        extract_yt_channel_label=extract_yt_channel_label,
        entity_mode=entity_mode,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=8, show_spinner=False)
def get_comparison_summary_cached(
    snapshot_version: int,
    scope_key: tuple[Any, ...],
    entity_mode: str,
    selected_ids: tuple[str, ...],
    suspicious_threshold: float,
    high_risk_threshold: float,
    _entity_data: Mapping[str, Mapping[str, Any]],
) -> pd.DataFrame:
    """Build and cache the benchmark KPI comparison summary DataFrame."""
    del snapshot_version, scope_key, entity_mode
    return build_comparison_summary_df(
        selected_ids,
        _entity_data,
        suspicious_threshold=suspicious_threshold,
        high_risk_threshold=high_risk_threshold,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=16, show_spinner=False)
def get_campaign_network_cached(
    snapshot_version: int,
    campaign_id: str,
    edge_filter: str,
    privacy_mode: bool,
    graph_title: str,
    _campaign: Mapping[str, Any],
    _accounts_by_id: Mapping[str, Mapping[str, Any]],
    _posts_by_account: Mapping[str, Sequence[Mapping[str, Any]]],
) -> tuple[go.Figure, dict[str, int]]:
    """Build and cache the campaign NetworkX + Plotly graph using O(members) post lookup."""
    del snapshot_version, campaign_id
    member_ids = [str(aid) for aid in (_campaign.get("account_ids") or [])]
    camp_ctx = str(_campaign.get("target_context") or "")
    camp_plat = str(_campaign.get("platform") or "")
    is_cross_target = camp_ctx.startswith("cross_target:")

    camp_posts: list[Mapping[str, Any]] = []
    for aid in member_ids:
        for post in _posts_by_account.get(aid, ()):
            if is_cross_target:
                if str(post.get("platform")) == camp_plat:
                    camp_posts.append(post)
            elif str(post.get("target_context")) == camp_ctx:
                camp_posts.append(post)

    return build_campaign_network_figure(
        campaign=_campaign,
        accounts_by_id=_accounts_by_id,
        campaign_posts=camp_posts,
        edge_filter=edge_filter,
        graph_title=graph_title,
        privacy_mode=privacy_mode,
    )


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=6, show_spinner=False)
def get_export_csv_cached(cache_key: tuple[Any, ...], _df: pd.DataFrame) -> bytes:
    """Cache UTF-8 CSV export bytes per filter state to avoid re-serializing on every rerun."""
    del cache_key
    return build_export_csv(_df)


@register_derived_cache
@st.cache_resource(ttl=CORE_CACHE_TTL_SECONDS, max_entries=4, show_spinner=False)
def get_export_json_cached(
    cache_key: tuple[Any, ...],
    _accounts: Sequence[Mapping[str, Any]],
) -> bytes:
    """Cache UTF-8 JSON export bytes per filter state to avoid re-serializing on every rerun."""
    del cache_key
    return build_export_json(_accounts)


def clear_watchlist_cache() -> None:
    """Invalidate only the lightweight watchlist cache after watchlist edits."""
    load_watchlist_cached.clear()


def clear_labels_cache() -> None:
    """Invalidate only the lightweight analyst-labels cache after label edits."""
    load_account_labels_cached.clear()


def clear_all_dashboard_caches() -> None:
    """Invalidate all cached snapshots and derived UI objects while preserving the DB pool."""
    load_core_snapshot.clear()
    load_watchlist_cached.clear()
    load_account_labels_cached.clear()
    load_content_insights_cached.clear()
    for cached_fn in _DERIVED_CACHES:
        cached_fn.clear()
    st.cache_data.clear()
