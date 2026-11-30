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
                raw_metadata = EXCLUDED.raw_metadata,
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
                Json(p.get("raw_metadata") or {}),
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

    def list_accounts(
        self,
        platform: Optional[str] = None,
        min_bot_score: float = 0.0,
        bot_types: Optional[Sequence[str]] = None,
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
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    def list_posts(
        self,
        account_id: Optional[str] = None,
        account_ids: Optional[Sequence[str]] = None,
        platform: Optional[str] = None,
        target_context: Optional[str] = None,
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
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    def list_campaigns(self, platform: Optional[str] = None) -> list[dict[str, Any]]:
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
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    @staticmethod
    def _canonicalize_watchlist_target(platform: str, target_value: str) -> str:
        """Normalize YouTube URLs/handles and X hashtags to a canonical target_value."""
        clean = target_value.strip()
        if not clean:
            raise ValueError("target_value must not be empty.")
        if platform == "x":
            tag = clean.lstrip("#").strip()
            if not tag:
                raise ValueError("X hashtag target_value must not be empty.")
            return f"#{tag}"
        if platform == "youtube":
            try:
                from collectors.youtube_collector import parse_youtube_target

                kind, value = parse_youtube_target(clean)
                if kind == "handle":
                    return f"@{value.lstrip('@')}"
                return value
            except Exception:
                return clean
        if platform == "reddit":
            try:
                from collectors.reddit_source import parse_reddit_target

                kind, value = parse_reddit_target(clean)
                return f"r/{value}" if kind == "subreddit" else f"reddit_post:{value}"
            except Exception:
                return clean
        return clean

    def add_watchlist_item(
        self,
        platform: str,
        target_value: str,
        display_label: Optional[str] = None,
        config: Optional[Mapping[str, Any]] = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        """Insert or update a persistent watchlist target in Neon without duplicates."""
        clean_target = self._canonicalize_watchlist_target(platform, target_value)
        label = (display_label or clean_target).strip()

        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                # Case-insensitive & legacy-URL match to prevent duplicates like @Tagesschau vs @tagesschau
                cur.execute(
                    """
                    SELECT id
                    FROM watchlist
                    WHERE platform = %s
                      AND (
                          LOWER(target_value) = LOWER(%s)
                          OR LOWER(target_value) = LOWER(%s)
                      )
                    LIMIT 1;
                    """,
                    (platform, clean_target, target_value.strip()),
                )
                existing = cur.fetchone()
                if existing is not None:
                    cur.execute(
                        """
                        UPDATE watchlist
                        SET target_value = %s,
                            display_label = COALESCE(%s, watchlist.display_label),
                            config = %s,
                            is_active = %s
                        WHERE id = %s
                        RETURNING *;
                        """,
                        (
                            clean_target,
                            label,
                            Json(dict(config or {})),
                            bool(is_active),
                            int(existing["id"]),
                        ),
                    )
                    return dict(cur.fetchone())

                cur.execute(
                    """
                    INSERT INTO watchlist (
                        platform,
                        target_value,
                        display_label,
                        config,
                        is_active
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (target_value) DO UPDATE SET
                        platform = EXCLUDED.platform,
                        display_label = COALESCE(EXCLUDED.display_label, watchlist.display_label),
                        config = EXCLUDED.config,
                        is_active = EXCLUDED.is_active
                    RETURNING *;
                    """,
                    (platform, clean_target, label, Json(dict(config or {})), bool(is_active)),
                )
                return dict(cur.fetchone())

    def list_watchlist_items(
        self,
        platform: Optional[str] = None,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        """List saved watchlist targets with optional platform and active filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if platform is not None:
            clauses.append("platform = %s")
            params.append(platform)
        if active_only:
            clauses.append("is_active = TRUE")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT *
            FROM watchlist
            {where_sql}
            ORDER BY is_active DESC, created_at DESC, id DESC;
        """
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    def toggle_watchlist_item(
        self,
        item_id: int,
        is_active: Optional[bool] = None,
    ) -> Optional[dict[str, Any]]:
        """Toggle (or explicitly set) is_active for a watchlist item."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if is_active is None:
                    cur.execute(
                        """
                        UPDATE watchlist
                        SET is_active = NOT is_active
                        WHERE id = %s
                        RETURNING *;
                        """,
                        (int(item_id),),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE watchlist
                        SET is_active = %s
                        WHERE id = %s
                        RETURNING *;
                        """,
                        (bool(is_active), int(item_id)),
                    )
                row = cur.fetchone()
                return dict(row) if row is not None else None

    def delete_watchlist_item(self, item_id: int) -> int:
        """Delete a watchlist item by ID and return number of deleted rows."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM watchlist WHERE id = %s;", (int(item_id),))
                return cur.rowcount

    def update_watchlist_last_scanned(
        self,
        item_id: int,
        scanned_at: Optional[Any] = None,
    ) -> Optional[dict[str, Any]]:
        """Update last_scanned_at for a watchlist entry (defaults to NOW())."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if scanned_at is None:
                    cur.execute(
                        """
                        UPDATE watchlist
                        SET last_scanned_at = NOW()
                        WHERE id = %s
                        RETURNING *;
                        """,
                        (int(item_id),),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE watchlist
                        SET last_scanned_at = %s
                        WHERE id = %s
                        RETURNING *;
                        """,
                        (scanned_at, int(item_id)),
                    )
                row = cur.fetchone()
                return dict(row) if row is not None else None

    def clear_analysis_data(
        self,
        keep_watchlist: bool = True,
        clear_raw_files: bool = True,
    ) -> dict[str, int]:
        """Delete all rows from posts, campaigns, and accounts (and optionally watchlist) plus data/raw/*.json."""
        deleted: dict[str, int] = {
            "posts": 0,
            "campaigns": 0,
            "accounts": 0,
            "watchlist": 0,
            "raw_files": 0,
        }

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM posts;")
                deleted["posts"] = cur.rowcount
                cur.execute("DELETE FROM campaigns;")
                deleted["campaigns"] = cur.rowcount
                cur.execute("DELETE FROM accounts;")
                deleted["accounts"] = cur.rowcount
                if not keep_watchlist:
                    cur.execute("DELETE FROM watchlist;")
                    deleted["watchlist"] = cur.rowcount

        if clear_raw_files:
            raw_dir = PROJECT_ROOT / "data" / "raw"
            if raw_dir.exists():
                for json_file in raw_dir.glob("*.json"):
                    if json_file.is_file():
                        json_file.unlink()
                        deleted["raw_files"] += 1

        return deleted

    def delete_target_data(
        self,
        target_context: str,
        clear_raw_file: bool = True,
    ) -> dict[str, int]:
        """Delete a single analyzed video, hashtag, or channel from posts, campaigns, and orphaned accounts.

        Supports:
        - ``video:<video_id>``
        - ``hashtag:<tag>``
        - ``channel:<channel_id_or_handle>`` (matches ``posts.raw_metadata``)
        """
        clean_target = (target_context or "").strip()
        if not clean_target:
            raise ValueError("target_context must not be empty.")

        deleted: dict[str, int] = {
            "posts": 0,
            "campaigns": 0,
            "accounts": 0,
            "raw_files": 0,
        }
        affected_contexts: list[str] = []

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                if clean_target.startswith("channel:"):
                    channel_key = clean_target.split(":", 1)[1].strip()
                    cur.execute(
                        """
                        SELECT DISTINCT target_context
                        FROM posts
                        WHERE raw_metadata->>'source_channel_id' = %s
                           OR raw_metadata->>'source_channel_handle' = %s
                           OR raw_metadata->>'source_channel_title' = %s;
                        """,
                        (channel_key, channel_key, channel_key),
                    )
                    affected_contexts = [str(row[0]) for row in cur.fetchall() if row[0]]
                else:
                    affected_contexts = [clean_target]

                if affected_contexts:
                    cur.execute(
                        "DELETE FROM posts WHERE target_context = ANY(%s);",
                        (affected_contexts,),
                    )
                    deleted["posts"] = cur.rowcount

                    cur.execute(
                        "DELETE FROM campaigns WHERE target_context = ANY(%s);",
                        (affected_contexts,),
                    )
                    deleted["campaigns"] = cur.rowcount

                    cur.execute(
                        """
                        DELETE FROM accounts a
                        WHERE NOT EXISTS (
                            SELECT 1 FROM posts p WHERE p.account_id = a.account_id
                        );
                        """
                    )
                    deleted["accounts"] = cur.rowcount

        if clear_raw_file and affected_contexts:
            raw_dir = PROJECT_ROOT / "data" / "raw"
            for ctx in affected_contexts:
                candidate: Optional[Path] = None
                if ctx.startswith("video:"):
                    vid = ctx.split(":", 1)[1].strip()
                    candidate = raw_dir / f"youtube_{vid}.json"
                elif ctx.startswith("hashtag:"):
                    tag = ctx.split(":", 1)[1].strip().lstrip("#")
                    candidate = raw_dir / f"x_{tag}.json"
                elif ctx.startswith("subreddit:"):
                    sub = ctx.split(":", 1)[1].strip()
                    candidate = raw_dir / f"reddit_sub_{sub}.json"
                elif ctx.startswith("reddit_post:"):
                    pid = ctx.split(":", 1)[1].strip()
                    candidate = raw_dir / f"reddit_post_{pid}.json"
                if candidate is not None and candidate.exists() and candidate.is_file():
                    candidate.unlink()
                    deleted["raw_files"] += 1

        return deleted

    def set_account_label(
        self,
        account_id: str,
        platform: str,
        label: str,
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        """Store or update a human analyst verification label ('bot' or 'human')."""
        clean_label = label.strip().lower()
        if clean_label not in ("bot", "human"):
            raise ValueError(f"Ungültiges Label '{label}'. Erlaubt: 'bot' oder 'human'.")
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO account_labels (account_id, platform, label, notes, labeled_at)
                    VALUES (%s, %s, %s, %s, NOW())
                    ON CONFLICT (account_id) DO UPDATE SET
                        platform = EXCLUDED.platform,
                        label = EXCLUDED.label,
                        notes = EXCLUDED.notes,
                        labeled_at = NOW()
                    RETURNING account_id, platform, label, notes, labeled_at;
                    """,
                    (account_id, platform, clean_label, notes),
                )
                return dict(cur.fetchone())

    def delete_account_label(self, account_id: str) -> bool:
        """Remove a manual analyst label for an account."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM account_labels WHERE account_id = %s;",
                    (account_id,),
                )
                return cur.rowcount > 0

    def list_account_labels(self) -> dict[str, dict[str, Any]]:
        """Return all analyst verification labels keyed by account_id."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT account_id, platform, label, notes, labeled_at
                    FROM account_labels
                    ORDER BY labeled_at DESC;
                    """
                )
                return {str(row["account_id"]): dict(row) for row in cur.fetchall()}

    def list_post_activity_summary(
        self,
        platform: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return lightweight longitudinal post metadata for entropy and cross-target co-activity."""
        where_sql = "WHERE platform = %s" if platform else ""
        params = (platform,) if platform else ()
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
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

    def get_table_counts(self) -> dict[str, int]:
        """Return row counts for accounts, posts, campaigns, watchlist, and account_labels."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                counts: dict[str, int] = {}
                for table in ("accounts", "posts", "campaigns", "watchlist", "account_labels"):
                    cur.execute(f"SELECT COUNT(*) FROM {table};")
                    counts[table] = int(cur.fetchone()[0])
                return counts
