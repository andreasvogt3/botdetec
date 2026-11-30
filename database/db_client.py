"""PostgreSQL database client for Neon using psycopg2 and python-dotenv."""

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

    def upsert_bot_record(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Insert or update a single bot record and return the stored row."""
        rows = self.batch_insert_bot_records([record])
        return rows[0]

    def batch_insert_bot_records(
        self,
        records: Sequence[Mapping[str, Any]],
        page_size: int = 500,
    ) -> list[dict[str, Any]]:
        """Batch-insert (upsert on external_id) bot records using execute_values."""
        if not records:
            return []

        query = """
            INSERT INTO bot_records (
                external_id,
                platform,
                username,
                bot_score,
                is_bot,
                confidence,
                detection_reason,
                features
            )
            VALUES %s
            ON CONFLICT (external_id) DO UPDATE SET
                platform = EXCLUDED.platform,
                username = EXCLUDED.username,
                bot_score = EXCLUDED.bot_score,
                is_bot = EXCLUDED.is_bot,
                confidence = EXCLUDED.confidence,
                detection_reason = EXCLUDED.detection_reason,
                features = EXCLUDED.features,
                last_seen_at = NOW(),
                updated_at = NOW()
            RETURNING *;
        """

        values = [
            (
                r["external_id"],
                r.get("platform", "unknown"),
                r.get("username"),
                float(r["bot_score"]),
                bool(r.get("is_bot", False)),
                float(r["confidence"]) if r.get("confidence") is not None else None,
                r.get("detection_reason"),
                Json(r.get("features") or {}),
            )
            for r in records
        ]

        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                rows = execute_values(
                    cur,
                    query,
                    values,
                    page_size=page_size,
                    fetch=True,
                )
                return [dict(row) for row in rows]

    def batch_insert_bot_events(
        self,
        events: Sequence[Mapping[str, Any]],
        page_size: int = 1000,
    ) -> int:
        """Batch-insert bot activity/detection events using execute_values."""
        if not events:
            return 0

        query = """
            INSERT INTO bot_events (
                bot_record_id,
                event_type,
                source_ip,
                user_agent,
                payload,
                score_delta
            )
            VALUES %s;
        """

        values = [
            (
                int(e["bot_record_id"]),
                e["event_type"],
                e.get("source_ip"),
                e.get("user_agent"),
                Json(e.get("payload") or {}),
                float(e["score_delta"]) if e.get("score_delta") is not None else None,
            )
            for e in events
        ]

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                execute_values(cur, query, values, page_size=page_size)
        return len(values)

    def get_bot_record_by_external_id(
        self, external_id: str
    ) -> Optional[dict[str, Any]]:
        """Fetch a single bot record by its unique external_id."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT * FROM bot_records WHERE external_id = %s;",
                    (external_id,),
                )
                row = cur.fetchone()
                return dict(row) if row is not None else None

    def list_bot_records(
        self,
        is_bot: Optional[bool] = None,
        platform: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List bot records with optional filtering by is_bot and platform."""
        clauses: list[str] = []
        params: list[Any] = []

        if is_bot is not None:
            clauses.append("is_bot = %s")
            params.append(is_bot)
        if platform is not None:
            clauses.append("platform = %s")
            params.append(platform)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)

        query = f"""
            SELECT *
            FROM bot_records
            {where_sql}
            ORDER BY bot_score DESC, id DESC
            LIMIT %s;
        """

        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    def delete_bot_record_by_external_id(self, external_id: str) -> int:
        """Delete a bot record by external_id and return number of deleted rows."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM bot_records WHERE external_id = %s;",
                    (external_id,),
                )
                return cur.rowcount
