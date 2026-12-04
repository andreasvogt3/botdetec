"""Watchlist persistence and canonicalization mixin for DatabaseClient."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from psycopg2.extras import Json, RealDictCursor


def _rank_watchlist_candidate(pair: tuple[dict[str, Any], str]) -> tuple[int, int, int, float, int]:
    """Rank duplicate watchlist candidates: canonical > active > has config > newest scan > higher id."""
    row, canon = pair
    is_canon = int(str(row["target_value"]) == canon)
    is_act = int(bool(row.get("is_active")))
    has_cfg = int(bool(row.get("config")))
    ts = row.get("last_scanned_at")
    ts_val = ts.timestamp() if ts is not None else 0.0
    return (is_canon, is_act, has_cfg, ts_val, int(row["id"]))


class WatchlistMixin:
    """Watchlist CRUD, canonicalization, and deduplication methods."""

    get_connection: Any  # Provided by DatabaseClient

    @staticmethod
    def _canonicalize_watchlist_target(platform: str, target_value: str) -> str:
        """Normalize YouTube URLs/handles, Reddit targets, and X hashtags to a canonical target_value."""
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
                from collectors.youtube_source import parse_youtube_target

                kind, value = parse_youtube_target(clean)
                if kind == "handle":
                    return f"@{value.lstrip('@')}"
                return value
            except ValueError:
                return clean
        if platform == "reddit":
            try:
                from collectors.reddit_source import parse_reddit_target

                kind, value = parse_reddit_target(clean)
                return f"r/{value}" if kind == "subreddit" else f"reddit_post:{value}"
            except ValueError:
                return clean
        return clean

    def add_watchlist_item(
        self,
        platform: str,
        target_value: str,
        display_label: str | None = None,
        config: Mapping[str, Any] | None = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        """Insert or update a persistent watchlist target in Neon without duplicates."""
        clean_target = self._canonicalize_watchlist_target(platform, target_value)
        label = (display_label or clean_target).strip()

        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, target_value
                FROM watchlist
                WHERE platform = %s
                ORDER BY id ASC;
                """,
                (platform,),
            )
            existing_id: int | None = None
            target_lower = clean_target.lower()
            raw_lower = target_value.strip().lower()
            for row in cur.fetchall():
                stored = str(row["target_value"])
                stored_canon = self._canonicalize_watchlist_target(platform, stored).lower()
                if stored.lower() in {target_lower, raw_lower} or stored_canon == target_lower:
                    existing_id = int(row["id"])
                    break

            if existing_id is not None:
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
                        existing_id,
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

    def deduplicate_watchlist_items(self) -> dict[str, int]:
        """Normalize legacy watchlist target_values and remove canonical duplicates.

        Keeps the best entry per ``(platform, canonical_target.lower())`` (preferring an
        already-canonical, active entry with the most recent ``last_scanned_at``) and
        carries over the latest ``last_scanned_at`` from any removed duplicate.
        """
        normalized = 0
        deleted = 0
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM watchlist ORDER BY id ASC;")
            rows = [dict(r) for r in cur.fetchall()]

            groups: dict[tuple[str, str], list[tuple[dict[str, Any], str]]] = {}
            for row in rows:
                platform = str(row["platform"])
                raw_target = str(row["target_value"])
                canon = self._canonicalize_watchlist_target(platform, raw_target)
                groups.setdefault((platform, canon.lower()), []).append((row, canon))

            for entries in groups.values():
                entries_sorted = sorted(entries, key=_rank_watchlist_candidate, reverse=True)
                keeper, keeper_canon = entries_sorted[0]
                duplicates = [r for r, _c in entries_sorted[1:]]

                latest_scan = keeper.get("last_scanned_at")
                for dup in duplicates:
                    dup_ts = dup.get("last_scanned_at")
                    if dup_ts is not None and (latest_scan is None or dup_ts > latest_scan):
                        latest_scan = dup_ts
                    cur.execute("DELETE FROM watchlist WHERE id = %s;", (int(dup["id"]),))
                    deleted += cur.rowcount

                needs_norm = str(keeper["target_value"]) != keeper_canon
                needs_ts = latest_scan != keeper.get("last_scanned_at")
                if needs_norm or needs_ts:
                    cur.execute(
                        """
                        UPDATE watchlist
                        SET target_value = %s,
                            last_scanned_at = %s
                        WHERE id = %s;
                        """,
                        (keeper_canon, latest_scan, int(keeper["id"])),
                    )
                    if needs_norm:
                        normalized += 1

        return {"normalized": normalized, "deleted": deleted}

    def list_watchlist_items(
        self,
        platform: str | None = None,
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
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]

    def _update_watchlist_returning(
        self,
        set_clause: str,
        params: tuple[Any, ...],
    ) -> dict[str, Any] | None:
        """Execute a single-row ``UPDATE watchlist SET ... WHERE id = %s RETURNING *``."""
        query = f"UPDATE watchlist SET {set_clause} WHERE id = %s RETURNING *;"
        with self.get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            row = cur.fetchone()
            return dict(row) if row is not None else None

    def toggle_watchlist_item(
        self,
        item_id: int,
        is_active: bool | None = None,
    ) -> dict[str, Any] | None:
        """Toggle (or explicitly set) is_active for a watchlist item."""
        if is_active is None:
            return self._update_watchlist_returning("is_active = NOT is_active", (int(item_id),))
        return self._update_watchlist_returning("is_active = %s", (bool(is_active), int(item_id)))

    def delete_watchlist_item(self, item_id: int) -> int:
        """Delete a watchlist item by ID and return number of deleted rows."""
        with self.get_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM watchlist WHERE id = %s;", (int(item_id),))
            return cur.rowcount

    def update_watchlist_last_scanned(
        self,
        item_id: int,
        scanned_at: Any | None = None,
    ) -> dict[str, Any] | None:
        """Update last_scanned_at for a watchlist entry (defaults to NOW())."""
        if scanned_at is None:
            return self._update_watchlist_returning("last_scanned_at = NOW()", (int(item_id),))
        return self._update_watchlist_returning("last_scanned_at = %s", (scanned_at, int(item_id)))
