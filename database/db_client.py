"""PostgreSQL database client for Neon using psycopg2 and python-dotenv.

Optimized for Neon serverless compute efficiency via batched execute_values upserts.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import Any, TypeVar
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from psycopg2 import InterfaceError, OperationalError
from psycopg2.extras import Json, RealDictCursor, execute_values
from psycopg2.pool import ThreadedConnectionPool

from core.constants import BOT_TYPE_BENIGN
from core.env import load_project_env
from database.maintenance_mixin import MaintenanceMixin, delete_raw_files_for_contexts
from database.watchlist_mixin import WatchlistMixin

DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_delete_raw_files_for_contexts = delete_raw_files_for_contexts
_T = TypeVar("_T")

_CONTENT_INSIGHTS_DDL = """
    CREATE TABLE IF NOT EXISTS content_insights (
        scope_type TEXT NOT NULL CHECK (scope_type IN ('global', 'topic', 'campaign')),
        scope_key TEXT NOT NULL,
        headline TEXT NOT NULL,
        summary TEXT NOT NULL,
        key_theses JSONB NOT NULL DEFAULT '[]'::jsonb,
        framing_profile JSONB NOT NULL DEFAULT '[]'::jsonb,
        rhetoric_signals JSONB NOT NULL DEFAULT '[]'::jsonb,
        narrative_titles JSONB NOT NULL DEFAULT '{}'::jsonb,
        sample_posts INTEGER NOT NULL DEFAULT 0,
        suspicious_posts INTEGER NOT NULL DEFAULT 0,
        baseline_posts INTEGER NOT NULL DEFAULT 0,
        confidence TEXT NOT NULL DEFAULT 'Gering',
        mode TEXT NOT NULL DEFAULT 'deterministic',
        model_name TEXT,
        generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (scope_type, scope_key)
    );
"""

_CONTENT_INSIGHTS_UPSERT_SQL = """
    INSERT INTO content_insights (
        scope_type, scope_key, headline, summary, key_theses, framing_profile,
        rhetoric_signals, narrative_titles, sample_posts, suspicious_posts,
        baseline_posts, confidence, mode, model_name, generated_at
    )
    VALUES %s
    ON CONFLICT (scope_type, scope_key) DO UPDATE SET
        headline = EXCLUDED.headline,
        summary = EXCLUDED.summary,
        key_theses = EXCLUDED.key_theses,
        framing_profile = EXCLUDED.framing_profile,
        rhetoric_signals = EXCLUDED.rhetoric_signals,
        narrative_titles = EXCLUDED.narrative_titles,
        sample_posts = EXCLUDED.sample_posts,
        suspicious_posts = EXCLUDED.suspicious_posts,
        baseline_posts = EXCLUDED.baseline_posts,
        confidence = EXCLUDED.confidence,
        mode = EXCLUDED.mode,
        model_name = EXCLUDED.model_name,
        generated_at = EXCLUDED.generated_at;
"""


def _ensure_sslmode(database_url: str) -> str:
    """Ensure sslmode=require is present for Neon connections if omitted."""
    parsed = urlparse(database_url)
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if "sslmode" not in query_params:
        query_params["sslmode"] = "require"
    return urlunparse(parsed._replace(query=urlencode(query_params)))


class DatabaseClient(WatchlistMixin, MaintenanceMixin):
    """Thread-safe PostgreSQL client backed by psycopg2 ThreadedConnectionPool."""

    def __init__(
        self,
        database_url: str | None = None,
        minconn: int = 1,
        maxconn: int = 10,
        dotenv_path: str | Path | None = None,
    ) -> None:
        load_project_env(dotenv_path=dotenv_path)

        raw_url = database_url or os.getenv("DATABASE_URL")
        if not raw_url:
            raise ValueError(
                "DATABASE_URL is not set. Set a PostgreSQL connection URL (e.g. Aiven, Neon, or local Postgres) in .env."
            )

        self.database_url = _ensure_sslmode(raw_url)
        self._pool = ThreadedConnectionPool(
            minconn=minconn,
            maxconn=maxconn,
            dsn=self.database_url,
        )

    def __enter__(self) -> DatabaseClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close all connections in the pool."""
        if self._pool is not None and not self._pool.closed:
            self._pool.closeall()

    @contextmanager
    def get_connection(self) -> Iterator[Any]:
        """Yield a pooled connection, committing on success and discarding broken connections."""
        conn = self._pool.getconn()
        if getattr(conn, "closed", 0):
            self._pool.putconn(conn, close=True)
            conn = self._pool.getconn()

        broken = False
        try:
            yield conn
            conn.commit()
        except Exception as exc:
            broken = isinstance(exc, (OperationalError, InterfaceError)) or bool(
                getattr(conn, "closed", 0)
            )
            if not broken:
                try:
                    conn.rollback()
                except Exception:
                    broken = True
            raise
        finally:
            self._pool.putconn(conn, close=broken)

    def run_read_with_retry(self, fn: Callable[[], _T]) -> _T:
        """Execute a read-only database operation, retrying once if Neon closed an idle socket."""
        try:
            return fn()
        except (OperationalError, InterfaceError):
            return fn()

    def run_write_with_retry(self, fn: Callable[[], _T]) -> _T:
        """Execute an idempotent write/upsert operation, retrying once if Neon closed an idle socket."""
        try:
            return fn()
        except (OperationalError, InterfaceError):
            return fn()

    def health_check(self) -> bool:
        """Verify database connectivity with a lightweight query."""
        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1;")
            row = cur.fetchone()
            return bool(row and row[0] == 1)

    def apply_schema(self, schema_path: str | Path | None = None) -> None:
        """Apply SQL schema statements from schema_path (defaults to database/schema.sql)."""
        path = Path(schema_path) if schema_path is not None else DEFAULT_SCHEMA_PATH
        sql = path.read_text(encoding="utf-8")
        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute(sql)

    def upsert_accounts(
        self,
        accounts: Sequence[Mapping[str, Any]],
        page_size: int = 500,
        *,
        touch_updated_at: bool = True,
    ) -> int:
        """Batch-upsert account records using psycopg2.extras.execute_values."""
        if not accounts:
            return 0

        # Deduplicate by account_id within the same batch (last write wins)
        deduped: dict[str, Mapping[str, Any]] = {
            str(acc["account_id"]): acc for acc in accounts
        }

        timestamp_updates = (
            ",\n                last_seen_at = NOW(),\n                updated_at = NOW()"
            if touch_updated_at
            else ""
        )

        query = f"""
            INSERT INTO accounts (
                account_id,
                platform,
                platform_account_id,
                handle,
                display_name,
                account_created_at,
                account_age_days,
                followers_count,
                following_count,
                media_count,
                hidden_subscribers,
                is_default_avatar,
                bot_score,
                bot_type,
                indicators,
                profile_metadata
            )
            VALUES %s
            ON CONFLICT (account_id) DO UPDATE SET
                handle = EXCLUDED.handle,
                display_name = EXCLUDED.display_name,
                account_created_at = COALESCE(EXCLUDED.account_created_at, accounts.account_created_at),
                account_age_days = EXCLUDED.account_age_days,
                followers_count = EXCLUDED.followers_count,
                following_count = EXCLUDED.following_count,
                media_count = EXCLUDED.media_count,
                hidden_subscribers = EXCLUDED.hidden_subscribers,
                is_default_avatar = EXCLUDED.is_default_avatar,
                bot_score = EXCLUDED.bot_score,
                bot_type = EXCLUDED.bot_type,
                indicators = EXCLUDED.indicators,
                profile_metadata = EXCLUDED.profile_metadata{timestamp_updates};
        """

        values = [
            (
                str(a["account_id"]),
                a["platform"],
                str(a["platform_account_id"]),
                a.get("handle"),
                a.get("display_name"),
                a.get("account_created_at"),
                float(a["account_age_days"]) if a.get("account_age_days") is not None else None,
                int(a["followers_count"]) if a.get("followers_count") is not None else None,
                int(a["following_count"]) if a.get("following_count") is not None else None,
                int(a["media_count"]) if a.get("media_count") is not None else None,
                bool(a.get("hidden_subscribers", False)),
                bool(a.get("is_default_avatar", False)),
                round(float(a.get("bot_score", 0.0)), 2),
                str(a.get("bot_type", BOT_TYPE_BENIGN)),
                Json(a.get("indicators") or {}),
                Json(a.get("profile_metadata") or {}),
            )
            for a in deduped.values()
        ]

        def _exec_accounts() -> int:
            with self.get_connection() as conn, conn.cursor() as cur:
                execute_values(cur, query, values, page_size=page_size)
            return len(values)

        return self.run_write_with_retry(_exec_accounts)

    def upsert_posts(
        self,
        posts: Sequence[Mapping[str, Any]],
        page_size: int = 500,
        *,
        touch_updated_at: bool = True,
    ) -> int:
        """Batch-upsert post records using psycopg2.extras.execute_values."""
        if not posts:
            return 0

        deduped: dict[str, Mapping[str, Any]] = {
            str(p["post_id"]): p for p in posts
        }

        updated_at_clause = ",\n                updated_at = NOW()" if touch_updated_at else ""

        query = f"""
            INSERT INTO posts (
                post_id,
                platform,
                platform_post_id,
                account_id,
                target_context,
                parent_post_id,
                is_reply,
                text,
                lang,
                hashtags,
                urls,
                published_at,
                like_count,
                cluster_id,
                nlp_metrics,
                behavior_metrics,
                raw_metadata
            )
            VALUES %s
            ON CONFLICT (post_id) DO UPDATE SET
                account_id = EXCLUDED.account_id,
                target_context = EXCLUDED.target_context,
                parent_post_id = EXCLUDED.parent_post_id,
                is_reply = EXCLUDED.is_reply,
                text = EXCLUDED.text,
                lang = EXCLUDED.lang,
                hashtags = EXCLUDED.hashtags,
                urls = EXCLUDED.urls,
                published_at = EXCLUDED.published_at,
                like_count = EXCLUDED.like_count,
                cluster_id = EXCLUDED.cluster_id,
                nlp_metrics = EXCLUDED.nlp_metrics,
                behavior_metrics = EXCLUDED.behavior_metrics,
                raw_metadata = EXCLUDED.raw_metadata{updated_at_clause};
        """

        values = [
            (
                str(p["post_id"]),
                p["platform"],
                str(p["platform_post_id"]),
                str(p["account_id"]),
                str(p["target_context"]),
                str(p["parent_post_id"]) if p.get("parent_post_id") else None,
                bool(p.get("is_reply", False)),
                str(p.get("text") or ""),
                p.get("lang"),
                Json(list(p.get("hashtags") or [])),
                Json(list(p.get("urls") or [])),
                p.get("published_at"),
                int(p.get("like_count") or 0),
                str(p["cluster_id"]) if p.get("cluster_id") else None,
                Json(p.get("nlp_metrics") or {}),
                Json(p.get("behavior_metrics") or {}),
                Json(p.get("raw_metadata") or {}),
            )
            for p in deduped.values()
        ]

        def _exec_posts() -> int:
            with self.get_connection() as conn, conn.cursor() as cur:
                execute_values(cur, query, values, page_size=page_size)
            return len(values)

        return self.run_write_with_retry(_exec_posts)

    def replace_campaigns(
        self,
        campaigns: Sequence[Mapping[str, Any]],
        target_contexts: Sequence[str] | None = None,
        page_size: int = 500,
        *,
        cross_target_platforms: Sequence[str] | None = None,
    ) -> int:
        """Replace campaigns for the given target_contexts (or all) in one transaction."""
        insert_query = """
            INSERT INTO campaigns (
                campaign_id,
                platform,
                target_context,
                cluster_id,
                campaign_type,
                patient_zero_account_id,
                account_ids,
                account_count,
                post_count,
                avg_bot_score,
                first_post_at,
                last_post_at,
                coordination_signals
            )
            VALUES %s
            ON CONFLICT (campaign_id) DO UPDATE SET
                platform = EXCLUDED.platform,
                target_context = EXCLUDED.target_context,
                cluster_id = EXCLUDED.cluster_id,
                campaign_type = EXCLUDED.campaign_type,
                patient_zero_account_id = EXCLUDED.patient_zero_account_id,
                account_ids = EXCLUDED.account_ids,
                account_count = EXCLUDED.account_count,
                post_count = EXCLUDED.post_count,
                avg_bot_score = EXCLUDED.avg_bot_score,
                first_post_at = EXCLUDED.first_post_at,
                last_post_at = EXCLUDED.last_post_at,
                coordination_signals = EXCLUDED.coordination_signals,
                updated_at = NOW();
        """

        values = [
            (
                str(c["campaign_id"]),
                c["platform"],
                str(c["target_context"]),
                str(c["cluster_id"]) if c.get("cluster_id") else None,
                str(c["campaign_type"]),
                str(c["patient_zero_account_id"]) if c.get("patient_zero_account_id") else None,
                Json(list(c.get("account_ids") or [])),
                int(c.get("account_count") or 0),
                int(c.get("post_count") or 0),
                round(float(c.get("avg_bot_score", 0.0)), 2),
                c.get("first_post_at"),
                c.get("last_post_at"),
                Json(c.get("coordination_signals") or {}),
            )
            for c in campaigns
        ]

        def _exec_campaigns() -> int:
            with self.get_connection() as conn, conn.cursor() as cur:
                if target_contexts is not None:
                    contexts = list(dict.fromkeys(str(ctx) for ctx in target_contexts if ctx))
                    if contexts:
                        cur.execute(
                            "DELETE FROM campaigns WHERE target_context = ANY(%s);",
                            (contexts,),
                        )
                    if cross_target_platforms:
                        ct_plats = list(
                            dict.fromkeys(str(p).strip().lower() for p in cross_target_platforms if p)
                        )
                        if ct_plats:
                            cur.execute(
                                "DELETE FROM campaigns WHERE platform = ANY(%s) AND target_context LIKE 'cross_target:%%';",
                                (ct_plats,),
                            )
                else:
                    cur.execute("DELETE FROM campaigns;")

                if values:
                    execute_values(cur, insert_query, values, page_size=page_size)
            return len(values)

        return self.run_write_with_retry(_exec_campaigns)

    def get_top_accounts(
        self,
        limit: int = 20,
        platform: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch highest-scoring accounts ordered by bot_score descending."""
        params: list[Any] = []
        where_sql = ""
        if platform is not None:
            where_sql = "WHERE platform = %s"
            params.append(platform)
        params.append(limit)

        query = f"""
            SELECT *
            FROM accounts
            {where_sql}
            ORDER BY bot_score DESC, account_id ASC
            LIMIT %s;
        """
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]

    def list_accounts(
        self,
        platform: str | None = None,
        min_bot_score: float = 0.0,
        bot_types: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return accounts filtered by platform, minimum bot_score, and bot_type."""
        clauses: list[str] = ["bot_score >= %s"]
        params: list[Any] = [float(min_bot_score)]

        if platform is not None:
            clauses.append("platform = %s")
            params.append(platform)
        if bot_types is not None:
            types_list = list(bot_types)
            if not types_list:
                return []
            clauses.append("bot_type = ANY(%s)")
            params.append(types_list)

        where_sql = f"WHERE {' AND '.join(clauses)}"
        query = f"""
            SELECT *
            FROM accounts
            {where_sql}
            ORDER BY bot_score DESC, account_id ASC;
        """
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]

    def list_posts(
        self,
        account_id: str | None = None,
        account_ids: Sequence[str] | None = None,
        platform: str | None = None,
        target_context: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return posts filtered by account(s), platform, or target_context."""
        clauses: list[str] = []
        params: list[Any] = []

        if account_id is not None:
            clauses.append("account_id = %s")
            params.append(account_id)
        if account_ids is not None:
            ids_list = list(account_ids)
            if not ids_list:
                return []
            clauses.append("account_id = ANY(%s)")
            params.append(ids_list)
        if platform is not None:
            clauses.append("platform = %s")
            params.append(platform)
        if target_context is not None:
            clauses.append("target_context = %s")
            params.append(target_context)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT *
            FROM posts
            {where_sql}
            ORDER BY published_at DESC NULLS LAST, post_id ASC;
        """
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]

    def list_campaigns(self, platform: str | None = None) -> list[dict[str, Any]]:
        """Return stored campaigns ordered by average bot score descending."""
        params: list[Any] = []
        where_sql = ""
        if platform is not None:
            where_sql = "WHERE platform = %s"
            params.append(platform)

        query = f"""
            SELECT *
            FROM campaigns
            {where_sql}
            ORDER BY avg_bot_score DESC, account_count DESC;
        """
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]

    def get_existing_platform_post_ids(
        self,
        platform: str,
        target_contexts: Sequence[str] | None = None,
    ) -> set[str]:
        """Return already-stored ``platform_post_id`` values for a platform (optionally scoped by target_context)."""
        with self.get_connection() as conn, conn.cursor() as cur:
            if target_contexts:
                cur.execute(
                    """
                    SELECT platform_post_id
                    FROM posts
                    WHERE platform = %s
                      AND target_context = ANY(%s);
                    """,
                    (platform, list(target_contexts)),
                )
            else:
                cur.execute(
                    """
                    SELECT platform_post_id
                    FROM posts
                    WHERE platform = %s;
                    """,
                    (platform,),
                )
            return {str(row[0]) for row in cur.fetchall() if row[0]}

    def list_post_activity_summary(
        self,
        platform: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return lightweight longitudinal post metadata for entropy and cross-target co-activity."""
        where_sql = "WHERE platform = %s" if platform else ""
        params = (platform,) if platform else ()
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT
                    post_id,
                    account_id,
                    platform,
                    target_context,
                    published_at,
                    raw_metadata->>'source_channel_id' AS source_channel_id,
                    raw_metadata->>'subreddit' AS subreddit,
                    raw_metadata->>'post_id' AS reddit_post_id
                FROM posts
                {where_sql};
                """,
                params,
            )
            return [dict(row) for row in cur.fetchall()]

    def load_dashboard_core(
        self,
        *,
        omit_post_text: bool = False,
    ) -> dict[str, list[dict[str, Any]]]:
        """Load accounts, posts, and campaigns in one pooled connection checkout.

        When ``omit_post_text`` is True (permanent read-only privacy deployments), raw post
        texts, URLs, and account bios are omitted at the SQL layer while preserving
        ``_text_len`` for redaction placeholders.
        """
        profile_meta_expr = (
            "profile_metadata - 'description' - 'bio' AS profile_metadata"
            if omit_post_text
            else "profile_metadata"
        )
        post_text_expr = (
            "'' AS text, LENGTH(BTRIM(text)) AS _text_len, '[]'::jsonb AS urls"
            if omit_post_text
            else "text, urls"
        )

        accounts_sql = f"""
            SELECT
                account_id,
                platform,
                platform_account_id,
                handle,
                display_name,
                account_created_at,
                account_age_days,
                followers_count,
                following_count,
                media_count,
                hidden_subscribers,
                is_default_avatar,
                bot_score,
                bot_type,
                indicators,
                {profile_meta_expr}
            FROM accounts
            ORDER BY bot_score DESC, account_id ASC;
        """
        posts_sql = f"""
            SELECT
                post_id,
                platform,
                platform_post_id,
                account_id,
                target_context,
                parent_post_id,
                is_reply,
                {post_text_expr},
                lang,
                hashtags,
                published_at,
                like_count,
                cluster_id,
                nlp_metrics,
                behavior_metrics,
                raw_metadata
            FROM posts
            ORDER BY published_at DESC NULLS LAST, post_id ASC;
        """
        campaigns_sql = """
            SELECT
                campaign_id,
                platform,
                target_context,
                cluster_id,
                campaign_type,
                patient_zero_account_id,
                account_ids,
                account_count,
                post_count,
                avg_bot_score,
                first_post_at,
                last_post_at,
                coordination_signals
            FROM campaigns
            ORDER BY avg_bot_score DESC, account_count DESC;
        """

        def _rows_to_dicts(cur: Any) -> list[dict[str, Any]]:
            rows = cur.fetchall()
            if not rows:
                return []
            if isinstance(rows[0], Mapping):
                return [dict(r) for r in rows]
            cols = [desc[0] for desc in (cur.description or ())]
            return [dict(zip(cols, row, strict=False)) for row in rows]

        def _fetch() -> dict[str, list[dict[str, Any]]]:
            with self.get_connection() as conn, conn.cursor() as cur:
                cur.execute(accounts_sql)
                accounts = _rows_to_dicts(cur)
                cur.execute(posts_sql)
                posts = _rows_to_dicts(cur)
                cur.execute(campaigns_sql)
                campaigns = _rows_to_dicts(cur)
            return {"accounts": accounts, "posts": posts, "campaigns": campaigns}

        return self.run_read_with_retry(_fetch)

    def upsert_content_insights(
        self,
        insights: Sequence[Mapping[str, Any]],
    ) -> int:
        """Idempotently ensure ``content_insights`` exists and upsert PII-free editorial briefings."""
        if not insights:
            return 0

        deduped: dict[tuple[str, str], Mapping[str, Any]] = {
            (str(item["scope_type"]), str(item["scope_key"])): item for item in insights
        }
        values = [
            (
                str(item["scope_type"]),
                str(item["scope_key"]),
                str(item.get("headline") or ""),
                str(item.get("summary") or ""),
                Json(list(item.get("key_theses") or ())),
                Json(list(item.get("framing_profile") or ())),
                Json(list(item.get("rhetoric_signals") or ())),
                Json(dict(item.get("narrative_titles") or {})),
                int(item.get("sample_posts") or 0),
                int(item.get("suspicious_posts") or 0),
                int(item.get("baseline_posts") or 0),
                str(item.get("confidence") or "Gering"),
                str(item.get("mode") or "deterministic"),
                item.get("model_name"),
                item.get("generated_at"),
            )
            for item in deduped.values()
        ]

        def _exec_insights() -> int:
            with self.get_connection() as conn, conn.cursor() as cur:
                cur.execute(_CONTENT_INSIGHTS_DDL)
                execute_values(cur, _CONTENT_INSIGHTS_UPSERT_SQL, values, page_size=100)
            return len(values)

        return self.run_write_with_retry(_exec_insights)

    def list_content_insights(self) -> list[dict[str, Any]]:
        """Return stored PII-free content insights (gracefully empty if table not yet migrated)."""

        def _fetch_insights() -> list[dict[str, Any]]:
            with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT to_regclass('public.content_insights') AS tbl;")
                reg = cur.fetchone()
                if not reg or not reg.get("tbl"):
                    return []
                cur.execute(
                    """
                    SELECT
                        scope_type,
                        scope_key,
                        headline,
                        summary,
                        key_theses,
                        framing_profile,
                        rhetoric_signals,
                        narrative_titles,
                        sample_posts,
                        suspicious_posts,
                        baseline_posts,
                        confidence,
                        mode,
                        model_name,
                        generated_at
                    FROM content_insights
                    ORDER BY scope_type ASC, scope_key ASC;
                    """
                )
                return [dict(row) for row in cur.fetchall()]

        return self.run_read_with_retry(_fetch_insights)

