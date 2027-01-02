"""Retention, cleanup, analyst label, and table-count mixin for DatabaseClient."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from psycopg2.extras import RealDictCursor

from core.env import RAW_DATA_DIR


def delete_raw_files_for_contexts(contexts: Sequence[str]) -> int:
    """Remove matching raw JSON export files under ``RAW_DATA_DIR`` for deleted target contexts."""
    removed = 0
    for ctx in contexts:
        candidate: Path | None = None
        if ctx.startswith("video:"):
            vid = ctx.split(":", 1)[1].strip()
            candidate = RAW_DATA_DIR / f"youtube_{vid}.json"
        elif ctx.startswith("hashtag:"):
            tag = ctx.split(":", 1)[1].strip().lstrip("#")
            candidate = RAW_DATA_DIR / f"x_{tag}.json"
        elif ctx.startswith("subreddit:"):
            sub = ctx.split(":", 1)[1].strip()
            candidate = RAW_DATA_DIR / f"reddit_sub_{sub}.json"
        elif ctx.startswith("reddit_post:"):
            pid = ctx.split(":", 1)[1].strip()
            candidate = RAW_DATA_DIR / f"reddit_post_{pid}.json"
        if candidate is not None and candidate.exists() and candidate.is_file():
            candidate.unlink()
            removed += 1
    return removed


class MaintenanceMixin:
    """Cleanup, TTL purge, analyst feedback labels, and table diagnostics."""

    get_connection: Any  # Provided by DatabaseClient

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

        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM posts;")
            deleted["posts"] = cur.rowcount
            cur.execute("DELETE FROM campaigns;")
            deleted["campaigns"] = cur.rowcount
            cur.execute("DELETE FROM accounts;")
            deleted["accounts"] = cur.rowcount
            if not keep_watchlist:
                cur.execute("DELETE FROM watchlist;")
                deleted["watchlist"] = cur.rowcount

        if clear_raw_files and RAW_DATA_DIR.exists():
            for json_file in RAW_DATA_DIR.glob("*.json"):
                if json_file.is_file():
                    json_file.unlink()
                    deleted["raw_files"] += 1

        return deleted

    def delete_target_data(
        self,
        target_context: str,
        clear_raw_file: bool = True,
    ) -> dict[str, int]:
        """Delete a single analyzed target from posts, campaigns, and orphaned accounts.

        Supports:
        - ``video:<video_id>``
        - ``hashtag:<tag>``
        - ``subreddit:<name>``
        - ``reddit_post:<post_id>``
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

        with self.get_connection() as conn, conn.cursor() as cur:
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
            deleted["raw_files"] = delete_raw_files_for_contexts(affected_contexts)

        return deleted

    @staticmethod
    def _count_expired_rows(cur: Any, interval_arg: str) -> tuple[int, int, int]:
        """Count posts, campaigns, and accounts eligible for TTL purge without mutating rows."""
        cur.execute(
            """
            SELECT COUNT(*)
            FROM posts
            WHERE COALESCE(created_at, updated_at) < NOW() - %s::interval;
            """,
            (interval_arg,),
        )
        row = cur.fetchone()
        posts_cnt = int(row[0]) if row else 0

        cur.execute(
            """
            SELECT COUNT(*)
            FROM campaigns c
            WHERE COALESCE(c.created_at, c.updated_at) < NOW() - %s::interval
               OR (
                   c.target_context NOT LIKE 'cross_target:%%'
                   AND NOT EXISTS (
                       SELECT 1
                       FROM posts p
                       WHERE p.target_context = c.target_context
                         AND COALESCE(p.created_at, p.updated_at) >= NOW() - %s::interval
                   )
               )
               OR (
                   c.target_context LIKE 'cross_target:%%'
                   AND NOT EXISTS (
                       SELECT 1
                       FROM posts p
                       WHERE p.platform = c.platform
                         AND p.account_id IN (SELECT jsonb_array_elements_text(c.account_ids))
                         AND COALESCE(p.created_at, p.updated_at) >= NOW() - %s::interval
                   )
               );
            """,
            (interval_arg, interval_arg, interval_arg),
        )
        row = cur.fetchone()
        campaigns_cnt = int(row[0]) if row else 0

        cur.execute(
            """
            SELECT COUNT(*)
            FROM accounts a
            WHERE NOT EXISTS (
                SELECT 1
                FROM posts p
                WHERE p.account_id = a.account_id
                  AND COALESCE(p.created_at, p.updated_at) >= NOW() - %s::interval
            );
            """,
            (interval_arg,),
        )
        row = cur.fetchone()
        accounts_cnt = int(row[0]) if row else 0
        return posts_cnt, campaigns_cnt, accounts_cnt

    def purge_expired_data(
        self,
        retention_days: int = 30,
        dry_run: bool = False,
    ) -> dict[str, int]:
        """Delete posts, stale campaigns, and orphaned accounts older than ``retention_days``.

        Uses ``COALESCE(created_at, updated_at)`` so recalibration updates never reset
        retention timestamps and data older than the configured TTL (default 30 days,
        aligned with GDPR storage limitation and YouTube API caching rules) is reliably removed.
        """
        days = int(retention_days)
        if days < 1:
            raise ValueError("retention_days must be >= 1.")

        interval_arg = f"{days} days"
        stats: dict[str, int] = {
            "posts": 0,
            "campaigns": 0,
            "accounts": 0,
            "retention_days": days,
        }

        with self.get_connection() as conn, conn.cursor() as cur:
            if dry_run:
                stats["posts"], stats["campaigns"], stats["accounts"] = self._count_expired_rows(
                    cur, interval_arg
                )
                return stats

            cur.execute(
                """
                DELETE FROM posts
                WHERE COALESCE(created_at, updated_at) < NOW() - %s::interval;
                """,
                (interval_arg,),
            )
            stats["posts"] = cur.rowcount

            cur.execute(
                """
                DELETE FROM campaigns c
                WHERE COALESCE(c.created_at, c.updated_at) < NOW() - %s::interval
                   OR (
                       c.target_context NOT LIKE 'cross_target:%%'
                       AND NOT EXISTS (
                           SELECT 1 FROM posts p WHERE p.target_context = c.target_context
                       )
                   )
                   OR (
                       c.target_context LIKE 'cross_target:%%'
                       AND NOT EXISTS (
                           SELECT 1
                           FROM posts p
                           WHERE p.platform = c.platform
                             AND p.account_id IN (SELECT jsonb_array_elements_text(c.account_ids))
                       )
                   );
                """,
                (interval_arg,),
            )
            stats["campaigns"] = cur.rowcount

            cur.execute(
                """
                DELETE FROM accounts a
                WHERE NOT EXISTS (
                    SELECT 1 FROM posts p WHERE p.account_id = a.account_id
                );
                """
            )
            stats["accounts"] = cur.rowcount

        return stats

    def set_account_label(
        self,
        account_id: str,
        platform: str,
        label: str,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Store or update a human analyst verification label ('bot' or 'human')."""
        clean_label = label.strip().lower()
        if clean_label not in ("bot", "human"):
            raise ValueError(f"Ungültiges Label '{label}'. Erlaubt: 'bot' oder 'human'.")
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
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
        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM account_labels WHERE account_id = %s;",
                (account_id,),
            )
            return cur.rowcount > 0

    def list_account_labels(self) -> dict[str, dict[str, Any]]:
        """Return all analyst verification labels keyed by account_id."""
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT account_id, platform, label, notes, labeled_at
                FROM account_labels
                ORDER BY labeled_at DESC;
                """
            )
            return {str(row["account_id"]): dict(row) for row in cur.fetchall()}

    def get_table_counts(self) -> dict[str, int]:
        """Return row counts for accounts, posts, campaigns, watchlist, and account_labels."""
        with self.get_connection() as conn, conn.cursor() as cur:
            counts: dict[str, int] = {}
            for table in ("accounts", "posts", "campaigns", "watchlist", "account_labels"):
                cur.execute(f"SELECT COUNT(*) FROM {table};")
                counts[table] = int(cur.fetchone()[0])
            return counts
