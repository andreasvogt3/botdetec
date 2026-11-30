"""PostgreSQL database client for Neon using psycopg2 and python-dotenv.

Optimized for Neon serverless compute efficiency via batched execute_values upserts.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional, Sequence, Union
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from dotenv import load_dotenv
from psycopg2.extras import Json, RealDictCursor, execute_values
from psycopg2.pool import ThreadedConnectionPool

DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _ensure_sslmode(database_url: str) -> str:
    """Ensure sslmode=require is present for Neon connections if omitted."""
    parsed = urlparse(database_url)
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if "sslmode" not in query_params:
        query_params["sslmode"] = "require"
    return urlunparse(parsed._replace(query=urlencode(query_params)))


class DatabaseClient:
    """Thread-safe PostgreSQL client backed by psycopg2 ThreadedConnectionPool."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        minconn: int = 1,
        maxconn: int = 10,
        dotenv_path: Optional[Union[str, Path]] = None,
    ) -> None:
        if dotenv_path is not None:
            load_dotenv(dotenv_path=dotenv_path)
        else:
            load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
            load_dotenv()

        raw_url = database_url or os.getenv("DATABASE_URL")
        if not raw_url:
            raise ValueError(
                "DATABASE_URL is not set. Run `neon env pull` or set DATABASE_URL in .env."
            )

        self.database_url = _ensure_sslmode(raw_url)
        self._pool = ThreadedConnectionPool(
            minconn=minconn,
            maxconn=maxconn,
            dsn=self.database_url,
        )

    def __enter__(self) -> "DatabaseClient":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close all connections in the pool."""
        if self._pool is not None and not self._pool.closed:
            self._pool.closeall()

    @contextmanager
    def get_connection(self) -> Iterator[Any]:
        """Yield a pooled connection, committing on success or rolling back on error."""
        conn = self._pool.getconn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._pool.putconn(conn)

    def health_check(self) -> bool:
        """Verify database connectivity with a lightweight query."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                row = cur.fetchone()
                return bool(row and row[0] == 1)

    def apply_schema(self, schema_path: Optional[Union[str, Path]] = None) -> None:
        """Apply SQL schema statements from schema_path (defaults to database/schema.sql)."""
        path = Path(schema_path) if schema_path is not None else DEFAULT_SCHEMA_PATH
        sql = path.read_text(encoding="utf-8")
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)

    def upsert_accounts(
        self,
        accounts: Sequence[Mapping[str, Any]],
        page_size: int = 500,
    ) -> int:
        """Batch-upsert account records into Neon using psycopg2.extras.execute_values."""
        if not accounts:
            return 0

        # Deduplicate by account_id within the same batch (last write wins)
        deduped: dict[str, Mapping[str, Any]] = {
            str(acc["account_id"]): acc for acc in accounts
        }

        query = """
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
                profile_metadata = EXCLUDED.profile_metadata,
                last_seen_at = NOW(),
                updated_at = NOW();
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
                str(a.get("bot_type", "Unauffällig")),
                Json(a.get("indicators") or {}),
                Json(a.get("profile_metadata") or {}),
            )
            for a in deduped.values()
        ]

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                execute_values(cur, query, values, page_size=page_size)
        return len(values)

    def upsert_posts(
        self,
        posts: Sequence[Mapping[str, Any]],
        page_size: int = 500,
    ) -> int:
        """Batch-upsert post records into Neon using psycopg2.extras.execute_values."""
        if not posts:
            return 0

        deduped: dict[str, Mapping[str, Any]] = {
            str(p["post_id"]): p for p in posts
        }

        query = """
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
                behavior_metrics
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
                updated_at = NOW();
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
            )
            for p in deduped.values()
        ]

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                execute_values(cur, query, values, page_size=page_size)
        return len(values)

    def replace_campaigns(
        self,
        campaigns: Sequence[Mapping[str, Any]],
        target_contexts: Optional[Sequence[str]] = None,
        page_size: int = 500,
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

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                if target_contexts is not None:
                    contexts = list(dict.fromkeys(str(ctx) for ctx in target_contexts if ctx))
                    if contexts:
                        cur.execute(
                            "DELETE FROM campaigns WHERE target_context = ANY(%s);",
                            (contexts,),
                        )
                else:
                    cur.execute("DELETE FROM campaigns;")

                if values:
                    execute_values(cur, insert_query, values, page_size=page_size)

        return len(values)

    def get_top_accounts(
        self,
        limit: int = 20,
        platform: Optional[str] = None,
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
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    def list_campaigns(self) -> list[dict[str, Any]]:
        """Return all stored campaigns ordered by average bot score descending."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT * FROM campaigns ORDER BY avg_bot_score DESC, account_count DESC;"
                )
                return [dict(row) for row in cur.fetchall()]

    def get_table_counts(self) -> dict[str, int]:
        """Return row counts for accounts, posts, and campaigns."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                counts: dict[str, int] = {}
                for table in ("accounts", "posts", "campaigns"):
                    cur.execute(f"SELECT COUNT(*) FROM {table};")
                    counts[table] = int(cur.fetchone()[0])
                return counts
